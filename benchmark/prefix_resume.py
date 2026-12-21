"""Offline split-directory validation. Output one JSON record per decision."""
from contextlib import ExitStack, closing
from dataclasses import dataclass, replace
import json
import sqlite3

SHARDS = 4
LENGTHS = (16, 64, 256)
VALID = ("same", "tail", "unrelated", "lost_receipt", "migrated")
INVALID = ("token", "image", "adapter", "scope", "evicted", "rebound", "last")
OUTSIDE = "reused_generation"
EVENTS = VALID + INVALID + (OUTSIDE,)
METHODS = ("full", "suffix", "identity", "guarded")


@dataclass(frozen=True)
class Request:
    tokens: tuple
    adapter: int = 1
    image: int = 1
    scope: int = 1

    def blocks(self):
        for i in range(len(self.tokens) // 4):
            yield (self.tokens[4*i:4*i+4], self.adapter,
                   self.image if i == 2 else None, self.scope if i == 0 else None)


def chain(pool, blocks, parent=0):
    """Intern exact tuples, reserving zero for the root."""
    out = []
    for block in blocks:
        parent = pool.setdefault((parent, block), len(pool) + 1)
        out.append(parent)
    return out


@dataclass(frozen=True)
class Receipt:
    end: int
    parent: int
    generations: tuple


class Directory:
    def __init__(self, stack, entries):
        self.parts = []
        self.queries = 0
        for shard in range(SHARDS):
            db = stack.enter_context(closing(sqlite3.connect(":memory:")))
            db.execute("CREATE TABLE slots(pos INTEGER PRIMARY KEY, ident INTEGER)")
            db.executemany("INSERT INTO slots VALUES(?, ?)",
                           [(i, entries[i]) for i in range(shard, len(entries), SHARDS)])
            db.execute("CREATE TABLE generation(value INTEGER)")
            db.execute("INSERT INTO generation VALUES(1)")
            db.commit()
            self.parts.append(db)

    def _batches(self, sql, args=()):
        """Keep the source connection until the caller has checked its rows."""
        if len(self.parts) != SHARDS or len(set(self.parts)) != SHARDS:
            raise ValueError("expected four distinct shards")
        batches = []
        for db in self.parts:
            self.queries += 1
            batches.append(list(db.execute(sql, args)))
        return batches

    def read(self, sql, args=()):
        return [row for rows in self._batches(sql, args) for row in rows]

    def slots(self, start, end):
        sql = "SELECT pos,ident FROM slots WHERE pos>=? AND pos<?"
        return [(shard, pos, ident)
                for shard, rows in enumerate(self._batches(sql, (start, end)))
                for pos, ident in rows]

    def generations(self):
        batches = self._batches("SELECT value FROM generation")
        if any(len(rows) != 1 or type(rows[0][0]) is not int or rows[0][0] < 1
               for rows in batches):
            raise ValueError("expected one positive generation per shard")
        return tuple(rows[0][0] for rows in batches)

    def inject(self, event, n, replacement):
        # No reads below count towards a decision. A migration copies to a
        # different connection and the old connection is no longer addressed.
        pos = n - 1 if event == "last" else 0
        index = pos % SHARDS
        db = self.parts[index]
        if event == "migrated":
            db.backup(replacement)
            self.parts[index] = db = replacement
        if event in ("evicted", "last", OUTSIDE):
            db.execute("DELETE FROM slots WHERE pos=?", (pos,))
        if event == "rebound":
            db.execute("UPDATE slots SET ident=-1 WHERE pos=0")
        if event in ("evicted", "last", "rebound", "unrelated", "migrated"):
            db.execute("UPDATE generation SET value=value+1")
        db.commit()


def observed_valid(db, original, initial, resumed):
    """Offline oracle over actual slots, outside the measured decision.

    The reference offset of each stored object is fixed when the fixture is
    created. Read every partition directly, without using decision(), chain(),
    generation values or the name of the injected event.
    """
    n = len(resumed.tokens) // 4
    if n == 0 or n > len(initial):
        return False
    if len(set(initial)) != len(initial):
        raise ValueError("non-unique source binding")
    origins = {ident: offset for offset, ident in enumerate(initial)}
    seen = set()
    for shard, part in enumerate(db.parts):
        for pos, ident in part.execute("SELECT pos,ident FROM slots"):
            if not 0 <= pos < n:
                continue
            if pos in seen or pos % SHARDS != shard or origins.get(ident) != pos:
                return False
            seen.add(pos)
    return (len(seen) == n and original.tokens[:4*n] == resumed.tokens[:4*n]
            and original.scope == resumed.scope and original.adapter == resumed.adapter
            and (n <= 2 or original.image == resumed.image))


def decision(db, method, receipt, cut, current, blocks, pool):
    """Validate an all-or-nothing request against a quiescent directory."""
    if type(cut) is not int or not 0 < cut < len(current):
        raise ValueError("expected an interior cut in a nonempty request")
    before = db.queries
    start = 0
    checks = 0
    expected = current
    extra = 0
    if method not in METHODS:
        raise ValueError(method)
    if method != "full" and receipt and receipt.end == cut:
        if method == "suffix":
            start = cut
            # Intentionally seed the suffix with the recorded parent, even
            # when the resumed input now implies a different parent.
            expected = current[:cut] + chain(pool, blocks[cut:], receipt.parent)
            extra = len(current) - cut
        elif receipt.parent == current[cut-1]:
            if method == "identity":
                start = cut
            else:
                generations = db.generations()
                checks = len(generations)
                if generations == receipt.generations:
                    start = cut
    rows = db.slots(start, len(expected))
    # Shard identity comes from the connection, not the returned position.
    accepted = (len(rows) == len(expected) - start and
                len({i for _, i, _ in rows}) == len(rows) and
                all(start <= i < len(expected) and i % SHARDS == shard and expected[i] == v
                    for shard, i, v in rows))
    return dict(accepted=accepted, start=start, fallback=method != "full" and start == 0,
                rows=len(rows), generations=checks, queries=db.queries-before,
                payload=16*len(rows) + 8*checks, identities=len(current)+extra)


def trial(n, cut, event):
    if (type(n) is not int or type(cut) is not int or event not in EVENTS
            or not 3 <= cut < n):
        raise ValueError((n, cut, event))
    original = Request(tuple(range(4*n + 2)))
    resumed = original
    if event == "token":
        resumed = replace(original, tokens=(-1,) + original.tokens[1:])
    elif event == "tail":
        resumed = replace(original, tokens=original.tokens[:-1] + (-1,))
    elif event in ("scope", "adapter", "image"):
        resumed = replace(original, **{event: 2})

    # Expected fixture state. Cross-check it against the observed database below.
    # A rebound slot has a different source. Unrelated writes touch no slot.
    sources = list(original.blocks())
    if event in ("evicted", OUTSIDE):
        sources[0] = None
    elif event == "rebound":
        sources[0] = ("foreign",)
    elif event == "last":
        sources[-1] = None
    valid = (resumed.tokens[:4*n] == original.tokens[:4*n] and
             (resumed.adapter, resumed.image, resumed.scope) ==
             (original.adapter, original.image, original.scope) and
             sources == list(original.blocks()))

    pool = {}
    initial = chain(pool, original.blocks())
    with ExitStack() as stack:
        db = Directory(stack, initial)
        # Prior prefix verification is a sunk cost shared by all methods.
        seen = db.slots(0, cut)
        if len(seen) != cut or set(seen) != {(i % SHARDS, i, initial[i]) for i in range(cut)}:
            raise RuntimeError("unverified initial prefix")
        before_parts = tuple(db.parts)
        receipt = Receipt(cut, initial[cut-1], db.generations())
        if receipt.generations != (1,) * SHARDS:
            raise RuntimeError("unexpected initial generations")
        if event == "lost_receipt":
            receipt = None
        destination = (stack.enter_context(closing(sqlite3.connect(":memory:")))
                       if event == "migrated" else None)
        db.inject(event, n, destination)
        # Also detect a wrong mutation that happens to leave validity unchanged.
        fixture = {i: initial[i] if source != ("foreign",) else -1
                   for i, source in enumerate(sources) if source is not None}
        # Fixture audit only. Keep direct observations outside decision costs.
        target = (n - 1) % SHARDS if event == "last" else 0
        advances = event in {"last", "evicted", "rebound", "unrelated", "migrated"}
        if len(db.parts) != SHARDS:
            raise RuntimeError("wrong shard count after injection")
        for shard, part in enumerate(db.parts):
            expected = destination if event == "migrated" and shard == 0 else before_parts[shard]
            if part is not expected:
                raise RuntimeError("wrong connection after injection")
            found = dict(part.execute("SELECT pos,ident FROM slots"))
            if found != {i: v for i, v in fixture.items() if i % SHARDS == shard}:
                raise RuntimeError("wrong slot after injection")
        for shard, part in enumerate(db.parts):
            versions = list(part.execute("SELECT value FROM generation"))
            if versions != [(1 + int(advances and shard == target),)]:
                raise RuntimeError("wrong generation after injection")
        actual = observed_valid(db, original, initial, resumed)
        if actual != valid:
            raise RuntimeError("injected fixture differs from observed directory")
        valid = actual
        blocks = list(resumed.blocks())
        for method in METHODS:
            current = chain(pool, blocks)
            result = decision(db, method, receipt, cut, current, blocks, pool)
            yield dict(n=n, cut=cut, event=event, method=method, valid=valid,
                       false_accept=result["accepted"] and not valid,
                       false_reject=valid and not result["accepted"], **result)


def run():
    for n in LENGTHS:
        for cut in (n//2, n-4):
            for event in EVENTS:
                yield from trial(n, cut, event)


if __name__ == "__main__":
    count = 0
    for count, row in enumerate(run(), 1):
        print(json.dumps(row, sort_keys=True, separators=(",", ":")))
    if count != 312:
        raise RuntimeError("incomplete matrix")
