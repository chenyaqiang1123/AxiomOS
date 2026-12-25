"""Post-review limits of the local checks. Only temporary files and in-memory rows."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import tempfile
from contextlib import closing

from .state_trials import END, INIT, publish, restore, resume_action, train


def mixed_manifest():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        publish(root, train(INIT, 37), 'pending')
        folder = root/'37'
        raw = json.dumps(train(INIT, 20)[:2]).encode()
        (folder/'weights').write_bytes(raw)
        meta = json.loads((folder/'pending').read_text())
        meta['weights'] = sha256(raw).hexdigest()
        (folder/'committed').write_text(json.dumps(meta))
        restored = restore(root, True)
        if restored is None:
            return dict(accepted=False)
        resumed = train(restored, END-restored[-1])
        error = max(abs(a-b) for a, b in zip(resumed[:2], train(INIT, END)[:2]))
        return dict(accepted=True, cursor=restored[-1], parameter_error=round(error, 12))


def receipt(op, argument, db):
    row = db.execute('SELECT argument, result FROM effects WHERE op=?', (op,)).fetchone()
    if not row or row[0] != argument or row[1] is None:
        return 'reconcile'
    return resume_action(True, True, True, False), row[1]


def local_receipt():
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('CREATE TABLE effects(op TEXT PRIMARY KEY, argument TEXT, result TEXT)')
        db.execute("INSERT INTO effects VALUES('job-1','a','done')")
        db.commit()
        action, result = receipt('job-1', 'a', db)
        changed = receipt('job-1', 'b', db)
        db.execute('UPDATE effects SET result=NULL')
        return dict(action=action, result=result, changed=changed,
                    missing=receipt('job-2', 'a', db), absent_result=receipt('job-1', 'a', db),
                    rows=db.execute('SELECT COUNT(*) FROM effects').fetchone()[0])


def report():
    return dict(mixed_manifest=mixed_manifest(), receipt=local_receipt())


if __name__ == '__main__':
    print(json.dumps(report(), indent=2))
