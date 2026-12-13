"""Run the same observer checks in two reviewed Linux source checkouts."""
import argparse
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile


def trial(root, code):
    proc = subprocess.run([sys.executable, 'runtime.py', '--backend', 'observe',
                           '--', sys.executable, '-c', code], cwd=root, capture_output=True,
                          text=True, timeout=10)
    return proc.returncode, [json.loads(s) for s in proc.stdout.splitlines()], proc.stderr


def check(root):
    with tempfile.TemporaryDirectory() as directory:
        marker = Path(directory) / 'complete'
        signal = trial(root, 'import os;os.kill(os.getpid(),15)')
        rc, output, errors = trial(root, f"""import os, time
os.write(int(os.environ['AXIOM_EVENT_FD']), b'x'*1025)
time.sleep(.2)
open({str(marker)!r},'w').close()""")
        counts = {}
        for n in (1, 32):
            samples = []
            for _ in range(24):
                code = f"""import os
os.write(int(os.environ['AXIOM_EVENT_FD']), b'{{"phase":"test"}}\\n'*{n})
os._exit(0)"""
                status, events, _ = trial(root, code)
                if status or events[-1]['phase'] != 'done':
                    raise RuntimeError('invalid burst run')
                samples.append(sum(e.get('phase') == 'test' for e in events))
            counts[str(n)] = samples
        return dict(signal_15_cli=signal[0], signal_usage=bool(signal[1][-1].get('usage')),
                    oversize=dict(status=rc, completed=marker.exists(),
                                  rejected=sum(bool(e.get('rejected')) for e in output),
                                  last_phase=output[-1].get('phase'), stderr=bool(errors)),
                    received_per_trial=counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    args = parser.parse_args()
    print(json.dumps(dict(kernel=platform.release(), arch=platform.machine(),
                          python=platform.python_version(), baseline=check(args.baseline.resolve()),
                          revised=check(Path(__file__).resolve().parents[1])), indent=2))


if __name__ == '__main__':
    main()
