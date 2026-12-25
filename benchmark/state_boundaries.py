"""Finite controls for state reuse. No vendor runtime or external I/O."""
from collections import Counter
from dataclasses import dataclass, replace
from itertools import permutations
import json
from math import exp

BLOCK = 4
EPS = 1e-10


@dataclass(frozen=True)
class Request:
    tokens: tuple
    adapter: int = 1
    image: int = 1
    scope: int = 1


def cases(seed):
    tokens = (seed + 1, 6, 7, 8, 9, 0, 11, 12, 13, 14, 15, 16, 17, 18)
    req = Request(tokens)
    return req, {
        "same": req,
        "first": replace(req, tokens=(seed + 41,) + tokens[1:]),
        "middle": replace(req, tokens=tokens[:6] + (51,) + tokens[7:]),
        "adapter": replace(req, adapter=2),
        "image": replace(req, image=2),
        "scope": replace(req, scope=2),
        "tail": replace(req, tokens=tokens[:-1] + (60,)),
        "filled": replace(req, tokens=tokens + (19, 20)),
    }


def keys(req, omit=None):
    """Structural keys at aligned positions, only for completed blocks."""
    parent = None
    for pos in range(0, len(req.tokens) - BLOCK + 1, BLOCK):
        parent = (
            None if omit == "parent" else parent,
            () if omit == "tokens" else req.tokens[pos:pos + BLOCK],
            None if omit == "adapter" else req.adapter,
            req.image if pos <= 5 < pos + BLOCK and omit != "image" else None,
            req.scope if pos == 0 and omit != "scope" else None,
        )
        yield parent


def states(req):
    """Two scalar KV layers. Layer 2 sees causal attention from layer 1."""
    history = []
    values = []
    for pos, token in enumerate(req.tokens):
        x = token * .01 + .2 * req.adapter + (.3 * req.image if pos == 5 else 0)
        history.append(x)
        weights = [exp(x * h) for h in history]
        y = x + sum(w * .75 * h for w, h in zip(weights, history)) / sum(weights)
        values.extend((x, .75 * x, y, .8 * y))
        if len(history) % BLOCK == 0:
            yield tuple(values)
            values = []


def cache():
    result = {}
    for seed in range(32):
        base, variants = cases(seed)
        reference = list(states(base))
        for name, variant in variants.items():
            actual = list(states(variant))
            mismatch = [max(abs(x - y) for x, y in zip(a, b)) > EPS
                        for a, b in zip(reference, actual)]
            forbidden = base.scope != variant.scope
            for mode in ("full", "parent", "tokens", "adapter", "image", "scope"):
                by_case = result.setdefault(mode, {}).setdefault(name, {})
                pairs = list(zip(keys(base, mode), keys(variant, mode)))
                for policy in ("independent", "prefix"):
                    counts = by_case.setdefault(policy, Counter(
                        hits=0, wrong_kv=0, wrong_scope=0, missed_valid=0))
                    contiguous = True
                    for (old, new), wrong in zip(pairs, mismatch):
                        contiguous = contiguous and old == new
                        hit = old == new if policy == "independent" else contiguous
                        counts["hits"] += hit
                        counts["wrong_kv"] += hit and wrong
                        counts["wrong_scope"] += hit and forbidden
                        counts["missed_valid"] += not (hit or wrong or forbidden)
    return result


ORIGIN = (0, 1, 4, 5)
PEERS = (2, 3, 6, 7)
NODES = frozenset(range(8))
A = frozenset(range(4))
B = NODES - A
FAULTS = {"node0": {0}, "domain_A": A, "domain_B": B, "cluster": NODES}


def recover(peers, lost, ready, cloud_steps):
    """Use a complete generation. Cloud contains committed steps only."""
    # A partial or aliased assignment violates this experiment's fixed budget.
    # Validate before all() can short-circuit or zip() can truncate a mapping.
    if (not isinstance(peers, (tuple, list)) or len(peers) != len(ORIGIN)
            or any(type(node) is not int for node in peers)
            or set(peers) != set(PEERS)):
        raise ValueError("expected one distinct peer from PEERS per origin")
    if all(src not in lost or (dst in ready and dst not in lost)
           for src, dst in zip(ORIGIN, peers)):
        return 110
    return max(cloud_steps, default=None)


def placement():
    result = {}
    for peers in permutations(PEERS):
        far = sum((p in A) != (q in A) for p, q in zip(ORIGIN, peers))
        row = result.setdefault(str(far), dict(placements=0, domain_ok=0,
                                domain_trials=0, trials=[0]*9, kept110=[0]*9))
        row["placements"] += 1
        for mask in range(256):
            lost = {n for n in NODES if mask & (1 << n)}
            kept = recover(peers, lost, PEERS, (100,)) == 110
            row["trials"][len(lost)] += 1
            row["kept110"][len(lost)] += kept
            if lost in (A, B):
                row["domain_trials"] += 1
                row["domain_ok"] += kept
    return result


def cloud_versions(uploaded, published):
    """The publication flag is independent of how many shards have arrived."""
    if (type(uploaded) is not int or not 0 <= uploaded <= len(ORIGIN)
            or type(published) is not bool or (published and uploaded != len(ORIGIN))):
        raise ValueError("invalid upload/publication state")
    return (110,) if published else ()


def timeline(*, split_commit=True):
    # The original schedule published at tick 5. Post-review we add one
    # fully uploaded, unpublished tick before the publication event.
    stages = [(0, False)] * 4 + [(3, False)]
    if split_commit:
        stages.append((4, False))
    stages.append((4, True))
    result = {}
    for near, far in ((1, 3), (3, 1), (2, 2)):
        times = result[f"{near}/{far}"] = {}
        for label, peers in (("near", PEERS), ("mixed", (2, 6, 3, 7)),
                             ("far", (6, 7, 2, 3))):
            rows = times[label] = []
            for tick, (uploaded, published) in enumerate(stages):
                ready = [q for p, q in zip(ORIGIN, peers)
                         if tick >= (near if (p in A) == (q in A) else far)]
                committed = cloud_versions(uploaded, published)
                cloud = (100,) + committed
                outcomes = {k: recover(peers, loss, ready, cloud)
                            for k, loss in FAULTS.items()}
                outcomes["cloud_only"] = recover(peers, (), ready, ())
                outcomes["cluster_and_cloud"] = recover(peers, NODES, ready, ())
                outcomes["cluster_old_deleted"] = recover(peers, NODES, ready, committed)
                rows.append(dict(tick=tick, peers_ready=ready, uploaded=uploaded,
                                 recovered_step=outcomes))
                if split_commit:
                    rows[-1]["published"] = published
    return result


def run():
    """Reproduce the historical archive using its explicit co-commit schedule."""
    return dict(cache=cache(), placements=placement(), timeline=timeline(split_commit=False))


def review():
    """Post-review evidence. Keep the original six ticks and archive intact."""
    invalid = []
    for peers, lost, ready in [((), NODES, ()), ((2, 3, 6), {5}, ()),
                               ((2, 2, 6, 7), {0, 1}, (2,)),
                               ((2, 3, 6, 7, 8), set(), ())]:
        try:
            recover(peers, lost, ready, (100,))
        except ValueError:
            invalid.append(dict(peers=list(peers), lost=sorted(lost),
                                ready=list(ready), rejected=True))
        else:
            raise AssertionError("invalid mapping accepted")
    return dict(invalid=invalid, timeline=timeline())


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--review", action="store_true")
    args = parser.parse_args()
    print(json.dumps(review() if args.review else run(), sort_keys=True, indent=2))
