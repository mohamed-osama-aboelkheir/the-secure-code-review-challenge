from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..auth import login_required
from ..extensions import pulls, repos, users
from ..permissions import can_view
from ..services.repositories import create_repository

bp = Blueprint('main', __name__)


@bp.get('/')
def home():
    if not g.user:
        public = repos.find_public(limit=6)
        return render_template('landing.html', repos=public)
    mine = repos.find_all_for_member(g.user['id'])
    recent = pulls.find_recent_for_repos([r['id'] for r in mine], limit=8)
    by_id = {r['id']: r for r in mine}
    authors = users.find_many({p['author_id'] for p in recent})
    return render_template('dashboard.html', repos=mine, recent=recent, repo_by_id=by_id, authors=authors)


@bp.get('/explore')
def explore():
    q = request.args.get('q', '').strip()[:64]
    found = repos.find_public(q or None)
    return render_template('explore.html', repos=found, q=q)


@bp.route('/new', methods=['GET', 'POST'])
@login_required
def new_repo():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        repo, error = create_repository(g.user, name, request.form.get('description', ''),
                                        request.form.get('visibility', 'private'))
        if error:
            flash(error, 'danger')
            return render_template('new_repo.html', form=request.form), 400
        flash('Repository created.', 'success')
        return redirect(url_for('repo.code', owner=g.user['username'], name=repo['name']))
    return render_template('new_repo.html', form={})


@bp.get('/pulls')
@login_required
def my_pulls():
    mine = pulls.find_open_by_author(g.user['id'])
    repo_by_id = {}
    for p in mine:
        repo = repos.find_by_id(p['repo_id'])
        if repo and can_view(repo, g.user['id']):
            repo_by_id[p['repo_id']] = repo
    mine = [p for p in mine if p['repo_id'] in repo_by_id]
    return render_template('my_pulls.html', pulls=mine, repo_by_id=repo_by_id)


@bp.get('/<username>')
def profile(username):
    user = users.find_by_username(username)
    if not user:
        abort(404)
    viewer = g.user['id'] if g.user else None
    tab = request.args.get('tab', 'repositories')
    if tab == 'stars':
        listed = [r for r in repos.find_starred_by(user['id']) if can_view(r, viewer)]
    else:
        tab = 'repositories'
        listed = [r for r in repos.find_owned_by(user['id']) if can_view(r, viewer)]
    owned_count = len([r for r in repos.find_owned_by(user['id']) if can_view(r, viewer)])
    return render_template('profile.html', profile=user, repos=listed, tab=tab, owned_count=owned_count)
