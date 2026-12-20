"""Safety, admission, archive integrity and a small native round trip."""
import json
from pathlib import Path
import tempfile
import unittest

from benchmark.build_state import (Store, compile_one, digest, key, prepare, select_header,
                                   variant, verify, command)
from benchmark.build_results import summarize, hold_results, validate


def archive(stage, arch):
    path = Path(__file__).parent / 'benchmark' / f'build-{stage}-1-{arch}.json'
    return json.loads(path.read_text())


class BuildTests(unittest.TestCase):
    def test_scope_toolchain_flags_and_contents_participate(self):
        original = key('a', 'gcc', ['-O0'], b'x')
        for other in [('b', 'gcc', ['-O0'], b'x'), ('a', 'cc', ['-O0'], b'x'),
                      ('a', 'gcc', ['-O2'], b'x'), ('a', 'gcc', ['-O0'], b'y')]:
            self.assertNotEqual(original, key(*other))

    def test_damaged_object_fails_closed(self):
        c = Store('lru', 2)
        self.assertIsNone(c.lookup('a', 1))
        self.assertTrue(c.offer('a', b'ab'))
        c.objects['a'] = (b'zz', digest(b'ab'))
        with self.assertRaisesRegex(RuntimeError, 'damaged'):
            c.lookup('a', 1)

    def test_admission_checks_whole_victim_set_before_mutating(self):
        for arm in ('value', 'gated'):
            c = Store(arm, 2)
            for k in 'ab':
                c.lookup(k, 10)
                c.offer(k, b'x')
            c.lookup('c', 11)
            self.assertFalse(c.offer('c', b'xx'))
            self.assertEqual((set(c.objects), c.used), ({'a', 'b'}, 2))
            c.lookup('huge', 100)
            self.assertFalse(c.offer('huge', b'xxx'))
            self.assertEqual(c.lookup('a', 10), b'x')
            c.lookup('d', 100)
            self.assertTrue(c.offer('d', b'xx'))
            self.assertEqual((set(c.objects), c.peak), ({'d'}, 2))

    def test_native_header_switch_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            policy = prepare(path)
            cache = Store('lru', 1024*1024)
            for letter, hit in [('A', False), ('C', False), ('A', True)]:
                wait, flags = variant(letter)
                select_header(path, policy, wait)
                fresh = compile_one(path, flags, 'test.c')
                command(path, 'cc', *flags, '-E', 'test.c', '-o', 'test.i')
                k = key('demo', 'cc', flags, (path/'test.i').read_bytes())
                obj = cache.lookup(k, 10)
                self.assertEqual(obj is not None, hit)
                if not hit:
                    obj = compile_one(path, flags, 'test.i')
                    cache.offer(k, obj)
                self.assertEqual(obj, fresh)
                (path/'test.o').write_bytes(obj)
                verify(path, wait)

    def test_recompute_all_summaries(self):
        for arch in ('x86_64', 'aarch64'):
            for stage, analyze in [('state', summarize), ('hold', hold_results)]:
                data = archive(stage, arch)
                self.assertEqual(data['meta']['arch'], arch)
                self.assertEqual(analyze(data), data['summary'])

    def test_corrupt_archive(self):
        for stage in ('state', 'hold'):
            data = archive(stage, 'x86_64')
            for i, bad in enumerate(('?', 0, -1, -1)):
                step = data['rows'][0]['steps'][0]
                saved, step[i] = step[i], bad
                with self.assertRaises(RuntimeError):
                    validate(data, stage == 'hold')
                step[i] = saved
            data['rows'].pop()
            with self.assertRaisesRegex(RuntimeError, 'incomplete'):
                validate(data, stage == 'hold')
