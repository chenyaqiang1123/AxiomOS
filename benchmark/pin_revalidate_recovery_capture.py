"""Atomically publish the bounded pin-revalidate-recovery evidence sweep."""
import json
import os
from pathlib import Path
import argparse
import tempfile

from .pin_revalidate_recovery import check, run_matrix, protocol_check

MAX_BYTES = 1024 ** 2
ROW_COUNT = 120


def capture(path):
    """Write all validated rows to *path*, publishing only a complete sweep."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
    count = 0
    size = 0
    rows = []
    try:
        with os.fdopen(fd, "wb") as out:
            for count, row in enumerate(run_matrix(), 1):
                check(count <= ROW_COUNT, "too many rows")
                encoded = (json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
                size += len(encoded)
                check(size <= MAX_BYTES, "evidence budget")
                out.write(encoded)
                rows.append(row)
            check(count == ROW_COUNT, "incomplete sweep")
            result = protocol_check(rows)
            check(not result['differences'], 'frozen expectation mismatch')
            check(not [e for e in result['unavailable'] if e != 'archive missing'],
                  'protocol validation failed: ' + repr(result['unavailable']))
            out.flush()
            os.fsync(out.fileno())
        if path.exists():
            raise FileExistsError(path)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', nargs='?')
    parser.add_argument('--out')
    args = parser.parse_args()
    if bool(args.output) == bool(args.out):
        parser.error('provide one OUTPUT or --out OUTPUT')
    capture(args.output or args.out)
