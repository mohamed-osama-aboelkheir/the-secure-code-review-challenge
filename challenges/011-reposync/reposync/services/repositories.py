import re

from ..extensions import comments, git, pulls, repos
from ..permissions import can_view

REPO_NAME = re.compile(r'^[A-Za-z0-9._-]{1,64}$')
VISIBILITIES = ('public', 'private')


def valid_repo_name(name):
    return isinstance(name, str) and bool(REPO_NAME.match(name)) and name not in ('.', '..') \
        and not name.lower().endswith('.git')


def create_repository(owner, name, description='', visibility='private'):
    """Shared by the web form and the JSON API. Returns (repo, error)."""
    if not valid_repo_name(name):
        return None, 'Repository names may only contain letters, digits, ".", "-" and "_".'
    if visibility not in VISIBILITIES:
        return None, 'Visibility must be public or private.'
    description = (description or '').strip()[:280] if isinstance(description, str) else ''
    if repos.find_by_owner_and_name(owner['id'], name):
        return None, f'You already have a repository named {name}.'
    repo_id = repos.create(owner, name, description, visibility)
    if not repo_id:
        return None, f'You already have a repository named {name}.'
    git.init_repo(repo_id, name, description)
    return repos.find_by_id(repo_id), None


def delete_repository(repo):
    pulls.delete_for_repo(repo['id'])
    comments.delete_for_repo(repo['id'])
    repos.delete(repo['id'])
    git.delete_repo(repo['id'])


def visible_repo(repo, user_id):
    return repo if repo and can_view(repo, user_id) else None
