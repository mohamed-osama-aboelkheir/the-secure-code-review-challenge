import re

REF_PATTERN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]*$')
SHA_PATTERN = re.compile(r'^[0-9a-f]{7,40}$')
PATH_SEGMENT = re.compile(r'^[A-Za-z0-9._@+ -]+$')


def is_valid_ref(name):
    return (
        isinstance(name, str)
        and len(name) <= 255
        and bool(REF_PATTERN.match(name))
        and '..' not in name
        and '//' not in name
        and not name.endswith(('/', '.', '.lock'))
    )


def is_sha(value):
    return isinstance(value, str) and bool(SHA_PATTERN.match(value))


def is_valid_path(path):
    """A repository-relative file path as typed into the web editor."""
    if not isinstance(path, str) or not path or len(path) > 512:
        return False
    parts = path.split('/')
    for part in parts:
        if part in ('', '.', '..') or part.lower() == '.git':
            return False
        if not PATH_SEGMENT.match(part):
            return False
    return True
