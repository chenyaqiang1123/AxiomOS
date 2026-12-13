"""Validate an append-only manifest. Publish only from the trusted main workflow."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

MANIFEST = 'releases/baselines.json'
ENGINEERING = re.compile(r'v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(alpha|beta|rc)\.[1-9]\d*)?')
RESEARCH = re.compile(r'research/wp[0-9]{2,}-v[0-9]+\.[0-9]+')


def git(*args):
    return subprocess.check_output(['git', *args], text=True).strip()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(old, records, base):
    require(isinstance(records, list) and records[:len(old)] == old, 'history changed')
    known = set()
    for row in records:
        tag, sha = row['tag'], row['commit']
        software = ENGINEERING.fullmatch(tag)
        require(software or RESEARCH.fullmatch(tag), 'invalid version')
        require(tag not in known, 'duplicate tag')
        known.add(tag)
        require(re.fullmatch('[0-9a-f]{40}', sha), 'full commit required')
        require(git('cat-file', '-t', sha) == 'commit', 'target must be a commit')
        if row not in old:
            allowed = [base]
            if software:
                major, minor = software.groups()[:2]
                stable = f'refs/remotes/origin/release/{major}.{minor}'
                if git('for-each-ref', '--format=%(refname)', stable) == stable:
                    allowed.append(stable)
            require(any(subprocess.run(['git', 'merge-base', '--is-ancestor', sha, ref])
                        .returncode == 0 for ref in allowed), 'unmerged target')
        keys = {'tag', 'commit', 'files'}
        if software:
            keys.add('notes')
            require(row['notes'] == f'releases/{tag}.md', 'unexpected notes path')
            notes = Path(row['notes'])
            require(not notes.is_symlink() and notes.read_text().strip(), 'missing release notes')
        require(set(row) == keys and isinstance(row['files'], list) and row['files'],
                'unexpected manifest fields or missing evidence')
        for path in row['files']:
            require(re.fullmatch(r'[a-zA-Z0-9._/-]+', path) and not path.startswith('/')
                    and '..' not in Path(path).parts, 'invalid evidence path')
            require(git('cat-file', '-t', f'{sha}:{path}') == 'blob', 'evidence is not a file')
        ref = 'refs/tags/' + tag
        if git('tag', '--list', tag):
            require(git('rev-parse', ref + '^{commit}') == sha, 'tag target conflict')
    return records[len(old):]


def publish(rows):
    new_refs = []
    for row in rows:
        tag = row['tag']
        if not git('tag', '--list', tag):
            git('-c', 'user.name=github-actions[bot]', '-c',
                'user.email=41898282+github-actions[bot]@users.noreply.github.com',
                'tag', '-a', tag, row['commit'], '-m', f'AxiomOS {tag} at {row["commit"]}')
            new_refs.append('refs/tags/' + tag)
    if new_refs:
        git('push', '--atomic', 'origin', *new_refs)
    for row in rows:
        tag, sha = row['tag'], row['commit']
        ref = 'refs/tags/' + tag
        remote = git('ls-remote', 'origin', ref, ref + '^{}').splitlines()
        targets = dict(line.split()[::-1] for line in remote)
        require(targets.get(ref + '^{}', targets.get(ref)) == sha, 'remote tag mismatch')
        if 'notes' not in row:
            continue
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / f'AxiomOS-{tag}.tar.gz'
            tar = subprocess.check_output(['git', 'archive', '--format=tar',
                                           f'--prefix=AxiomOS-{tag}/', sha])
            archive.write_bytes(gzip.compress(tar, mtime=0))
            sums = archive.with_name('SHA256SUMS')
            sums.write_text(hashlib.sha256(archive.read_bytes()).hexdigest() +
                            '  ' + archive.name + '\n')
            flags = ['--prerelease'] if '-' in tag else []
            subprocess.run(['gh', 'release', 'create', tag, '--verify-tag', '--latest=false',
                            '--title', f'AxiomOS {tag}', '--notes-file', row['notes'],
                            *flags, archive, sums], check=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('base')
    p.add_argument('--publish', action='store_true')
    args = p.parse_args()
    require(re.fullmatch('[0-9a-f]{40}', args.base), 'invalid base')
    git('merge-base', '--is-ancestor', args.base, 'HEAD')
    old = json.loads(git('show', f'{args.base}:{MANIFEST}')) if git(
        'ls-tree', '--name-only', args.base, MANIFEST) else []
    rows = validate(old, json.loads(Path(MANIFEST).read_text()), args.base)
    for row in rows:
        print(row['tag'], row['commit'], flush=True)
    if args.publish:
        require(os.environ.get('GITHUB_EVENT_NAME') == 'push' and
                os.environ.get('GITHUB_REF') == 'refs/heads/main' and
                os.environ.get('GITHUB_REPOSITORY') == 'chenyaqiang1123/AxiomOS' and
                os.environ.get('GITHUB_SHA') == git('rev-parse', 'HEAD'), 'not a main push')
        publish(rows)


if __name__ == '__main__':
    main()
