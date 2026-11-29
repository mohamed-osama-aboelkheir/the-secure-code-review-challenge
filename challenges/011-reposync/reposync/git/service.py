import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone

from .diff import parse_diff
from .refs import is_sha, is_valid_ref

FIELD = '\x1f'
RECORD = '\x1e'
LOG_FORMAT = FIELD.join(['%H', '%h', '%an', '%ae', '%at', '%s', '%P']) + RECORD

BOT_IDENTITY = ('RepoSync', 'bot@reposync.local')


def _commit_from_fields(fields):
    sha, short, name, email, ts, subject, parents = fields
    return {
        'sha': sha,
        'short': short,
        'author_name': name,
        'author_email': email,
        'date': datetime.fromtimestamp(int(ts), tz=timezone.utc),
        'subject': subject,
        'parents': parents.split(),
    }


def _identity_env(name, email):
    env = dict(os.environ)
    env.update({
        'GIT_AUTHOR_NAME': name, 'GIT_AUTHOR_EMAIL': email,
        'GIT_COMMITTER_NAME': name, 'GIT_COMMITTER_EMAIL': email,
    })
    return env


class GitService:
    """Every repository is a bare `upstream.git` (the source of truth that the web UI reads and
    writes) plus a `work` clone that the server uses for operations that need a work tree."""

    def __init__(self, base_dir):
        self.base_dir = base_dir
        os.makedirs(self.base_dir, exist_ok=True)

    # ── paths and process helpers ───────────────────────────────────────────

    def _repo_root(self, repo_id):
        return os.path.join(self.base_dir, repo_id)

    def _upstream(self, repo_id):
        return os.path.join(self._repo_root(repo_id), 'upstream.git')

    def _work_dir(self, repo_id):
        return os.path.join(self._repo_root(repo_id), 'work')

    def _run(self, args, env=None, input=None, text=True):
        return subprocess.run(args, capture_output=True, text=text, input=input, env=env, timeout=60)

    def _git(self, repo_id, *args, **kwargs):
        return self._run(['git', '-C', self._upstream(repo_id), *args], **kwargs)

    # ── lifecycle ───────────────────────────────────────────────────────────

    def init_repo(self, repo_id, name, description=''):
        upstream = self._upstream(repo_id)
        work = self._work_dir(repo_id)
        os.makedirs(upstream, exist_ok=True)
        self._run(['git', 'init', '--bare', '-b', 'main', upstream])
        self._run(['git', '-c', 'init.defaultBranch=main', 'clone', upstream, work])

        readme = f'# {name}\n'
        if description:
            readme += f'\n{description}\n'
        with open(os.path.join(work, 'README.md'), 'w') as f:
            f.write(readme)
        env = _identity_env(*BOT_IDENTITY)
        self._run(['git', '-C', work, 'add', 'README.md'])
        self._run(['git', '-C', work, 'commit', '-m', 'Initial commit'], env=env)
        self._run(['git', '-C', work, 'push', 'origin', 'HEAD:main'])
        self._run(['git', '-C', work, 'remote', 'set-url', 'origin',
                   'file://' + os.path.abspath(upstream)])

    def delete_repo(self, repo_id):
        shutil.rmtree(self._repo_root(repo_id), ignore_errors=True)

    # ── refs ────────────────────────────────────────────────────────────────

    def list_branches(self, repo_id):
        result = self._git(repo_id, 'for-each-ref', '--sort=-committerdate',
                           '--format=%(refname:short)%1f%(objectname)%1f%(committerdate:unix)%1f%(subject)',
                           'refs/heads/')
        branches = []
        for line in result.stdout.splitlines():
            name, sha, ts, subject = line.split(FIELD, 3)
            branches.append({
                'name': name,
                'sha': sha,
                'date': datetime.fromtimestamp(int(ts), tz=timezone.utc),
                'subject': subject,
            })
        return branches

    def branch_names(self, repo_id):
        return [b['name'] for b in self.list_branches(repo_id)]

    def branch_sha(self, repo_id, name):
        if not is_valid_ref(name):
            return None
        result = self._git(repo_id, 'rev-parse', '--verify', '--quiet', f'refs/heads/{name}')
        return result.stdout.strip() if result.returncode == 0 else None

    def resolve(self, repo_id, ref):
        """Resolve a branch name or commit SHA to a full commit SHA."""
        sha = self.branch_sha(repo_id, ref)
        if sha:
            return sha
        if is_sha(ref):
            result = self._git(repo_id, 'rev-parse', '--verify', '--quiet', f'{ref}^{{commit}}')
            if result.returncode == 0:
                return result.stdout.strip()
        return None

    def split_ref_path(self, repo_id, rest):
        """Split `<ref>/<path>` from a URL. Branch names may contain slashes, so prefer the
        longest known branch name; otherwise treat the first segment as a commit SHA."""
        rest = (rest or '').strip('/')
        for name in sorted(self.branch_names(repo_id), key=len, reverse=True):
            if rest == name or rest.startswith(name + '/'):
                return name, rest[len(name):].strip('/')
        ref, _, path = rest.partition('/')
        return ref, path

    def create_branch(self, repo_id, name, base):
        return self._git(repo_id, 'branch', '--', name, base)

    def delete_branch(self, repo_id, name):
        return self._git(repo_id, 'branch', '-D', '--', name)

    # ── trees, blobs and history ────────────────────────────────────────────

    def object_type(self, repo_id, sha, path):
        result = self._git(repo_id, 'cat-file', '-t', f'{sha}:{path}')
        return result.stdout.strip() if result.returncode == 0 else None

    def ls_tree(self, repo_id, sha, path=''):
        result = self._git(repo_id, 'ls-tree', '-z', '-l', f'{sha}:{path}')
        if result.returncode != 0:
            return None
        entries = []
        for item in result.stdout.split('\0'):
            if not item:
                continue
            meta, name = item.split('\t', 1)
            mode, kind, obj, size = meta.split()
            entries.append({
                'name': name,
                'path': f'{path}/{name}' if path else name,
                'type': kind,
                'sha': obj,
                'size': None if size == '-' else int(size),
            })
        entries.sort(key=lambda e: (e['type'] != 'tree', e['name'].lower()))
        return entries

    def read_blob(self, repo_id, sha, path):
        result = self._git(repo_id, 'cat-file', 'blob', f'{sha}:{path}', text=False)
        return result.stdout if result.returncode == 0 else None

    def log(self, repo_id, sha, path=None, limit=30, skip=0):
        args = ['log', f'--format={LOG_FORMAT}', f'--max-count={int(limit)}', f'--skip={int(skip)}', sha]
        if path:
            args += ['--', path]
        result = self._git(repo_id, *args)
        commits = []
        for record in result.stdout.split(RECORD):
            record = record.strip('\n')
            if record:
                commits.append(_commit_from_fields(record.split(FIELD)))
        return commits

    def last_commit(self, repo_id, sha, path=None):
        commits = self.log(repo_id, sha, path=path, limit=1)
        return commits[0] if commits else None

    def commit_count(self, repo_id, sha):
        result = self._git(repo_id, 'rev-list', '--count', sha)
        return int(result.stdout.strip() or 0)

    def show_commit(self, repo_id, sha):
        meta = self._git(repo_id, 'log', '-1', f'--format={LOG_FORMAT}%B', sha)
        if meta.returncode != 0:
            return None
        head, _, body = meta.stdout.partition(RECORD)
        commit = _commit_from_fields(head.split(FIELD))
        commit['body'] = body.strip().partition('\n')[2].strip()
        patch = self._git(repo_id, 'diff-tree', '-p', '-M', '--no-color', '--root',
                          '--no-commit-id', sha)
        commit['files'] = parse_diff(patch.stdout)
        return commit

    # ── comparisons ─────────────────────────────────────────────────────────

    def compare(self, repo_id, base_sha, head_sha):
        """Commits and diff of head relative to its merge base with base (base...head)."""
        commits = []
        result = self._git(repo_id, 'log', f'--format={LOG_FORMAT}', '--reverse',
                           f'{base_sha}..{head_sha}')
        for record in result.stdout.split(RECORD):
            record = record.strip('\n')
            if record:
                commits.append(_commit_from_fields(record.split(FIELD)))
        patch = self._git(repo_id, 'diff', '-M', '--no-color', f'{base_sha}...{head_sha}')
        return {'commits': commits, 'files': parse_diff(patch.stdout)}

    def ahead_behind(self, repo_id, base_sha, head_sha):
        result = self._git(repo_id, 'rev-list', '--left-right', '--count', f'{base_sha}...{head_sha}')
        if result.returncode != 0:
            return 0, 0
        behind, ahead = result.stdout.split()
        return int(ahead), int(behind)

    def can_merge_cleanly(self, repo_id, base_sha, head_sha):
        result = self._git(repo_id, 'merge-tree', '--write-tree', '--name-only', base_sha, head_sha)
        return result.returncode == 0

    # ── writes ──────────────────────────────────────────────────────────────

    def commit_file(self, repo_id, branch, parent_sha, path, content, message, author,
                    delete=False, old_path=None):
        """Commit a single-file change straight into the bare repository, without a work tree.
        Returns the new commit SHA, or None if the branch moved underneath us."""
        env = _identity_env(*author)
        with tempfile.TemporaryDirectory() as tmp:
            env['GIT_INDEX_FILE'] = os.path.join(tmp, 'index')
            self._git(repo_id, 'read-tree', parent_sha, env=env)
            if old_path and old_path != path:
                self._git(repo_id, 'update-index', '--force-remove', '--', old_path, env=env)
            if delete:
                self._git(repo_id, 'update-index', '--force-remove', '--', path, env=env)
            else:
                blob = self._git(repo_id, 'hash-object', '-w', '--stdin', input=content, text=False, env=env)
                blob_sha = blob.stdout.decode().strip()
                added = self._git(repo_id, 'update-index', '--add', '--cacheinfo',
                                  f'100644,{blob_sha},{path}', env=env)
                if added.returncode != 0:
                    return None
            tree = self._git(repo_id, 'write-tree', env=env).stdout.strip()
            commit = self._git(repo_id, 'commit-tree', tree, '-p', parent_sha, '-m', message, env=env)
            new_sha = commit.stdout.strip()
            if commit.returncode != 0 or not new_sha:
                return None
            moved = self._git(repo_id, 'update-ref', f'refs/heads/{branch}', new_sha, parent_sha)
            return new_sha if moved.returncode == 0 else None

    def merge(self, repo_id, head, base, message, author):
        work = self._work_dir(repo_id)
        env = _identity_env(*author)

        synced = self._run(['git', '-C', work, 'fetch', '--prune', 'origin'])
        if synced.returncode != 0:
            return synced
        self._run(['git', '-C', work, 'checkout', '-B', base, f'origin/{base}'])

        fetched = self._run(['git', '-C', work, 'fetch', 'origin', head])
        if fetched.returncode != 0:
            return fetched

        merged = self._run(['git', '-C', work, 'merge', '--no-ff', '-m', message, 'FETCH_HEAD'], env=env)
        if merged.returncode != 0:
            self._run(['git', '-C', work, 'merge', '--abort'])
            return merged
        return self._run(['git', '-C', work, 'push', 'origin', f'HEAD:refs/heads/{base}'])

    def head_of_work(self, repo_id):
        result = self._run(['git', '-C', self._work_dir(repo_id), 'rev-parse', 'HEAD'])
        return result.stdout.strip()
