from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from ..auth import check_password, login_session, register_user
from ..extensions import users
from . import safe_next

bp = Blueprint('auth', __name__)


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if g.user:
        return redirect(url_for('main.home'))
    next_url = safe_next(request.values.get('next'))
    if request.method == 'POST':
        username = request.form.get('username', '')
        user = users.find_by_username(username)
        if check_password(user, request.form.get('password', '')):
            login_session(user)
            return redirect(next_url)
        flash('Incorrect username or password.', 'danger')
        return render_template('auth/login.html', username=username, next=next_url), 401
    return render_template('auth/login.html', next=next_url)


@bp.route('/register', methods=['GET', 'POST'])
def register():
    if g.user:
        return redirect(url_for('main.home'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        user_id, error = register_user(username, request.form.get('password', ''),
                                       request.form.get('confirm', ''))
        if error:
            flash(error, 'danger')
            return render_template('auth/register.html', username=username), 400
        login_session(users.find_by_id(user_id))
        flash(f'Welcome to RepoSync, {username}!', 'success')
        return redirect(url_for('main.home'))
    return render_template('auth/register.html')


@bp.post('/logout')
def logout():
    session.clear()
    return redirect(url_for('auth.login'))
