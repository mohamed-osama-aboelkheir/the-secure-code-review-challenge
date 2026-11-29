from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..auth import login_required
from ..extensions import comments, git, pulls, users
from ..services.pull_requests import (merge_pull_request, open_pull_request, pull_status,
                                      set_open_state)
from .context import load_repo

bp = Blueprint('pulls', __name__, url_prefix='/<owner>/<name>')

MAX_COMMENT = 20000


@bp.get('/pulls')
def index(owner, name):
    repo = load_repo(owner, name)
    state = request.args.get('state', 'open')
    if state not in ('open', 'closed', 'merged', 'all'):
        state = 'open'
    listed = pulls.find_all_for_repo(repo['id'], None if state == 'all' else state)
    counts = pulls.count_by_state(repo['id'])
    authors = users.find_many({p['author_id'] for p in listed})
    return render_template('pulls/index.html', repo=repo, pulls=listed, state=state, counts=counts,
                           authors=authors)


@bp.get('/compare')
def compare(owner, name):
    repo = load_repo(owner, name)
    branches = git.branch_names(repo['id'])
    base = request.args.get('base', repo['default_branch'])
    head = request.args.get('head', '')
    base_sha = git.branch_sha(repo['id'], base) if base in branches else None
    head_sha = git.branch_sha(repo['id'], head) if head in branches else None

    comparison = None
    if base_sha and head_sha and base != head:
        comparison = git.compare(repo['id'], base_sha, head_sha)
        comparison['mergeable'] = git.can_merge_cleanly(repo['id'], base_sha, head_sha)
    return render_template('pulls/compare.html', repo=repo, branches=branches, base=base, head=head,
                           comparison=comparison, form={})


@bp.post('/pulls')
@login_required
def create(owner, name):
    repo = load_repo(owner, name)
    number, error = open_pull_request(repo, g.user, request.form.get('title'), request.form.get('body', ''),
                                      request.form.get('head'), request.form.get('base'))
    if error:
        flash(error, 'danger')
        return redirect(url_for('pulls.compare', owner=owner, name=name,
                                base=request.form.get('base', ''), head=request.form.get('head', '')))
    return redirect(url_for('pulls.show', owner=owner, name=name, number=number))


def _load_pull(repo, number):
    pull = pulls.find_by_number(repo['id'], number)
    if not pull:
        abort(404)
    return pull


@bp.get('/pull/<int:number>')
def show(owner, name, number):
    repo = load_repo(owner, name)
    pull = _load_pull(repo, number)
    tab = request.args.get('tab', 'conversation')
    status = pull_status(repo, pull)

    if pull['state'] == 'merged' and pull.get('merge_commit'):
        merge = git.last_commit(repo['id'], pull['merge_commit'])
        base_sha, head_sha = (merge['parents'] + [None, None])[:2] if merge else (None, None)
    else:
        base_sha = status['base_sha'] or git.branch_sha(repo['id'], pull['base'])
        head_sha = status['head_sha'] or git.branch_sha(repo['id'], pull['head'])
    comparison = git.compare(repo['id'], base_sha, head_sha) if base_sha and head_sha else None

    thread = comments.find_for_pull(repo['id'], number)
    people = users.find_many({pull['author_id'], pull.get('merged_by'), *[c['author_id'] for c in thread]}
                             - {None})
    return render_template('pulls/show.html', repo=repo, pull=pull, tab=tab, status=status,
                           comparison=comparison, thread=thread, people=people)


@bp.post('/pull/<int:number>/comment')
@login_required
def comment(owner, name, number):
    repo = load_repo(owner, name)
    pull = _load_pull(repo, number)
    body = request.form.get('body', '').strip()
    if not body:
        flash('Comment cannot be empty.', 'danger')
    else:
        comments.create(repo['id'], pull['number'], g.user['id'], body[:MAX_COMMENT])
    return redirect(url_for('pulls.show', owner=owner, name=name, number=number) + '#new-comment')


@bp.post('/pull/<int:number>/merge')
@login_required
def merge(owner, name, number):
    repo = load_repo(owner, name, need='write')
    pull = _load_pull(repo, number)
    sha, error, details = merge_pull_request(repo, pull, g.user)
    if error:
        flash(f'{error}. {details}' if details else error, 'danger')
    else:
        flash(f"Pull request #{number} merged into {pull['base']}.", 'success')
    return redirect(url_for('pulls.show', owner=owner, name=name, number=number))


@bp.post('/pull/<int:number>/state')
@login_required
def change_state(owner, name, number):
    repo = load_repo(owner, name)
    pull = _load_pull(repo, number)
    if pull['author_id'] != g.user['id']:
        repo = load_repo(owner, name, need='write')
    state = request.form.get('state')
    if not set_open_state(repo, pull, state):
        flash('That pull request cannot be changed.', 'danger')
    if state == 'closed':
        body = request.form.get('body', '').strip()
        if body:
            comments.create(repo['id'], pull['number'], g.user['id'], body[:MAX_COMMENT])
    return redirect(url_for('pulls.show', owner=owner, name=name, number=number))
