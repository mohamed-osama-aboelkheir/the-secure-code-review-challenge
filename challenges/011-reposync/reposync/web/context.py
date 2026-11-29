from flask import abort, g

from ..extensions import git, pulls, repos, users
from ..permissions import can_view, can_write, is_admin


def load_repo(owner, name, need='read'):
    """Look up <owner>/<name> and enforce access. Private repositories the viewer cannot see
    are reported as 404, exactly like repositories that do not exist."""
    owner_user = users.find_by_username(owner)
    if not owner_user:
        abort(404)
    repo = repos.find_by_owner_and_name(owner_user['id'], name)
    viewer = g.user['id'] if g.get('user') else None
    if not repo or not can_view(repo, viewer):
        abort(404)
    if need == 'write' and not can_write(repo, viewer):
        abort(403)
    if need == 'admin' and not is_admin(repo, viewer):
        abort(403)
    g.repo = repo
    g.repo_owner = owner_user
    g.open_pulls = pulls.count_by_state(repo['id'])['open']
    return repo


def resolve_or_404(repo, ref):
    sha = git.resolve(repo['id'], ref)
    if not sha:
        abort(404)
    return sha


def breadcrumbs(path):
    crumbs = []
    acc = []
    for part in [p for p in (path or '').split('/') if p]:
        acc.append(part)
        crumbs.append({'name': part, 'path': '/'.join(acc)})
    return crumbs
