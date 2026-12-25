"""Bound the result stream only. Do not cap temporary database WAL writes."""
import json
from pathlib import Path
import sys

from .check_use import check, run


def capture(path):
    if path.exists():
        raise FileExistsError(path)
    data = bytearray()
    count = 0
    for count, row in enumerate(run(), 1):
        data.extend((json.dumps(row, sort_keys=True, separators=(',', ':')) + '\n').encode())
        check(len(data) <= 1024**2 and count <= 160, 'evidence budget')
    check(count == 160, 'incomplete sweep')
    with path.open('xb') as out:
        out.write(data)


if __name__ == '__main__':
    capture(Path(sys.argv[1]))
