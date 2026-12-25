"""Local counterexamples for checkpoint publication and resumed tool effects."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import tempfile

SAMPLES = ((-1., -1.7), (0.5, 1.2), (2., 4.4), (0., 0.3), (1., 2.1), (-2., -3.9), (3., 6.2))
INIT = (0., 0., 0., 0., 0)
END = 80


def train(state, steps):
    w, b, vw, vb, cursor = state
    for _ in range(steps):
        x, y = SAMPLES[cursor % len(SAMPLES)]
        error = x*w+b-y
        vw, vb = 0.8*vw+x*error, 0.8*vb+error
        w, b = w-0.03*vw, b-0.03*vb
        cursor += 1
    return w, b, vw, vb, cursor


def publish(root, state, stop):
    generation = root/str(state[-1])
    generation.mkdir()
    manifest = {}
    for name, values in [('weights', state[:2]), ('optimizer', state[2:])]:
        raw = json.dumps(values).encode()
        (generation/name).write_bytes(raw)
        manifest[name] = sha256(raw).hexdigest()
        if name == stop:
            return
    (generation/'pending').write_text(json.dumps(manifest))
    if stop != 'pending':
        (generation/'pending').replace(generation/'committed')


def restore(root, require_commit):
    for folder in sorted(root.iterdir(), key=lambda p: int(p.name), reverse=True):
        if require_commit and not (folder/'committed').is_file():
            continue
        try:
            parts = {n: (folder/n).read_bytes() for n in ('weights', 'optimizer')}
            if require_commit:
                meta = json.loads((folder/'committed').read_bytes())
                if meta != {n: sha256(v).hexdigest() for n,v in parts.items()}:
                    continue
            state = tuple(json.loads(parts['weights'])+json.loads(parts['optimizer']))
            if len(state) == 5 and state[-1] == int(folder.name):
                return state
        except (OSError, ValueError, TypeError):
            pass
        if not require_commit:
            return None


def training():
    reference = train(INIT, END)
    state = train(INIT, 37)
    variants = dict(full=state, weights_only=(*state[:2], 0., 0., 0),
                    no_momentum=(*state[:2], 0., 0., 37), no_position=(*state[:4], 0))
    errors = {}
    for name, start in variants.items():
        out = train(start, END-37)
        errors[name] = round(max(abs(a-b) for a,b in zip(out[:2], reference[:2])), 12)
    cases = {}
    for stage in ('weights', 'optimizer', 'pending', 'committed', 'damaged'):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            publish(root, train(INIT, 20), 'committed')
            publish(root, state, stage)
            if stage == 'damaged':
                (root/'37'/'weights').write_bytes((root/'20'/'weights').read_bytes())
            latest, safe = restore(root, False), restore(root, True)
            if safe is None or train(safe, END-safe[-1]) != reference:
                raise ValueError('resume diverged')
            cases[stage] = dict(latest_step=latest[-1] if latest else None,
                latest_exact=bool(latest and train(latest, END-latest[-1]) == reference),
                committed_step=safe[-1], committed_exact=True)
    return dict(max_parameter_error=errors, recovery=cases)


def resume_action(run_ok, workspace_ok, known_effect, atomic_dedup):
    if not run_ok or not workspace_ok:
        return 'reconcile'
    if known_effect:
        return 'reuse_receipt'
    return 'retry_with_same_id' if atomic_dedup else 'reconcile'


def effect_trial(dedup):
    # The effect itself is one SQLite row. No network or external side effects.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/'service.sqlite'
        client = Path(tmp)/'workspace.json'
        client.write_text(json.dumps({'op': 'run7-step3', 'done': False}))
        for attempt in range(2):
            pending = json.loads(client.read_text())
            db = sqlite3.connect(path)
            try:
                with db:
                    db.execute('CREATE TABLE IF NOT EXISTS effects(op TEXT PRIMARY KEY)')
                    key = pending['op'] if dedup else f"attempt-{attempt}"
                    db.execute('INSERT OR IGNORE INTO effects VALUES (?)', (key,))
                if attempt == 0:
                    continue  # Effect committed. Local completion not yet recorded.
                count = db.execute('SELECT COUNT(*) FROM effects').fetchone()[0]
                client.write_text(json.dumps(dict(pending, done=True)))
            finally:
                db.close()
        return count


def report():
    return dict(training=training(), agent=dict(blind_effects=effect_trial(False),
        deduplicated_effects=effect_trial(True),
        workspace_drift=resume_action(True, False, True, True),
        run_missing=resume_action(False, True, False, True),
        unknown_effect=resume_action(True, True, False, False),
        receipt=resume_action(True, True, True, False),
        idempotent=resume_action(True, True, False, True)))


if __name__ == '__main__':
    print(json.dumps(report(), indent=2))
