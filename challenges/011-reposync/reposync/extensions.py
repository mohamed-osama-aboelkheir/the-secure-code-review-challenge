"""Process-wide singletons, bound to the app in create_app()."""
from werkzeug.local import LocalProxy

_registry = {}


def bind(**services):
    _registry.update(services)


def _get(name):
    return LocalProxy(lambda: _registry[name])


users = _get('users')
repos = _get('repos')
pulls = _get('pulls')
comments = _get('comments')
git = _get('git')
