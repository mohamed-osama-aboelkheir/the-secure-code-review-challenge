from pymongo.errors import DuplicateKeyError

from . import now, serialize, to_object_id


class UserStore:
    def __init__(self, db):
        self.col = db['users']

    def find_by_id(self, user_id):
        oid = to_object_id(user_id)
        if oid is None:
            return None
        return serialize(self.col.find_one({'_id': oid}))

    def find_by_username(self, username):
        if not isinstance(username, str):
            return None
        return serialize(self.col.find_one({'username_lower': username.lower()}))

    def find_many(self, user_ids):
        oids = [o for o in (to_object_id(u) for u in user_ids) if o is not None]
        docs = self.col.find({'_id': {'$in': oids}}, {'password_hash': 0})
        return {str(d['_id']): serialize(d) for d in docs}

    def create(self, username, password_hash):
        try:
            result = self.col.insert_one({
                'username': username,
                'username_lower': username.lower(),
                'password_hash': password_hash,
                'full_name': '',
                'bio': '',
                'created_at': now(),
            })
        except DuplicateKeyError:
            return None
        return str(result.inserted_id)

    def update_profile(self, user_id, full_name, bio):
        oid = to_object_id(user_id)
        if oid is None:
            return False
        self.col.update_one({'_id': oid}, {'$set': {'full_name': full_name, 'bio': bio}})
        return True

    def set_password(self, user_id, password_hash):
        oid = to_object_id(user_id)
        if oid is None:
            return False
        self.col.update_one({'_id': oid}, {'$set': {'password_hash': password_hash}})
        return True
