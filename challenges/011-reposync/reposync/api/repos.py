from flask import g, jsonify, request

from ..extensions import git, repos, users
from ..auth import require_token
from ..git.refs import is_valid_ref
from ..permissions import COLLABORATOR_ROLES, can_view, can_write, is_admin, is_member
from ..services.repositories import VISIBILITIES, create_repository, valid_repo_name
from . import api


def repo_json(repo):
    return {
        'id': repo['id'],
        'name': repo['name'],
        'full_name': f"{repo['owner_username']}/{repo['name']}",
        'owner': repo['owner_username'],
        'description': repo.get('description', ''),
        'visibility': repo['visibility'],
        'default_branch': repo['default_branch'],
        'stars': len(repo.get('stars', [])),
        'created_at': repo['created_at'].isoformat(),
        'updated_at': repo['updated_at'].isoformat(),
    }


def visible_repo_or_none(repo_id):
    repo = repos.find_by_id(repo_id)
    if not repo or not can_view(repo, g.user['id']):
        return None
    return repo


NOT_FOUND = ({'error': 'Repository not found'}, 404)


@api.get('/repos')
@require_token
def list_repos():
    return jsonify([repo_json(r) for r in repos.find_all_for_member(g.user['id'])])


@api.post('/repos')
@require_token
def create_repo():
    data = request.get_json(silent=True) or {}
    repo, error = create_repository(g.user, data.get('name'), data.get('description', ''),
                                    data.get('visibility', 'private'))
    if error:
        return jsonify({'error': error}), 400
    return jsonify(repo_json(repo)), 201


@api.get('/repos/<repo_id>')
@require_token
def get_repo(repo_id):
    repo = visible_repo_or_none(repo_id)
    if not repo:
        return NOT_FOUND
    return jsonify(repo_json(repo))


@api.put('/repos/<repo_id>')
@require_token
def update_repo(repo_id):
    repo = visible_repo_or_none(repo_id)
    if not repo:
        return NOT_FOUND
    if not is_admin(repo, g.user['id']):
        return jsonify({'error': 'Admin access required'}), 403

    data = request.get_json(silent=True) or {}
    fields = {}
    if 'name' in data:
        if not valid_repo_name(data['name']):
            return jsonify({'error': 'Invalid name'}), 400
        fields['name'] = data['name']
    if 'description' in data:
        if not isinstance(data['description'], str):
            return jsonify({'error': 'Invalid description'}), 400
        fields['description'] = data['description'].strip()[:280]
    if 'visibility' in data:
        if data['visibility'] not in VISIBILITIES:
            return jsonify({'error': 'Visibility must be public or private'}), 400
        fields['visibility'] = data['visibility']
    if fields and not repos.update(repo_id, fields):
        return jsonify({'error': 'A repository with that name already exists'}), 409
    return jsonify(repo_json(repos.find_by_id(repo_id)))


# ── collaborators ───────────────────────────────────────────────────────────

@api.get('/repos/<repo_id>/collaborators')
@require_token
def list_collaborators(repo_id):
    repo = visible_repo_or_none(repo_id)
    if not repo:
        return NOT_FOUND
    people = users.find_many([m['user_id'] for m in repo['members']])
    return jsonify([
        {'username': people[m['user_id']]['username'], 'role': m['role']}
        for m in repo['members'] if m['user_id'] in people
    ])


@api.post('/repos/<repo_id>/collaborators')
@require_token
def add_collaborator(repo_id):
    repo = visible_repo_or_none(repo_id)
    if not repo:
        return NOT_FOUND
    if not is_admin(repo, g.user['id']):
        return jsonify({'error': 'Admin access required'}), 403

    data = request.get_json(silent=True) or {}
    username = data.get('username')
    role = data.get('role', 'read')
    if not username or not isinstance(username, str):
        return jsonify({'error': 'Username is required'}), 400
    if role not in COLLABORATOR_ROLES:
        return jsonify({'error': 'Role must be one of: read, write'}), 400
    target = users.find_by_username(username)
    if not target:
        return jsonify({'error': 'User not found'}), 404
    if is_member(repo, target['id']):
        return jsonify({'error': 'User is already a collaborator'}), 409
    repos.add_member(repo_id, target['id'], role)
    return jsonify({'message': f"{target['username']} added as {role}"}), 201


# ── branches ────────────────────────────────────────────────────────────────

@api.get('/repos/<repo_id>/branches')
@require_token
def list_branches(repo_id):
    repo = visible_repo_or_none(repo_id)
    if not repo:
        return NOT_FOUND
    return jsonify([{'name': b['name'], 'sha': b['sha']} for b in git.list_branches(repo_id)])


@api.post('/repos/<repo_id>/branches')
@require_token
def create_branch(repo_id):
    repo = visible_repo_or_none(repo_id)
    if not repo:
        return NOT_FOUND
    if not can_write(repo, g.user['id']):
        return jsonify({'error': 'Write access required'}), 403

    data = request.get_json(silent=True) or {}
    name = data.get('name')
    base = data.get('from', repo['default_branch'])
    if not name or not isinstance(name, str):
        return jsonify({'error': 'Branch name is required'}), 400
    if not is_valid_ref(name) or not is_valid_ref(base):
        return jsonify({'error': 'Invalid branch name'}), 400
    base_sha = git.branch_sha(repo_id, base)
    if not base_sha:
        return jsonify({'error': f'Branch {base} does not exist'}), 400
    result = git.create_branch(repo_id, name, base_sha)
    if result.returncode != 0:
        return jsonify({'error': 'Could not create branch', 'details': result.stderr.strip()}), 400
    repos.touch(repo_id)
    return jsonify({'name': name, 'from': base, 'sha': base_sha}), 201
