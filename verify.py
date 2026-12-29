"""Release test gate for the extracted kit. Run with Python 3.12 from any directory."""
from pathlib import Path
import argparse
import json
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
KIT = ROOT / 'kit'
PY = KIT / '.venv/Scripts/python.exe'


def run(out):
    if not PY.is_file():
        raise RuntimeError('Missing kit Python. Install the extracted kit first.')
    files = sorted((ROOT/'tests').glob('*.test.mjs'))
    if len(files) < 21 or not {'stability.test.mjs','contracts.test.mjs'} <= {p.name for p in files}:
        raise RuntimeError('Incomplete release tests')
    out.mkdir(parents=True,exist_ok=False)
    doctor = subprocess.check_output([sys.executable,'-I','-B','-X','utf8',
                                      KIT/'setup.py','doctor','--offline'],cwd=ROOT)
    (out/'doctor.json').write_bytes(doctor)
    version = (KIT/'VERSION').read_text('ascii').strip()
    if json.loads(doctor)['version'] != version:
        raise RuntimeError('Invalid doctor response')
    log = out/'suite.tap'
    with log.open('wb') as f:
        proc = subprocess.run(['node','--test','--test-concurrency=2','--test-reporter=tap',*files],
                              cwd=ROOT,stdout=f,stderr=subprocess.STDOUT)
    lines = log.read_text('utf8').splitlines()
    counts = {k:int(v) for k,v in re.findall(
        r'^# (tests|pass|fail|cancelled|skipped|todo) (\d+)$','\n'.join(lines),re.M)}
    cases = [line for line in lines if line.startswith('ok ')]
    if (proc.returncode or len(cases)<88 or
            counts != dict(tests=len(cases),fail=0,cancelled=0,skipped=0,todo=0,**{'pass':len(cases)})):
        raise RuntimeError(f'Incomplete release check {counts}, see {log}')
    report = dict(version=version, profile='offline', files=len(files), counts=counts, cad=False)
    (out/'verified.json').write_text(json.dumps(report,indent=2)+'\n','utf8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    try:
        print(json.dumps(run(parser.parse_args().out.resolve())))
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
