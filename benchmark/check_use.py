"""Scheduled SQLite interleavings for a single logical slot."""
from contextlib import ExitStack, closing
import json
from pathlib import Path
import sqlite3
import tempfile

METHODS = ("once", "recheck", "snapshot", "pin", "conditional")
EVENTS = ("none", "other", "move", "delete", "rebind", "recreate", "revoke", "reuse")
CUTS = ("before_v", "after_v", "after_r", "after_u")
PROTECTED = {"move", "delete", "rebind", "recreate", "reuse"}
GUARD = "slot=1 AND generation=7 AND allowed=1"
BASE = ("A", 1, 7, 1, 0)
FINAL = dict(none=BASE, other=BASE, move=("A", 1, 7, 1, 1), delete=None,
             rebind=("B", 2, 8, 1, 0), recreate=("A", 2, 8, 1, 0),
             revoke=("A", 1, 7, 0, 0), reuse=("B", 2, 7, 1, 0))


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def setup(stack, path):
    conns = [stack.enter_context(closing(sqlite3.connect(
        path, isolation_level=None, timeout=1))) for _ in range(3)]
    reader, writer, witness = conns
    check(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == 'wal', 'WAL unavailable')
    writer.execute("""CREATE TABLE slots(slot INTEGER PRIMARY KEY, payload TEXT,
                   incarnation INTEGER, generation INTEGER, allowed INTEGER,
                   location INTEGER, refs INTEGER DEFAULT 0 CHECK(refs>=0))""")
    witness.execute("PRAGMA query_only=ON")
    return reader, writer, witness


def reset(writer):
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("DELETE FROM slots")
    writer.execute("INSERT INTO slots VALUES(1,'A',1,7,1,0,0),(2,'X',9,3,1,0,0)")
    writer.commit()


def change(writer, event):
    writer.execute("BEGIN IMMEDIATE")
    target = writer.execute("SELECT refs FROM slots WHERE slot=1").fetchone()
    if event in PROTECTED and target[0]:
        writer.rollback()
        return False
    if event in ("delete", "recreate"):
        writer.execute("DELETE FROM slots WHERE slot=1")
        if event == "recreate":
            writer.execute("INSERT INTO slots VALUES(1,'A',2,8,1,0,0)")
    elif event in ("rebind", "reuse"):
        writer.execute("""UPDATE slots SET payload='B', incarnation=2,
                       generation=? WHERE slot=1""", (8 if event == "rebind" else 7,))
    elif event == "move":
        writer.execute("UPDATE slots SET location=1 WHERE slot=1")
    elif event == "revoke":
        writer.execute("UPDATE slots SET allowed=0 WHERE slot=1")
    elif event == "other":
        writer.execute("UPDATE slots SET payload='Y', generation=4 WHERE slot=2")
    else:
        check(event == "none", "unknown operation")
    writer.commit()
    return True


def observe(witness):
    return witness.execute("""SELECT payload,incarnation,generation,allowed,location
                            FROM slots WHERE slot=1""").fetchone()


def reserve(reader, method):
    if method == "pin":
        return reader.execute("UPDATE slots SET refs=refs+1 WHERE " + GUARD).rowcount == 1
    if method == "snapshot":
        reader.execute("BEGIN")
    return reader.execute("SELECT 1 FROM slots WHERE " + GUARD).fetchone() is not None


def trial(reader, writer, witness, method, event, cut):
    check(method in METHODS and event in EVENTS and cut in CUTS, 'bad case')
    reset(writer)
    deferred = False
    if cut == "before_v":
        check(change(writer, event), "unexpected pre-validation delay")
    passed = reserve(reader, method)
    if cut == "after_v":
        deferred = not change(writer, event)
    allowed = passed
    if passed and method == "recheck":
        allowed = reserve(reader, method)
    if cut == "after_r":
        deferred = not change(writer, event)

    # No scheduling point between this independent observation and U.
    actual = observe(witness)
    expected = BASE if cut == "after_u" or deferred else FINAL[event]
    check(actual == expected, "unexpected state at use")
    valid = actual is not None and actual[0:2] == ("A", 1) and actual[3] == 1
    value = None
    if allowed:
        where = GUARD if method == "conditional" else "slot=1"
        row = reader.execute("SELECT payload FROM slots WHERE " + where).fetchone()
        if row is not None:
            value = row[0]
    if method == "snapshot":
        reader.commit()
    if method == "pin" and passed:
        count = reader.execute("UPDATE slots SET refs=refs-1 WHERE slot=1").rowcount
        check(count == 1, "lost protected slot")
    if deferred or cut == "after_u":
        check(change(writer, event), "undrained write")
    check(observe(witness) == FINAL[event], "writer outcome drift")
    check(witness.execute("SELECT payload FROM slots WHERE slot=2").fetchone()[0]
          == ("Y" if event == "other" else "X"), "other slot drift")
    check(witness.execute("SELECT sum(refs) FROM slots").fetchone()[0] == 0, "reference leak")
    return dict(method=method, event=event, cut=cut, observed=actual, passed=passed,
                read_attempted=allowed, delivered=value, deferred=deferred, valid=valid,
                wrong=value is not None and (not valid or value != "A"),
                rejected_valid=valid and value is None,
                missing=actual is None,
                revoked_delivery=value is not None and actual is not None and not actual[3])


def run():
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        conns = setup(stack, Path(tmp)/'events.sqlite')
        for method in METHODS:
            for event in EVENTS:
                for cut in CUTS:
                    yield trial(*conns, method, event, cut)


if __name__ == '__main__':
    rows = list(run())
    check(len(rows) == 160, 'incomplete sweep')
    for row in rows:
        print(json.dumps(row, sort_keys=True, separators=(',', ':')))
