from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId


def now():
    return datetime.now(timezone.utc)


def to_object_id(value):
    if not isinstance(value, str):
        return None
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        return None


def serialize(doc):
    if doc is None:
        return None
    result = dict(doc)
    result['id'] = str(result.pop('_id'))
    return result
