"""Offline paired analysis for the fixed container recovery protocol."""
import errno
import json
from pathlib import Path
import random
from statistics import fmean, median

from benchmark.box_control import FULL, HOT, MIB, require
from benchmark.box_state import ARMS, BLOCKS, LEAD, SEED, WAIT, SECOND, schedule, second_schedule


def validate(r, second=False):
    arm = r['arm']
    for name in ('before', 'pre', 'due', 'after'):
        snap = r[name]
        require(len(snap) == 4 and all(type(x) is int and x >= 0 for x in snap),
                'bad memory counters')
    require(r['before'][0] >= 46*MIB, 'cold initial state')
    require(arm in (SECOND if second else ARMS) and r['status'] in (0, errno.EAGAIN), 'bad arm or reclaim')
    if arm in ('live', 'freeze'):
        require(r['reclaim'] == r['status'] == 0, 'unscheduled reclaim')
    else:
        require(r['reclaim'] > 0, 'missing reclaim')
    if arm == 'live':
        require(r['freeze'] == r['thaw'] == 0, 'wrong control')
    else:
        require(r['freeze'] > 0 and r['thaw'] > 0, 'missing transition')
    if second:
        require(len(r['resident']) == 2 and all(0 <= n <= FULL for n in r['resident']),
                'bad residency')
        if arm.startswith('stage_'):
            require(r['rest_bytes'] == 2*(FULL-HOT) and
                    0 < r['rest_us'] <= r['final'][0]-r['reply'], 'missing second stage')
        else:
            require('rest_bytes' not in r and 'rest_us' not in r, 'extra stage')
    if arm.startswith(('early_', 'stage_')) or arm == 'at_return':
        require(r['count'] == (FULL if arm in ('early_full', 'at_return') else HOT)*2,
                'partial or wrong advice')
        require(r['advise'] > 0, 'no advice time')
        if arm == 'at_return':
            require(r['aid'] == r['fired'], 'wrong synchronous advice time')
        else:
            require(r['pre_at'] <= r['aid'] <= r['due_at'], 'wrong early advice time')
    else:
        require(r['aid'] == r['advise'] == r['count'] == 0, 'unscheduled advice')
    for field in ('hot', 'final'):
        require(len(r[field]) == 4 and min(r[field]) >= 0, 'bad scan')
    a, b, _, _ = r['hot']
    c, d, _, _ = r['final']
    require(WAIT-LEAD <= r['pre_at'] <= r['due_at'] <= r['fired'] <= a <= b
            <= r['reply'] <= c <= d <= r['complete'] and r['due_at'] >= WAIT-2000
            and r['fired'] >= WAIT, 'event order')


def measure(r, second=False):
    validate(r, second)
    obs = dict(
        hot_ms=(r['reply']-WAIT)/1000, full_ms=(r['complete']-WAIT)/1000,
        freed=(r['before'][0]-r['pre'][0])/MIB,
        swap_growth=(r['pre'][1]-r['before'][1])/MIB,
        anon_freed=(r['before'][2]-r['pre'][2])/MIB,
        file_freed=(r['before'][3]-r['pre'][3])/MIB,
        regrowth=(r['due'][0]-r['pre'][0])/MIB,
        remaining_savings=(r['before'][0]-r['due'][0])/MIB,
        freeze_ms=r['freeze']/1000, thaw_ms=r['thaw']/1000,
        reclaim_ms=r['reclaim']/1000, advise_ms=r['advise']/1000,
        late_ms=(r['fired']-WAIT)/1000, hot_major=r['hot'][3], full_major=r['final'][3])
    if second:
        obs.update(anon_resident=r['resident'][0]/MIB, file_resident=r['resident'][1]/MIB,
                   rest_ms=r.get('rest_us', 0)/1000)
    return obs


def load(arch, second=False):
    prefix = 'box-staged' if second else 'box'
    path = Path(__file__).with_name(f'{prefix}-1-{arch}.json')
    return json.loads(path.read_text())


def evaluate(bundle, second=False):
    rows = bundle['rows']
    order = list(second_schedule() if second else schedule())
    require([(r['b'], r['arm']) for r in rows] == order, 'wrong schedule')
    by_arm = {}
    summary = {}
    for arm in (SECOND if second else ARMS):
        group = [r for r in rows if r['arm'] == arm]
        obs = [measure(r, second) for r in group]
        by_arm[arm] = obs
        summary[arm] = {key: round(fmean(o[key] for o in obs), 5) for key in obs[0]}
        summary[arm].update(partial=sum(r['status'] == errno.EAGAIN for r in group),
                            late_pre=sum(r['pre_at'] >= WAIT for r in group),
                            max_late_ms=max(o['late_ms'] for o in obs))
        if second:
            summary[arm].update(median_hot=median(o['hot_ms'] for o in obs),
                                median_full=median(o['full_ms'] for o in obs))
    rng = random.Random(1011 if second else SEED)
    draws = [rng.choices(range(BLOCKS), k=BLOCKS) for _ in range(10000)]
    contrasts = {}
    pairs = [('early_hot', 'demand'), ('early_full', 'demand'),
             ('at_return', 'demand'), ('early_hot', 'early_full')]
    if second:
        pairs = [('stage_hot', 'early_hot'), ('stage_hot', 'early_full'),
                 ('stage_wrong', 'demand'), ('stage_wrong', 'stage_hot'),
                 ('early_wrong', 'early_hot'), ('early_hot', 'demand')]
    for left, right in pairs:
        differences = {}
        for metric in ('hot_ms', 'full_ms', 'regrowth'):
            delta = [a[metric] - b[metric] for a, b in zip(by_arm[left], by_arm[right])]
            samples = sorted(sum(delta[i] for i in draw)/BLOCKS for draw in draws)
            differences[metric] = [round(x, 5) for x in (fmean(delta), samples[249], samples[9749])]
        contrasts[left + '-' + right] = differences
    hot = summary['early_hot']
    compare = contrasts['early_hot-demand']
    passes = (hot['freed'] >= 24 and hot['regrowth'] <= 12 and
              compare['hot_ms'][2] < 0 and compare['full_ms'][2] <= 2)
    if second:
        only = contrasts['stage_hot-early_hot']
        all_pages = contrasts['stage_hot-early_full']
        passes = (only['full_ms'][2] < 0 and only['hot_ms'][2] <= 2 and
                  all_pages['regrowth'][0] < 0 and all_pages['full_ms'][2] <= 5 and
                  contrasts['stage_wrong-demand']['hot_ms'][2] <= 2)
    return dict(means=summary, contrasts=contrasts, passes=passes)


if __name__ == '__main__':
    for architecture in ('x86_64', 'aarch64'):
        print(architecture, json.dumps(evaluate(load(architecture)), indent=2))
        print(architecture, json.dumps(evaluate(load(architecture, True), True), indent=2))
