"""Install the pinned upstream ZIP locally, without running its installer or editing Codex."""
import hashlib
import json
from pathlib import Path
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

HOME = Path(__file__).resolve().parent / '.mcp-0.25.0'
BASE = 'https://github.com/SergeySklyarov/Kompas3D-MCP/releases/download/v0.25.0/'
ARCHIVE = 'KompasMCP-v0.25.0-win-x64.zip'
ZIP_SHA = '4508e20702c0d10f827c859985e80bb821e36bd93064b578a8323fa4a6e8dd80'
MANIFEST_SHA = 'ce526f6bb5617f8b463a53028a919abfe151c47c62a28075272c749dbb45ac3f'


def fetch(folder, name, expected):
    target = folder / name
    with urlopen(BASE + name, timeout=90) as response:
        if not response.url.startswith('https://'):
            raise ValueError('HTTPS required')
        content = response.read(32 * 1024 * 1024)
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError('SHA-256 mismatch: ' + name)
    target.write_bytes(content)
    return target


def provision():
    if HOME.is_symlink():
        raise ValueError('MCP directory cannot be a symlink')
    if HOME.exists():
        return  # The host probe validates an existing kit. Never overwrite it.
    with tempfile.TemporaryDirectory(dir=HOME.parent) as tmp:
        stage = Path(tmp) / 'server'
        current = stage / 'current'
        current.mkdir(parents=True)
        archive = fetch(Path(tmp), ARCHIVE, ZIP_SHA)
        with ZipFile(archive) as z:
            z.extractall(current)
        fetch(current, 'release-manifest.json', MANIFEST_SHA)
        config = json.loads((current/'config/kompas-mcp.example.json').read_bytes())
        for directory in ('config', 'work', 'export', 'read', 'logs', 'journal', 'control'):
            (stage / directory).mkdir()
        config.update(read_only_roots=[str(HOME/'read')], writable_roots=[str(HOME/'work')],
                      export_roots=[str(HOME/'export')], control_copy_directory=str(HOME/'control'),
                      log_path=str(HOME/'logs/host.jsonl'), worker_log_path=str(HOME/'logs/worker.jsonl'),
                      journal_path=str(HOME/'journal/operations.jsonl'), update_check=False)
        (stage/'config/kompas-mcp.json').write_text(json.dumps(config, indent=2, ensure_ascii=False),
                                                    encoding='utf8')
        stage.rename(HOME)


if __name__ == '__main__':
    provision()
