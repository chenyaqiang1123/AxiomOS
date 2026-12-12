"""Entrypoint for the observation-only zipapp."""
import json
import os
import sys

from runtime import Observe, run


def main():
    if len(sys.argv) < 3 or sys.argv[1] != '--':
        sys.exit('usage: python3 -I observe.pyz -- COMMAND [ARG ...]')
    if os.geteuid() == 0:
        sys.exit('use an unprivileged account')
    rc = run(sys.argv[2:], Observe(),
             lambda event: print(json.dumps(event), flush=True))
    return rc if rc >= 0 else 128 - rc


if __name__ == '__main__':
    sys.exit(main())
