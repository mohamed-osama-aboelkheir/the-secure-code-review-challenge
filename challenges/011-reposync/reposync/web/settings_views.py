from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from ..auth import check_password, hash_password, login_required, login_session
from ..extensions import repos, users
from ..permissions import COLLABORATOR_ROLES, is_member
from ..services.repositories import VISIBILITIES, delete_repository, valid_repo_name
from .context import load_repo

bp = Blueprint('settings', __name__)


# ── account ─────────────────────────────────────────────────────────────────

@bp.route('/settings/profile', methods=['GET', 'POST'])
@login_required
def profile():
    if request.method == 'POST':
        users.update_profile(g.user['id'], request.form.get('full_name', '').strip()[:64],
                             request.form.get('bio', '').strip()[:280])
        flash('Profile updated.', 'success')
        return redirect(url_for('settings.profile'))
    return render_template('settings/profile.html')


@bp.post('/settings/password')
@login_required
def password():
    current = request.form.get('current', '')
    new = request.form.get('new', '')
    if not check_password(g.user, current):
        flash('Your current password is incorrect.', 'danger')
    elif len(new) < 8:
        flash('Password must be at least 8 characters.', 'danger')
    elif new != request.form.get('confirm', ''):
        flash('Passwords do not match.', 'danger')
    else:
        users.set_password(g.user['id'], hash_password(new))
        login_session(users.find_by_id(g.user['id']))
        flash('Password changed. Other sessions were signed out.', 'success')
    return redirect(url_for('settings.profile'))


# ── repository ──────────────────────────────────────────────────────────────

@bp.route('/<owner>/<name>/settings', methods=['GET', 'POST'])
@login_required
def repo_general(owner, name):
    repo = load_repo(owner, name, need='admin')
    if request.method == 'POST':
        new_name = request.form.get('name', repo['name']).strip()
        visibility = request.form.get('visibility', repo['visibility'])
        description = request.form.get('description', '').strip()[:280]
        if not valid_repo_name(new_name):
            flash('Repository names may only contain letters, digits, ".", "-" and "_".', 'danger')
        elif visibility not in VISIBILITIES:
            flash('Visibility must be public or private.', 'danger')
        elif not repos.update(repo['id'], {'name': new_name, 'visibility': visibility,
                                           'description': description}):
            flash(f'{repo["owner_username"]} already has a repository named {new_name}.', 'danger')
        else:
            flash('Repository settings saved.', 'success')
            return redirect(url_for('settings.repo_general', owner=owner, name=new_name))
    return render_template('repo/settings.html', repo=repo, section='general')


@bp.post('/<owner>/<name>/settings/delete')
@login_required
def repo_delete(owner, name):
    repo = load_repo(owner, name, need='admin')
    if request.form.get('confirm') != f'{owner}/{repo["name"]}':
        flash('Type the full repository name to confirm.', 'danger')
        return redirect(url_for('settings.repo_general', owner=owner, name=name))
    delete_repository(repo)
    flash(f'{owner}/{repo["name"]} was deleted.', 'success')
    return redirect(url_for('main.home'))


@bp.route('/<owner>/<name>/settings/collaborators', methods=['GET', 'POST'])
@login_required
def collaborators(owner, name):
    repo = load_repo(owner, name, need='admin')
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        role = request.form.get('role', 'read')
        target = users.find_by_username(username)
        if role not in COLLABORATOR_ROLES:
            flash('Role must be read or write.', 'danger')
        elif not target:
            flash(f'No user named {username}.', 'danger')
        elif is_member(repo, target['id']):
            flash(f'{target["username"]} is already a collaborator.', 'warning')
        else:
            repos.add_member(repo['id'], target['id'], role)
            flash(f'{target["username"]} added with {role} access.', 'success')
        return redirect(url_for('settings.collaborators', owner=owner, name=name))

    people = users.find_many([m['user_id'] for m in repo['members']])
    return render_template('repo/settings.html', repo=repo, section='collaborators', people=people)


@bp.post('/<owner>/<name>/settings/collaborators/<user_id>')
@login_required
def collaborator_update(owner, name, user_id):
    repo = load_repo(owner, name, need='admin')
    if user_id == repo['owner_id'] or not is_member(repo, user_id):
        flash('That collaborator cannot be changed.', 'danger')
    elif request.form.get('action') == 'remove':
        repos.remove_member(repo['id'], user_id)
        flash('Collaborator removed.', 'success')
    elif request.form.get('role') in COLLABORATOR_ROLES:
        repos.set_member_role(repo['id'], user_id, request.form['role'])
        flash('Role updated.', 'success')
    return redirect(url_for('settings.collaborators', owner=owner, name=name))
