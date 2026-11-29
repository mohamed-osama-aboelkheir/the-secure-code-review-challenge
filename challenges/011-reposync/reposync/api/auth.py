from flask import g, jsonify, request

from ..auth import check_password, issue_token, register_user, require_token
from ..extensions import users
from . import api


def public_user(user):
    return {'id': user['id'], 'username': user['username'], 'full_name': user.get('full_name', '')}


@api.post('/auth/register')
def register():
    data = request.get_json(silent=True) or {}
    user_id, error = register_user(data.get('username'), data.get('password'))
    if error:
        status = 409 if error == 'Username already taken' else 400
        return jsonify({'error': error}), status
    return jsonify({'id': user_id, 'username': data['username']}), 201


@api.post('/auth/login')
def login():
    data = request.get_json(silent=True) or {}
    user = users.find_by_username(data.get('username'))
    if not check_password(user, data.get('password')):
        return jsonify({'error': 'Invalid credentials'}), 401
    return jsonify({'token': issue_token(user)})


@api.get('/user')
@require_token
def me():
    return jsonify(public_user(g.user))
