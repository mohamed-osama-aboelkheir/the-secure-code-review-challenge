from flask import (Blueprint, Response, abort, current_app, flash, g, redirect, render_template,
                   request, url_for)

from ..auth import login_required
from ..extensions import git, repos
from ..git.refs import is_sha, is_valid_path, is_valid_ref
from ..rendering import highlight_code, is_binary, is_markdown, language_of
from ..services.pull_requests import author_identity
from .context import breadcrumbs, load_repo, resolve_or_404

bp = Blueprint('repo', __name__, url_prefix='/<owner>/<name>')

README_NAMES = ('readme.md', 'readme.markdown', 'readme.txt', 'readme')
LAST_COMMIT_LIMIT = 60


@bp.get('')
def code(owner, name):
    repo = load_repo(owner, name)
    return _render_tree(repo, repo['default_branch'], '')


@bp.get('/tree/<path:rest>')
def tree(owner, name, rest):
    repo = load_repo(owner, name)
    ref, path = git.split_ref_path(repo['id'], rest)
    return _render_tree(repo, ref, path)


def _render_tree(repo, ref, path):
    sha = resolve_or_404(repo, ref)
    if path:
        kind = git.object_type(repo['id'], sha, path)
        if kind == 'blob':
            return redirect(url_for('repo.blob', owner=g.repo_owner['username'], name=repo['name'],
                                    rest=f'{ref}/{path}'))
        if kind != 'tree':
            abort(404)
    entries = git.ls_tree(repo['id'], sha, path)
    if entries is None:
        abort(404)
    if len(entries) <= LAST_COMMIT_LIMIT:
        for entry in entries:
            entry['commit'] = git.last_commit(repo['id'], sha, entry['path'])

    readme = None
    for entry in entries:
        if entry['type'] == 'blob' and entry['name'].lower() in README_NAMES:
            data = git.read_blob(repo['id'], sha, entry['path']) or b''
            text = data[:current_app.config['MAX_BLOB_DISPLAY_BYTES']].decode('utf-8', 'replace')
            readme = {'name': entry['name'], 'text': text, 'markdown': is_markdown(entry['name'])}
            break

    return render_template(
        'repo/tree.html', repo=repo, ref=ref, sha=sha, path=path, entries=entries, readme=readme,
        crumbs=breadcrumbs(path), branches=git.branch_names(repo['id']),
        latest=git.last_commit(repo['id'], sha, path or None),
        commit_count=git.commit_count(repo['id'], sha),
    )


@bp.get('/blob/<path:rest>')
def blob(owner, name, rest):
    repo = load_repo(owner, name)
    ref, path = git.split_ref_path(repo['id'], rest)
    sha = resolve_or_404(repo, ref)
    if not path or git.object_type(repo['id'], sha, path) != 'blob':
        abort(404)
    data = git.read_blob(repo['id'], sha, path)
    if data is None:
        abort(404)

    filename = path.rsplit('/', 1)[-1]
    limit = current_app.config['MAX_BLOB_DISPLAY_BYTES']
    view = {'binary': is_binary(data), 'too_large': len(data) > limit, 'size': len(data),
            'language': language_of(filename), 'html': None, 'markdown': None, 'lines': 0}
    if not view['binary'] and not view['too_large']:
        text = data.decode('utf-8', 'replace')
        view['lines'] = text.count('\n') + (0 if text.endswith('\n') or not text else 1)
        if is_markdown(filename) and request.args.get('plain') != '1':
            view['markdown'] = text
        else:
            view['html'] = highlight_code(filename, text)

    return render_template('repo/blob.html', repo=repo, ref=ref, sha=sha, path=path, filename=filename,
                           view=view, crumbs=breadcrumbs(path), branches=git.branch_names(repo['id']),
                           latest=git.last_commit(repo['id'], sha, path),
                           is_branch=bool(git.branch_sha(repo['id'], ref)))


@bp.get('/raw/<path:rest>')
def raw(owner, name, rest):
    repo = load_repo(owner, name)
    ref, path = git.split_ref_path(repo['id'], rest)
    sha = resolve_or_404(repo, ref)
    if not path or git.object_type(repo['id'], sha, path) != 'blob':
        abort(404)
    data = git.read_blob(repo['id'], sha, path)
    mimetype = 'application/octet-stream' if is_binary(data) else 'text/plain'
    response = Response(data, mimetype=mimetype)
    if mimetype == 'text/plain':
        response.charset = 'utf-8'
    response.headers['Content-Security-Policy'] = "default-src 'none'; sandbox"
    return response


@bp.get('/commits', defaults={'rest': None})
@bp.get('/commits/<path:rest>')
def commits(owner, name, rest):
    repo = load_repo(owner, name)
    if rest is None:
        ref, path = repo['default_branch'], ''
    else:
        ref, path = git.split_ref_path(repo['id'], rest)
    sha = resolve_or_404(repo, ref)
    page = max(request.args.get('page', 1, type=int), 1)
    per_page = 30
    history = git.log(repo['id'], sha, path=path or None, limit=per_page + 1, skip=(page - 1) * per_page)
    groups = []
    for commit in history[:per_page]:
        day = commit['date'].strftime('%b %d, %Y')
        if not groups or groups[-1]['day'] != day:
            groups.append({'day': day, 'commits': []})
        groups[-1]['commits'].append(commit)
    return render_template('repo/commits.html', repo=repo, ref=ref, path=path, groups=groups, page=page,
                           has_next=len(history) > per_page, branches=git.branch_names(repo['id']))


@bp.get('/commit/<sha>')
def commit(owner, name, sha):
    repo = load_repo(owner, name)
    if not is_sha(sha):
        abort(404)
    full = resolve_or_404(repo, sha)
    detail = git.show_commit(repo['id'], full)
    if not detail:
        abort(404)
    return render_template('repo/commit.html', repo=repo, commit=detail)


# ── branches ────────────────────────────────────────────────────────────────

@bp.route('/branches', methods=['GET', 'POST'])
def branches(owner, name):
    repo = load_repo(owner, name)
    if request.method == 'POST':
        repo = load_repo(owner, name, need='write')
        new_name = request.form.get('name', '').strip()
        source = request.form.get('from', repo['default_branch'])
        if not is_valid_ref(new_name) or not is_valid_ref(source):
            flash('That is not a valid branch name.', 'danger')
        else:
            source_sha = git.branch_sha(repo['id'], source)
            result = git.create_branch(repo['id'], new_name, source_sha) if source_sha else None
            if result is None:
                flash(f'Branch {source} does not exist.', 'danger')
            elif result.returncode != 0:
                flash(f'Could not create branch: {result.stderr.strip()}', 'danger')
            else:
                repos.touch(repo['id'])
                flash(f'Branch {new_name} created from {source}.', 'success')
        return redirect(url_for('repo.branches', owner=owner, name=name))

    all_branches = git.list_branches(repo['id'])
    default_sha = git.branch_sha(repo['id'], repo['default_branch'])
    for branch in all_branches:
        branch['ahead'], branch['behind'] = (0, 0) if branch['name'] == repo['default_branch'] \
            else git.ahead_behind(repo['id'], default_sha, branch['sha'])
    return render_template('repo/branches.html', repo=repo, branches=all_branches)


@bp.post('/branches/delete')
def delete_branch(owner, name):
    repo = load_repo(owner, name, need='write')
    branch = request.form.get('name', '')
    if branch == repo['default_branch']:
        flash('The default branch cannot be deleted.', 'danger')
    elif not is_valid_ref(branch) or git.delete_branch(repo['id'], branch).returncode != 0:
        flash('Could not delete that branch.', 'danger')
    else:
        flash(f'Branch {branch} deleted.', 'success')
    return redirect(url_for('repo.branches', owner=owner, name=name))


# ── web editor ──────────────────────────────────────────────────────────────

def _branch_and_path(repo, rest):
    ref, path = git.split_ref_path(repo['id'], rest)
    parent = git.branch_sha(repo['id'], ref)
    if not parent:
        abort(404)
    return ref, path, parent


def _commit_from_form(repo, branch, parent, path, content, delete=False, old_path=None):
    """Commit to `branch`, or to a new branch if the form asked for one. Returns the branch."""
    message = request.form.get('message', '').strip() or (
        f'Delete {path}' if delete else f'Update {path}')
    extended = request.form.get('description', '').strip()
    if extended:
        message = f'{message}\n\n{extended}'

    target = branch
    if request.form.get('commit_choice') == 'new-branch':
        target = request.form.get('new_branch', '').strip()
        if not is_valid_ref(target) or git.branch_sha(repo['id'], target):
            flash('Choose a new, valid branch name.', 'danger')
            return None
        if git.create_branch(repo['id'], target, parent).returncode != 0:
            flash('Could not create that branch.', 'danger')
            return None

    new_sha = git.commit_file(repo['id'], target, parent, path, content, message,
                              author_identity(g.user), delete=delete, old_path=old_path)
    if not new_sha:
        flash('Someone else changed this branch while you were editing. Reload and try again.', 'danger')
        return None
    repos.touch(repo['id'])
    return target


def _after_commit(repo, branch, target, path):
    owner = g.repo_owner['username']
    if target != branch:
        flash(f'Committed to new branch {target}. Open a pull request to propose the change.', 'success')
        return redirect(url_for('pulls.compare', owner=owner, name=repo['name'], base=branch, head=target))
    flash('Changes committed.', 'success')
    if path is None:
        return redirect(url_for('repo.tree', owner=owner, name=repo['name'], rest=branch))
    return redirect(url_for('repo.blob', owner=owner, name=repo['name'], rest=f'{branch}/{path}'))


@bp.route('/new/<path:rest>', methods=['GET', 'POST'])
@login_required
def new_file(owner, name, rest):
    repo = load_repo(owner, name, need='write')
    branch, directory, parent = _branch_and_path(repo, rest)
    if request.method == 'POST':
        filename = request.form.get('filename', '').strip().strip('/')
        path = f'{directory}/{filename}' if directory else filename
        if not is_valid_path(path):
            flash('That file name is not allowed.', 'danger')
        elif git.object_type(repo['id'], parent, path):
            flash(f'{path} already exists. Edit it instead.', 'danger')
        else:
            content = request.form.get('content', '').replace('\r\n', '\n').encode('utf-8')
            target = _commit_from_form(repo, branch, parent, path, content)
            if target:
                return _after_commit(repo, branch, target, path)
    return render_template('repo/editor.html', repo=repo, ref=branch, mode='new', directory=directory,
                           crumbs=breadcrumbs(directory), form=request.form)


@bp.route('/edit/<path:rest>', methods=['GET', 'POST'])
@login_required
def edit_file(owner, name, rest):
    repo = load_repo(owner, name, need='write')
    branch, path, parent = _branch_and_path(repo, rest)
    if not path or git.object_type(repo['id'], parent, path) != 'blob':
        abort(404)
    data = git.read_blob(repo['id'], parent, path)
    if is_binary(data):
        flash('Binary files cannot be edited in the browser.', 'warning')
        return redirect(url_for('repo.blob', owner=owner, name=name, rest=rest))

    if request.method == 'POST':
        directory = path.rpartition('/')[0]
        filename = request.form.get('filename', '').strip().strip('/') or path.rpartition('/')[2]
        new_path = f'{directory}/{filename}' if directory else filename
        if not is_valid_path(new_path):
            flash('That file name is not allowed.', 'danger')
        elif new_path != path and git.object_type(repo['id'], parent, new_path):
            flash(f'{new_path} already exists.', 'danger')
        else:
            content = request.form.get('content', '').replace('\r\n', '\n').encode('utf-8')
            target = _commit_from_form(repo, branch, parent, new_path, content, old_path=path)
            if target:
                return _after_commit(repo, branch, target, new_path)

    return render_template('repo/editor.html', repo=repo, ref=branch, mode='edit', path=path,
                           directory=path.rpartition('/')[0], filename=path.rpartition('/')[2],
                           crumbs=breadcrumbs(path.rpartition('/')[0]),
                           content=data.decode('utf-8', 'replace'), form=request.form)


@bp.post('/delete/<path:rest>')
@login_required
def delete_file(owner, name, rest):
    repo = load_repo(owner, name, need='write')
    branch, path, parent = _branch_and_path(repo, rest)
    if not path or git.object_type(repo['id'], parent, path) != 'blob':
        abort(404)
    target = _commit_from_form(repo, branch, parent, path, b'', delete=True)
    if not target:
        return redirect(url_for('repo.blob', owner=owner, name=name, rest=rest))
    return _after_commit(repo, branch, target, None)


# ── stars ───────────────────────────────────────────────────────────────────

@bp.post('/star')
@login_required
def star(owner, name):
    repo = load_repo(owner, name)
    if g.user['id'] in repo.get('stars', []):
        repos.unstar(repo['id'], g.user['id'])
    else:
        repos.star(repo['id'], g.user['id'])
    return redirect(url_for('repo.code', owner=owner, name=name))
