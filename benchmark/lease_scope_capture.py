"""Atomically bound and publish the lease-scope evidence stream."""
import json
from pathlib import Path
import sys
from .lease_scope import check, run


def capture(path):
    if path.exists(): raise FileExistsError(path)
    data = bytearray(); count = 0
    for count, row in enumerate(run(), 1):
        data.extend((json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode())
        check(len(data) <= 1024 ** 2 and count <= 360, "evidence budget")
    check(count == 360, "incomplete sweep")
    with path.open("xb") as out: out.write(data)


if __name__ == "__main__": capture(Path(sys.argv[1]))
