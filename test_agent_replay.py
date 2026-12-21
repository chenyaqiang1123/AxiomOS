import json
import unittest
from unittest.mock import Mock

from benchmark.agent_repeat import ROOT, reduce_ids, visible
from benchmark.agent_replay import Engine, measure, api_schedule, API_ARMS
from benchmark.native_pairs import MODELS, describe, versions
from benchmark.tool_results import load_run, report, validate


def action(*commands):
    return dict(role='assistant', extra={'actions': [dict(command=x) for x in commands]})


class NativeRecurrence(unittest.TestCase):
    def test_historical_heredoc_labels_stay_separate(self):
        from benchmark import agent_trace
        data = dict(messages=[action("cat <<'END'\ntext\nEND\nmake all")])
        self.assertEqual(agent_trace.reduce_trace(data), 'C')
        self.assertEqual(reduce_ids(data, 'I'), [])
        with self.assertRaisesRegex(ValueError, 'label drift'):
            reduce_ids(data, 'C')

    def test_equality_and_edits(self):
        data = dict(messages=[
            action('make all'), dict(role='tool', content='result'),
            action('cat > a.c'), action('make all'),
            dict(type='function_call_output', output='result\n'),
            action('make all'), dict(role='user', content=[{'text': 'result'}]),
            action('make all', 'make all'), dict(role='tool', content='result')])
        rows = reduce_ids(data, 'CECCC')
        self.assertEqual(rows, [[0, 0, 0, 1], [2, 0, 1, 1], [3, 0, 0, 1], [4, 1, -1, 2]])
        self.assertEqual(versions('CECCC', rows, 'edited'), [(0, 0), (0, 1), (0, 1), (1, 1)])
        self.assertEqual(versions('CECCC', rows, 'stable'), [(0, 0)]*3 + [(1, 0)])
        with self.assertRaisesRegex(ValueError, 'label drift'):
            reduce_ids(data, 'CCCCC')
        self.assertIsNone(visible(dict(role='user', content=[{'text': 'a'}, {'text': 'b'}])))
        self.assertIsNone(visible(dict(role='assistant', content='result')))

    def test_scope(self):
        values = {m: describe(m) for m in MODELS}
        self.assertEqual(values, json.loads((ROOT/'native-summary.json').read_text()))
        fields = ('sessions', 'turns', 'returns', 'previous', 'comparable', 'equal_reply')
        self.assertEqual([sum(v[k] for v in values.values()) for k in fields],
                         [88, 283, 195, 47, 47, 9])

    def test_crossover(self):
        plan = list(api_schedule())
        for i in range(0, len(plan), 36):
            block = plan[i:i+36]
            for j in range(6):
                arms = [row[3] for row in block[j::6]]
                self.assertEqual(len(arms), len(set(arms)))
            for j in range(0, len(block), 6):
                trial = block[j:j+6]
                self.assertEqual({r[3] for r in trial}, set(API_ARMS))
                self.assertTrue(all(r[:3] == trial[0][:3] and r[4] == trial[0][4]
                                    for r in trial))


class ReplayChecks(unittest.TestCase):
    def test_archives(self):
        for arch in ('x86_64', 'aarch64'):
            for api in (False, True):
                with self.subTest(arch=arch, api=api):
                    methods = 'api' if api else 'cli'
                    meta, rows = load_run(arch, api)
                    self.assertEqual(meta['run'], '50707788324' if api else '50707492209')
                    result = report(meta, rows, api)
                    path = ROOT/f'tool-{methods}-results-{arch}.json'
                    self.assertEqual(result, json.loads(path.read_text()))
                    self.assertEqual(result['passes'], api)
                    if api:
                        self.assertFalse(result['offsets'])

    def test_reject_incomplete_and_inconsistent_results(self):
        meta, rows = load_run('aarch64', True)
        with self.assertRaisesRegex(ValueError, 'missing trials'):
            validate(meta, rows[:-1], True)
        rows[0][1][0][3] = 1
        with self.assertRaisesRegex(ValueError, 'invalid hit'):
            validate(meta, rows, True)
        rows[0][1][0][3] = 0
        next(v for _, values in rows for v in values if v[1])[1] = 0
        with self.assertRaisesRegex(ValueError, 'missing cost'):
            validate(meta, rows, True)

    def test_worker_digest_mismatch(self):
        from unittest.mock import patch
        with patch('benchmark.agent_replay.receive', side_effect=['reset', '0 stale']):
            with self.assertRaisesRegex(ValueError, 'unexpected artifact'):
                measure('unused', Mock(), 'ready_build', [(0, 0)], {(0, 0): 'expected'})

    def test_channel(self):
        with self.assertRaises(ValueError):
            Engine('invalid')
        engine = Engine('a'*64)
        engine.request = Mock()
        engine.getresponse = Mock()
        response = engine.getresponse.return_value
        response.read.return_value = b''
        with self.assertRaisesRegex(ValueError, 'bad transition'):
            engine.change('stop')
        engine.request.assert_not_called()
        response.status = 500
        with self.assertRaisesRegex(ValueError, 'engine transition'):
            engine.change('pause')
        response.status = 204
        engine.connections = 2
        with self.assertRaisesRegex(ValueError, 'lost persistent channel'):
            engine.change('unpause')
