"""Test the manifest publisher with a disposable local Git remote."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('release', Path(__file__).parent / '.github/release.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(d.name)
        g = release.git
        g('init', '-q', '-b', 'main')
        g('init', '-q', '--bare', 'remote.git')
        g('remote', 'add', 'origin', 'remote.git')
        g('config', 'user.name', 'local')
        g('config', 'user.email', 'local@localhost')
        Path('paper.md').write_text('paper')
        g('add', 'paper.md')
        g('commit', '-qm', 'study')
        self.sha = g('rev-parse', 'HEAD')
        self.paper = dict(tag='research/wp01-v1.0', commit=self.sha, files=['paper.md'])

    def test_atomic_tags_and_repeat(self):
        rows = release.validate([], [self.paper], self.sha)
        release.publish(rows)
        before = release.git('ls-remote', 'origin')
        self.assertIn(self.sha, before)
        release.publish(rows)
        self.assertEqual(release.git('ls-remote', 'origin'), before)
        self.assertEqual(release.validate(rows, rows, self.sha), [])

    def test_conflict(self):
        release.git('commit', '--allow-empty', '-qm', 'other')
        release.git('tag', self.paper['tag'])
        with self.assertRaisesRegex(ValueError, 'conflict'):
            release.validate([], [self.paper], self.sha)

    def test_reject_rewrite_duplicate_invalid_or_unmerged(self):
        release.git('commit', '--allow-empty', '-qm', 'other')
        with self.assertRaises(ValueError):
            release.validate([self.paper], [], self.sha)
        for changes in [dict(tag='v1'), dict(tag='--help'), dict(commit=self.sha[:7]),
                        dict(commit=release.git('rev-parse', 'HEAD')), dict(files=[]),
                        dict(files=['../foo']), dict(tag='v0.3.1', notes='wrong'), {}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                release.validate([self.paper], [self.paper, dict(self.paper, **changes)], self.sha)
        for changes in [dict(files=[]), dict(commit=self.sha[:7]), dict(files=['../foo']),
                        dict(commit=release.git('rev-parse', 'HEAD'))]:
            with self.assertRaises(ValueError):
                release.validate([], [dict(self.paper, **changes)], self.sha)

    def test_release_files(self):
        import hashlib
        import tarfile
        Path('releases').mkdir()
        Path('releases/v0.3.1.md').write_text('test release')
        row = dict(self.paper, tag='v0.3.1', notes='releases/v0.3.1.md')
        rows = release.validate([], [row], self.sha)
        def inspect_command(args, **kwargs):
            self.assertIn('--verify-tag', args)
            archive, sums = args[-2:]
            self.assertEqual(sums.read_text().split()[0], hashlib.sha256(archive.read_bytes()).hexdigest())
            with tarfile.open(archive) as src:
                self.assertEqual(src.extractfile('AxiomOS-v0.3.1/paper.md').read(), b'paper')
        real_run = subprocess.run
        calls = []
        def dispatch(args, **kwargs):
            if args[0] == 'gh':
                calls.append(args[1:3])
                return inspect_command(args, **kwargs)
            return real_run(args, **kwargs)
        with patch('subprocess.run', side_effect=dispatch):
            release.publish(rows)
        self.assertEqual(calls, [['release', 'create']])
