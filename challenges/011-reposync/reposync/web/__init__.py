from urllib.parse import urlparse


def safe_next(target, fallback='/'):
    """Only allow redirects back to a path on this site."""
    if not isinstance(target, str) or not target.startswith('/') or target.startswith('//') \
            or '\\' in target:
        return fallback
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc:
        return fallback
    return target
