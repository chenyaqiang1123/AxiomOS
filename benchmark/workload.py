"""Fixed work plus a blocking wait. The direct arm imports the same modules."""
import hashlib
import os
import time

from runtime import notify


def main():
    reporting = 'AXIOM_EVENT_FD' in os.environ
    payload = b'axiom' * 1000
    for phase in ('compile', 'test', 'wait', 'compile'):
        if reporting:
            notify(phase)
        if phase == 'wait':
            time.sleep(0.05)
        else:
            for _ in range(5000):
                hashlib.sha256(payload).digest()


if __name__ == '__main__':
    main()
