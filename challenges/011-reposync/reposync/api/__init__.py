from flask import Blueprint

api = Blueprint('api', __name__, url_prefix='/api')

from . import auth, repos, pulls  # noqa: E402,F401
