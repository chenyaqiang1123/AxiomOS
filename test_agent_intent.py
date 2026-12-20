"""Offline checks for public action reduction and cross-project forecasting."""
from hashlib import sha256
import json
from unittest import TestCase, mock

from benchmark import agent_intent as stats
from benchmark import agent_trace as collect


class ActionTests(TestCase):
    def test_chat_and_responses_exclude_observations(self):
        actions = {'actions': [{'command': 'cd src && make all'}]}
        conversation = {'messages': [
            {'role': 'assistant', 'extra': actions},
            {'role': 'tool', 'extra': actions},
            {'role': 'user', 'extra': actions},
            {'output': [], 'extra': actions},
            {'role': 'assistant', 'content': 'make all'}]}
        self.assertEqual(collect.reduce_trace(conversation), 'CC')
        self.assertEqual(collect.audit(conversation), [0, 2, 0, 0])
        with self.assertRaises(ValueError):
            collect.reduce_trace({'messages': []})

    def test_compound_turns_and_edit_priority(self):
        for commands, code in [
                (['go test ./...', 'cargo check'], 'X'),
                (['make test', 'make all'], 'C'),
                (['rg abc', 'sed -i s/abc/def/ src.c'], 'E'),
                (['cat <<EOF\nmake test\nEOF'], 'I'),
                (['cargo test', 'echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT'], 'S'),
                (['echo make test'], 'O'), (['./gradlew check'], 'J')]:
            self.assertEqual(collect.classify(commands), code)

    @mock.patch.object(collect, 'read')
    def test_no_command_or_output_in_record(self, read):
        data = {'messages': [{'role': 'assistant', 'extra': {
            'actions': [{'command': 'echo private-text'}]}}]}
        read.return_value = json.dumps(data).encode()
        row = collect.collect(('p__r-1', 'fixture'))
        self.assertEqual(row, ['p__r-1', sha256(read.return_value).hexdigest(),
                               'O', [0, 0, 0, 0]])
        data['instance_id'] = 'p__r-2'
        read.return_value = json.dumps(data).encode()
        self.assertEqual(collect.collect(('p__r-1', 'fixture'))[2], '')


class ForecastTests(TestCase):
    def test_future_changes_labels_only(self):
        a = list(stats.events('ICEIIC'))[0]
        b = list(stats.events('ICEIIIC'))[0]
        self.assertEqual(a[:3], b[:3])
        self.assertEqual((a[3], b[3]), (1, 0))
        self.assertEqual(a[:3], (('C', 1, 1, '-'), 'E', '?'))
        self.assertEqual(list(stats.events('IEXS')), [])
        self.assertEqual(list(stats.events('CCEGI'))[-1],
                         (('G', 1, 1, '-'), 'I', 'E', 0, 0))

    def test_smoothing_and_unseen_key(self):
        f = stats.fit([list(stats.events('CECI'))])
        pred = stats.predict(f, ('G', 1, 1, '-'), 'O', '?')
        self.assertEqual(pred, (.5, .5, .5, .5))

    def test_project_holdout_includes_all_issues_of_project(self):
        rows = [['a__b-1', '', 'CECS', None], ['a__b-2', '', 'CECS', None],
                ['c__d-1', '', 'CES', None]]
        result = stats.evaluate(rows)
        self.assertEqual(result['projects'], 2)
        self.assertEqual(result['brier']['history'], 1.)
        self.assertEqual(result['error']['joint'], 1.)
        with self.assertRaises(ValueError):
            stats.evaluate(rows[:2])

    def test_archive_rejection(self):
        rows = stats.load_rows('opus')
        for col, bad in enumerate([rows[1][0], 'x', 'IE!', [9999, 0, 0, 0]]):
            saved, rows[0][col] = rows[0][col], bad
            with self.assertRaises(ValueError):
                stats.validate(rows)
            rows[0][col] = saved

    def test_report_reproduction(self):
        for fn, key in [(stats.study, 'results'), (stats.extension, 'extension')]:
            report = stats.ROOT / f'agent-intent-{key}.json'
            self.assertEqual(fn(), json.loads(report.read_text()))
