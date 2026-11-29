from flask import g, jsonify, request

from ..auth import require_token
from ..extensions import pulls, users
from ..permissions import can_write
from ..services.pull_requests import merge_pull_request, open_pull_request
from . import api
from .repos import NOT_FOUND, visible_repo_or_none


def pull_json(pull, people):
    author = people.get(pull['author_id'])
    data = {
        'number': pull['number'],
        'title': pull['title'],
        'body': pull.get('body', ''),
        'state': pull['state'],
        'head': pull['head'],
        'base': pull['base'],
        'author': author['username'] if author else None,
        'created_at': pull['created_at'].isoformat(),
        'updated_at': pull['updated_at'].isoformat(),
    }
    if pull['state'] == 'merged':
        data['merge_commit'] = pull.get('merge_commit')
    return data


@api.get('/repos/<repo_id>/pulls')
@require_token
def list_pulls(repo_id):
    repo = visible_repo_or_none(repo_id)
    if not repo:
        return NOT_FOUND
    listed = pulls.find_all_for_repo(repo_id, request.args.get('state'))
    people = users.find_many({p['author_id'] for p in listed})
    return jsonify([pull_json(p, people) for p in listed])


@api.post('/repos/<repo_id>/pulls')
@require_token
def create_pull(repo_id):
    repo = visible_repo_or_none(repo_id)
    if not repo:
        return NOT_FOUND
    data = request.get_json(silent=True) or {}
    number, error = open_pull_request(repo, g.user, data.get('title'), data.get('body', ''),
                                      data.get('head'), data.get('base', repo['default_branch']))
    if error:
        return jsonify({'error': error}), 400
    pull = pulls.find_by_number(repo_id, number)
    return jsonify(pull_json(pull, {g.user['id']: g.user})), 201


@api.get('/repos/<repo_id>/pulls/<int:number>')
@require_token
def get_pull(repo_id, number):
    repo = visible_repo_or_none(repo_id)
    if not repo:
        return NOT_FOUND
    pull = pulls.find_by_number(repo_id, number)
    if not pull:
        return jsonify({'error': 'Pull request not found'}), 404
    return jsonify(pull_json(pull, users.find_many([pull['author_id']])))


@api.post('/repos/<repo_id>/pulls/<int:number>/merge')
@require_token
def merge_pull(repo_id, number):
    repo = visible_repo_or_none(repo_id)
    if not repo:
        return NOT_FOUND
    if not can_write(repo, g.user['id']):
        return jsonify({'error': 'Write access required'}), 403
    pull = pulls.find_by_number(repo_id, number)
    if not pull:
        return jsonify({'error': 'Pull request not found'}), 404

    sha, error, details = merge_pull_request(repo, pull, g.user)
    if error == 'Pull request is not open':
        return jsonify({'error': error}), 409
    if error:
        return jsonify({'error': error, 'details': details}), 500
    return jsonify({'message': 'Pull request merged', 'number': number, 'sha': sha})
