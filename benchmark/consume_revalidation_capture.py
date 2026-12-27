"""Atomically publish bounded consume-revalidation evidence."""
import json
from pathlib import Path
import sys
from .consume_revalidation import check, run

def capture(path):
    if path.exists(): raise FileExistsError(path)
    data = bytearray(); count = 0
    for count, row in enumerate(run(), 1):
        data.extend((json.dumps(row, sort_keys=True, separators=(",", ":"))+"\n").encode())
        check(count <= 60 and len(data) <= 1024**2, "evidence budget")
    check(count == 60, "incomplete sweep")
    with path.open("xb") as out: out.write(data)

if __name__ == "__main__": capture(Path(sys.argv[1]))
