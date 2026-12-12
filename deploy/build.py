"""Build a deterministic, observation-only launcher with the standard library."""
import hashlib
from pathlib import Path
import sys
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]


def build(target):
    files = {'__main__.py': 'deploy/observe.py', 'runtime.py': 'runtime.py',
             'lifecycle.py': 'lifecycle.py', 'LICENSE': 'LICENSE'}
    with ZipFile(target, 'x') as archive:
        for name, path in files.items():
            archive.writestr(ZipInfo(name), (ROOT / path).read_bytes())
    return hashlib.sha256(target.read_bytes()).hexdigest()


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('usage: python3 deploy/build.py OUTPUT.pyz')
    path = Path(sys.argv[1])
    print(build(path), ' ', path, sep='')
