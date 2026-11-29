from ..extensions import git, pulls, repos
from ..git.refs import is_valid_ref
from ..stores import now

MAX_TITLE = 200
MAX_BODY = 20000


def author_identity(user):
    return user['full_name'] or user['username'], f"{user['username']}@users.reposync.local"


def open_pull_request(repo, author, title, body, head, base):
    """Shared by the web compare view and the JSON API. Returns (number, error)."""
    if not title or not isinstance(title, str) or not title.strip():
        return None, 'Title is required'
    if body is not None and not isinstance(body, str):
        return None, 'Invalid description'
    if not head or not isinstance(head, str):
        return None, 'Head branch is required'
    if not isinstance(base, str) or not is_valid_ref(base):
        return None, 'Invalid base branch'
    if not git.branch_sha(repo['id'], base):
        return None, f'Base branch {base} does not exist'
    if head == base:
        return None, 'Head and base must be different branches'

    number = pulls.create(repo['id'], author['id'], title.strip()[:MAX_TITLE],
                          (body or '')[:MAX_BODY], head, base)
    repos.touch(repo['id'])
    return number, None


def merge_pull_request(repo, pull, user):
    """Returns (merge_commit_sha, error, details)."""
    if pull['state'] != 'open':
        return None, 'Pull request is not open', None

    message = f"Merge pull request #{pull['number']} from {pull['head']}\n\n{pull['title']}"
    result = git.merge(repo['id'], pull['head'], pull['base'], message, author_identity(user))
    if result.returncode != 0:
        return None, 'Merge failed', (result.stderr or result.stdout).strip()

    sha = git.head_of_work(repo['id'])
    pulls.set_state(repo['id'], pull['number'], 'merged',
                    merged_by=user['id'], merged_at=now(), merge_commit=sha)
    repos.touch(repo['id'])
    return sha, None, None


def set_open_state(repo, pull, state):
    if pull['state'] == 'merged' or state not in ('open', 'closed'):
        return False
    pulls.set_state(repo['id'], pull['number'], state)
    return True


def pull_status(repo, pull):
    """What the pull request page needs to know about the two branches."""
    status = {'head_sha': None, 'base_sha': None, 'ahead': 0, 'behind': 0, 'mergeable': False}
    if pull['state'] != 'open':
        return status
    status['base_sha'] = git.branch_sha(repo['id'], pull['base'])
    status['head_sha'] = git.branch_sha(repo['id'], pull['head'])
    if status['base_sha'] and status['head_sha']:
        status['ahead'], status['behind'] = git.ahead_behind(repo['id'], status['base_sha'], status['head_sha'])
        status['mergeable'] = git.can_merge_cleanly(repo['id'], status['base_sha'], status['head_sha'])
    return status
