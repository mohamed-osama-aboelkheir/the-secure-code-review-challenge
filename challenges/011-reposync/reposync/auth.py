import re
from datetime import datetime, timedelta, timezone
from functools import wraps

import bcrypt
import jwt
from flask import current_app, flash, g, jsonify, redirect, request, session, url_for

from .extensions import users

USERNAME_RULES = 'Usernames are 3-32 characters: letters, digits and single hyphens.'
RESERVED_USERNAMES = {'api', 'explore', 'health', 'login', 'logout', 'new', 'pulls', 'register',
                      'settings', 'static', 'stars'}


def valid_username(username):
    return (
        isinstance(username, str)
        and 3 <= len(username) <= 32
        and bool(re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9]))*', username))
        and username.lower() not in RESERVED_USERNAMES
    )


def hash_password(password):
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')


def check_password(user, password):
    if not user or not isinstance(password, str):
        return False
    return bcrypt.checkpw(password.encode('utf-8'), user['password_hash'].encode('utf-8'))


def register_user(username, password, confirm=None):
    """Shared by the web form and the JSON API. Returns (user_id, error)."""
    if not isinstance(username, str) or not isinstance(password, str):
        return None, 'Username and password are required'
    if not valid_username(username):
        return None, USERNAME_RULES
    if len(password) < 8:
        return None, 'Password must be at least 8 characters'
    if confirm is not None and confirm != password:
        return None, 'Passwords do not match'
    if users.find_by_username(username):
        return None, 'Username already taken'
    user_id = users.create(username, hash_password(password))
    if not user_id:
        return None, 'Username already taken'
    return user_id, None


# ── web sessions ───────────────────────────────────────────────────────────

def load_session_user():
    g.user = None
    user_id = session.get('user_id')
    if user_id:
        user = users.find_by_id(user_id)
        if user and session.get('pw') == user['password_hash'][-16:]:
            g.user = user
        else:
            session.clear()


def login_session(user):
    session.clear()
    session['user_id'] = user['id']
    session['pw'] = user['password_hash'][-16:]
    session.permanent = True


def current_user_id():
    return g.user['id'] if g.get('user') else None


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.get('user'):
            flash('Please sign in to continue.', 'info')
            return redirect(url_for('auth.login', next=request.full_path.rstrip('?')))
        return view(*args, **kwargs)
    return wrapped


# ── API tokens ─────────────────────────────────────────────────────────────

def issue_token(user):
    exp = datetime.now(timezone.utc) + timedelta(hours=current_app.config['JWT_TTL_HOURS'])
    return jwt.encode({'user_id': user['id'], 'exp': exp}, current_app.config['JWT_SECRET'],
                      algorithm='HS256')


def require_token(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        auth_header = request.headers.get('Authorization', '')
        if not auth_header.startswith('Bearer '):
            return jsonify({'error': 'Authorization required'}), 401
        try:
            payload = jwt.decode(auth_header[7:], current_app.config['JWT_SECRET'],
                                 algorithms=['HS256'], options={'require': ['exp', 'user_id']})
        except jwt.PyJWTError:
            return jsonify({'error': 'Invalid token'}), 401
        user = users.find_by_id(payload['user_id'])
        if not user:
            return jsonify({'error': 'Invalid token'}), 401
        g.user = user
        return f(*args, **kwargs)
    return decorated
