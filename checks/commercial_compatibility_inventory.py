"""Read-only Git compatibility inventory; never merges, refreshes indexes or starts services."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess


def inventory(repo, target):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS='0')
    def git(path, *args, codes=(0,)):
        run = subprocess.run(['git', '-C', str(path), *args], env=env,
                             capture_output=True, text=True, timeout=30)
        if run.returncode not in codes:
            raise RuntimeError(f'git {args}: {run.returncode}: {run.stderr[:300]}')
        return run
    target_sha = git(repo, 'rev-parse', target+'^{commit}').stdout.strip()
    def tree(rev):
        result = {}
        for line in git(repo, 'ls-tree', '-r', rev).stdout.splitlines():
            meta, name = line.split('\t', 1)
            result[name] = meta.split()[2]
        return result
    target_tree = tree(target_sha)
    rows = []
    for block in git(repo, 'worktree', 'list', '--porcelain').stdout.strip().split('\n\n'):
        values = dict(line.split(' ', 1) if ' ' in line else (line, True)
                      for line in block.splitlines())
        path, head = Path(values['worktree']), values.get('HEAD')
        if not path.is_dir() or not head:
            rows.append(dict(path=str(path), unavailable=True)); continue
        status = git(path, 'status', '--porcelain=v1', '--untracked-files=normal').stdout.splitlines()
        conflicts = git(path, 'ls-files', '-u').stdout.splitlines()
        gd = Path(git(path, 'rev-parse', '--absolute-git-dir').stdout.strip())
        operations = [name for name in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD',
                                         'rebase-merge', 'rebase-apply', 'index.lock') if (gd/name).exists()]
        rows.append(dict(path=str(path), head=head, branch=values.get('branch', 'detached'),
                         status=status, unmerged_index=conflicts, operations=operations))
    branches = []
    raw = git(repo, 'for-each-ref', '--format=%(refname:short)\t%(objectname)\t%(subject)', 'refs/heads').stdout
    for line in raw.splitlines():
        name, head, subject = line.split('\t', 2)
        base = git(repo, 'merge-base', target_sha, head).stdout.strip()
        ancestor = git(repo, 'merge-base', '--is-ancestor', head, target_sha, codes=(0, 1)).returncode == 0
        paths = git(repo, 'diff', '--name-only', base, head).stdout.splitlines()
        target_paths = set(git(repo, 'diff', '--name-only', base, target_sha).stdout.splitlines())
        source_tree = tree(head)
        equal = [p for p in paths if source_tree.get(p) == target_tree.get(p)]
        different = [p for p in paths if source_tree.get(p) != target_tree.get(p)]
        cherry = [] if ancestor else git(repo, 'cherry', target_sha, head).stdout.splitlines()
        branches.append(dict(branch=name, head=head, subject=subject, common_base=base,
                             ancestor_of_target=ancestor, changed_paths=len(paths),
                             exact_tree_paths=equal, different_tree_paths=different,
                             overlapping_changed_paths=sorted(set(paths)&target_paths),
                             patch_equivalent_commits=sum(r.startswith('-') for r in cherry),
                             non_equivalent_commits=sum(r.startswith('+') for r in cherry),
                             interpretation='Differences and non-ancestry are inventory, not proof of a defect or permission to merge.'))
    markers = {}
    for rev in dict.fromkeys([target_sha, git(repo, 'rev-parse', 'main').stdout.strip()]):
        scan = git(repo, 'grep', '-n', '-E', '^(<<<<<<< |>>>>>>> )', rev, '--',
                   '*.py', '*.js', '*.ts', '*.html', '*.md', codes=(0, 1))
        markers[rev] = scan.stdout.splitlines()
    result = dict(schema='commercial-compatibility-inventory/1',
                  observed_at=datetime.now(timezone.utc).isoformat(), target_ref=target,
                  target_sha=target_sha, target_ref_after=git(repo, 'rev-parse', target).stdout.strip(),
                  worktrees=rows, branches=branches, conflict_marker_matches=markers,
                  read_only=True, optional_git_locks=False, network_calls=0,
                  limitations=['Snapshot of concurrent work; refs can move after observation.',
                               'Does not scan databases, credentials, datasets or foreign runtime outputs.',
                               'Tree equality is stronger than ancestry for a specific file, but does not prove runtime compatibility.',
                               'Uncommitted files are inventoried only; no foreign changes are executed or copied.'])
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo', required=True)
    p.add_argument('--target', required=True)
    p.add_argument('--output', required=True)
    args = p.parse_args()
    output = Path(args.output)
    if output.exists():
        p.error('Choose a new owned output file; previous observations are immutable')
    result = inventory(Path(args.repo), args.target)
    output.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(result, ensure_ascii=False, indent=2)+'\n'
    output.write_text(raw, encoding='utf-8')
    print(json.dumps(dict(path=str(output), sha256=hashlib.sha256(raw.encode()).hexdigest(),
                          worktrees=len(result['worktrees']), branches=len(result['branches']),
                          unmerged=sum(bool(r.get('unmerged_index')) for r in result['worktrees']),
                          operations=sum(bool(r.get('operations')) for r in result['worktrees']),
                          dirty=[dict(path=r['path'], status=r['status']) for r in result['worktrees'] if r.get('status')],
                          conflict_markers=sum(map(len, result['conflict_marker_matches'].values()))), ensure_ascii=False))
