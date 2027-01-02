"""Single-publisher, bounded, atomic capture of A28 recovery write faults."""
import argparse
import os
from pathlib import Path
import tempfile

from .pin_revalidate_recovery_faults import (
    MAX_BYTES, ROW_COUNT, check, encoded_rows, protected_errors,
    protocol_check, run_matrix,
)


def capture(path):
    """Publish only a complete validated sweep; never replace an existing target.

    This is a single-publisher contract, not a concurrent no-clobber primitive.
    protocol_check independently replays the matrix before publication.
    """
    path = Path(path)
    if os.path.lexists(path):
        raise FileExistsError(path)
    check(not protected_errors(), 'protected file drift')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'wb') as out:
            rows, size = [], 0
            for row in run_matrix():
                check(len(rows) < ROW_COUNT, 'too many rows')
                encoded = encoded_rows([row])
                size += len(encoded)
                check(size <= MAX_BYTES, 'evidence budget exceeded')
                out.write(encoded)
                rows.append(row)
            check(len(rows) == ROW_COUNT, 'incomplete sweep')
            result = protocol_check(rows)
            check(not result['differences'], 'frozen expectation mismatch')
            errors = [e for e in result['unavailable'] if e != 'archive missing']
            check(not errors, 'protocol validation failed: ' + repr(errors))
            out.flush()
            os.fsync(out.fileno())
        check(not protected_errors(), 'protected file drift before publication')
        if os.path.lexists(path):
            raise FileExistsError(path)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    capture(args.out)


if __name__ == '__main__':
    main()
