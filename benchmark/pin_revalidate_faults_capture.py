"""Atomically publish the bounded pin-revalidate-faults evidence sweep."""
import json
import os
from pathlib import Path
import sys
import tempfile

from .pin_revalidate_faults import check, run_matrix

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
    try:
        with os.fdopen(fd, "wb") as out:
            for count, row in enumerate(run_matrix(), 1):
                check(count <= ROW_COUNT, "too many rows")
                encoded = (json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
                size += len(encoded)
                check(size <= MAX_BYTES, "evidence budget")
                out.write(encoded)
            out.flush()
            os.fsync(out.fileno())
        check(count == ROW_COUNT, "incomplete sweep")
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python3 -m benchmark.pin_revalidate_faults_capture OUTPUT")
    capture(Path(sys.argv[1]))
