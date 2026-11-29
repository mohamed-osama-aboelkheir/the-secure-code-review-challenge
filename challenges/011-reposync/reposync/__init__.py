import os
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from flask import Flask, g, jsonify, render_template, request
from flask_wtf.csrf import CSRFProtect

from . import extensions, rendering
from .auth import current_user_id, load_session_user
from .config import Config
from .db import init_db
from .git.service import GitService
from .permissions import can_write, is_admin, member_role
from .stores.pulls import CommentStore, PullRequestStore
from .stores.repos import RepoStore
from .stores.users import UserStore

csrf = CSRFProtect()

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def create_app():
    load_dotenv()
    app = Flask(__name__)
    app.config.from_object(Config)
    app.config.update(SECRET_KEY=os.environ.get('SECRET_KEY'), JWT_SECRET=os.environ.get('JWT_SECRET'))
    if not app.config['SECRET_KEY'] or not app.config['JWT_SECRET']:
        raise RuntimeError('SECRET_KEY and JWT_SECRET must be set (see .env.example)')
    app.permanent_session_lifetime = timedelta(days=7)

    db = init_db(app)
    extensions.bind(
        users=UserStore(db),
        repos=RepoStore(db),
        pulls=PullRequestStore(db),
        comments=CommentStore(db),
        git=GitService(app.config['REPO_DIR']),
    )

    csrf.init_app(app)

    from .api import api
    from .web.auth_views import bp as auth_bp
    from .web.main_views import bp as main_bp
    from .web.pull_views import bp as pull_bp
    from .web.repo_views import bp as repo_bp
    from .web.settings_views import bp as settings_bp

    csrf.exempt(api)
    app.register_blueprint(api)
    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(repo_bp)
    app.register_blueprint(pull_bp)
    app.register_blueprint(settings_bp)

    @app.before_request
    def _load_user():
        if not request.path.startswith(('/api/', '/static/')):
            load_session_user()

    @app.after_request
    def _security_headers(response):
        response.headers.setdefault('Content-Security-Policy', CSP)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        return response

    @app.get('/health')
    def health():
        return jsonify({'status': 'ok'})

    register_template_helpers(app)
    register_error_handlers(app)
    return app


def register_template_helpers(app):
    app.jinja_env.filters['markdown'] = rendering.render_markdown
    app.jinja_env.filters['avatar_color'] = rendering.avatar_color
    app.jinja_env.filters['filesize'] = rendering.human_size

    @app.template_filter('ago')
    def ago(value):
        if not isinstance(value, datetime):
            return ''
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        seconds = int((datetime.now(timezone.utc) - value).total_seconds())
        for unit, size in (('year', 31536000), ('month', 2592000), ('day', 86400),
                           ('hour', 3600), ('minute', 60)):
            if seconds >= size:
                n = seconds // size
                return f'{n} {unit}{"s" if n != 1 else ""} ago'
        return 'just now'

    @app.template_filter('isodate')
    def isodate(value):
        return value.strftime('%d %b %Y, %H:%M UTC') if isinstance(value, datetime) else ''

    @app.context_processor
    def _helpers():
        uid = current_user_id()
        macros = app.jinja_env.get_template('_macros.html').module
        return {
            'icon': macros.icon,
            'avatar': macros.avatar,
            'csrf': macros.csrf,
            'current_user': g.get('user'),
            'can_write_repo': lambda repo: can_write(repo, uid),
            'is_admin_repo': lambda repo: is_admin(repo, uid),
            'role_in': lambda repo: member_role(repo, uid),
        }


def register_error_handlers(app):
    def handler(code, title, message):
        def render(_error):
            if request.path.startswith('/api/'):
                return jsonify({'error': title}), code
            return render_template('error.html', code=code, title=title, message=message), code
        return render

    app.register_error_handler(400, handler(400, 'Bad request', 'The request could not be understood.'))
    app.register_error_handler(403, handler(403, 'Forbidden', 'You do not have permission to do that.'))
    app.register_error_handler(404, handler(404, 'Not found',
                                            'This page does not exist, or you do not have access to it.'))
    app.register_error_handler(413, handler(413, 'Too large', 'That upload is too large.'))
    app.register_error_handler(500, handler(500, 'Server error', 'Something went wrong on our side.'))

    from flask_wtf.csrf import CSRFError

    @app.errorhandler(CSRFError)
    def _csrf(_error):
        return render_template('error.html', code=400, title='Form expired',
                               message='Your session form token expired. Go back, reload and try again.'), 400
