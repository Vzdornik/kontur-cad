"""Install this extracted kit in place or diagnose it without running CAD."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
VERSION = '1.0.0-rc.4'
ENV = ROOT/'.venv'
PY = ENV/'Scripts/python.exe'
FLAGS = ['-I', '-B', '-X', 'utf8']


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(*cmd):
    p = subprocess.run(cmd, check=False, capture_output=True, encoding='utf8', errors='replace', timeout=900)
    require(p.returncode == 0, (p.stderr or p.stdout or str(cmd[0]))[-1200:])
    return p.stdout.strip()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def integrity():
    files = json.loads((ROOT/'SHA256SUMS.json').read_bytes())
    for name, sha in files.items():
        path = (ROOT/name).resolve(strict=True)
        require(path.is_relative_to(ROOT) and digest(path) == sha, 'Изменён файл '+name)
    pin = json.loads((ROOT/'consumer/kontur.lock.json').read_bytes())
    require(pin['version'] == VERSION and pin['root'] == '..' and
            pin['sha256'] == digest(ROOT/'releases'/f'{VERSION}.json'), 'Ошибка фиксации версии')
    return len(files)


def cad():
    import winreg
    def reg(key):
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, key) as entry:
            return winreg.QueryValueEx(entry, None)[0]
    clsid = reg(r'Kompas.Application.5\CLSID')
    binary = Path(reg('CLSID\\'+clsid+'\\LocalServer32').strip('"'))
    home = Path(os.environ.get('KONTUR_CAD_HOME', r'C:\Program Files\ASCON\KOMPAS-3D v24 Home'))
    require(binary.is_file() and binary.samefile(home/'Bin/kHome.exe'), 'Проверьте COM API5 и КОМПАС v24 Home')
    ver = run('powershell.exe', '-NoProfile', '-Command',
              "(Get-Item -LiteralPath '" + str(binary).replace("'", "''") + "').VersionInfo.FileVersion")
    require(ver.startswith('24.'), 'Нужен КОМПАС v24 Home')
    runtimes = re.findall(r'^Microsoft\.NETCore\.App (10\.\d+\.\d+) ', run('dotnet', '--list-runtimes'), re.M)
    require(runtimes, 'Нужен .NET Runtime 10 x64')
    return home, dict(kompas=ver, dotnet=runtimes, com='API5')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--download-mcp', action='store_true')
    parser.add_argument('action', choices=['install', 'doctor'])
    src = parser.add_mutually_exclusive_group()
    src.add_argument('--wheels', type=Path)
    src.add_argument('--download', action='store_true')
    for flag in ('index', 'sdk', 'offline'):
        parser.add_argument('--'+flag, action='store_true')
    args = parser.parse_args()
    require(sys.platform == 'win32' and platform.machine() == 'AMD64' and sys.maxsize > 2**32
            and sys.version_info[:2] == (3, 12), 'Нужен Python 3.12 x64 для Windows')
    node = run('node', '-p', "process.arch+' '+process.versions.node")
    require(node.startswith('x64 24.'), 'Проверенная версия Node.js 24 x64')
    report = dict(version=VERSION, files=integrity(), node=node, action=args.action, launched_cad=False)
    require(not ENV.is_symlink() and (not ENV.exists() or ENV.resolve() == ENV), 'Отдельная папка .venv обязательна')
    os.environ.update(KONTUR_VENV=str(ENV), KONTUR_PYTHON=str(PY))
    checker = ROOT/'tools/env04.py'
    if not args.offline:
        home, info = cad()
        report.update(info)
        if args.download_mcp:
            require(args.action == 'install', 'Use install.ps1 -DownloadMcp')
            run(sys.executable, *FLAGS, ROOT/'mcp_setup.py')
        report.update(json.loads(run('node', ROOT/'probe.mjs', 'host')))
    if args.action == 'install':
        was_here = ENV.exists()
        options = ['--download'] if args.download else ['--wheels', args.wheels.resolve()] if args.wheels else []
        run(sys.executable, *FLAGS, checker, 'setup', *options)
        report.update(created=not was_here, source='existing' if was_here else
                      'index' if args.download else 'wheels' if args.wheels else 'pip-cache')
    require(PY.is_file() and Path(run(PY, *FLAGS, checker, 'python', '--check')).resolve() == PY.resolve(),
            'Среда не установлена или выбрана неверно')
    require('include-system-site-packages = false' in (ENV/'pyvenv.cfg').read_text('utf8').lower(),
            'Среда использует глобальные пакеты')
    code = "import sys,json,cadquery,ezdxf,pypdf;print(json.dumps([sys.prefix,sys.version.split()[0],cadquery.__version__,ezdxf.__version__,pypdf.__version__]))"
    prefix, python, cq, dxf, pdf = json.loads(run(PY, *FLAGS, '-c', code))
    require(Path(prefix).resolve() == ENV, 'Чужое окружение')
    report.update(python=python, cadquery=cq, ezdxf=dxf, pypdf=pdf, isolated=True,
                  packages=len((ROOT/'releases/geometry-cp312-win64.lock').read_text().splitlines()))
    db = ROOT/'knowledge/kompas24.sqlite'
    if args.index and not db.exists():
        require(args.action == 'install' and not args.offline, 'Индекс создаёт install.ps1 -BuildIndex')
        run(PY, *FLAGS, ROOT/'tools/kompas_help.py', '--home', home, '--build')
    if args.sdk or args.index:
        report.update(json.loads(run('node', ROOT/'probe.mjs', 'sdk')))
    else:
        report['sdk'] = 'present' if db.exists() else 'optional'
    report['smoke'] = json.loads(run('node', ROOT/'consumer/check.mjs'))
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        sys.exit('Контур: '+str(exc))
