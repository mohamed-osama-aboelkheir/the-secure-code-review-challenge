import re

from pymongo import DESCENDING
from pymongo.errors import DuplicateKeyError

from . import now, serialize, to_object_id


class RepoStore:
    def __init__(self, db):
        self.col = db['repos']

    def find_by_id(self, repo_id):
        oid = to_object_id(repo_id)
        if oid is None:
            return None
        return serialize(self.col.find_one({'_id': oid}))

    def find_by_owner_and_name(self, owner_id, name):
        if not isinstance(name, str):
            return None
        return serialize(self.col.find_one({'owner_id': owner_id, 'name_lower': name.lower()}))

    def find_all_for_member(self, user_id):
        docs = self.col.find({'members.user_id': user_id}).sort('updated_at', DESCENDING)
        return [serialize(d) for d in docs]

    def find_owned_by(self, owner_id):
        docs = self.col.find({'owner_id': owner_id}).sort('updated_at', DESCENDING)
        return [serialize(d) for d in docs]

    def find_public(self, query=None, limit=50):
        criteria = {'visibility': 'public'}
        if query:
            criteria['name_lower'] = {'$regex': '^' + re.escape(query.lower())}
        docs = self.col.find(criteria).sort('updated_at', DESCENDING).limit(limit)
        return [serialize(d) for d in docs]

    def find_starred_by(self, user_id):
        docs = self.col.find({'stars': user_id}).sort('updated_at', DESCENDING)
        return [serialize(d) for d in docs]

    def create(self, owner, name, description, visibility):
        try:
            result = self.col.insert_one({
                'name': name,
                'name_lower': name.lower(),
                'owner_id': owner['id'],
                'owner_username': owner['username'],
                'description': description,
                'visibility': visibility,
                'default_branch': 'main',
                'members': [{'user_id': owner['id'], 'role': 'admin'}],
                'stars': [],
                'created_at': now(),
                'updated_at': now(),
            })
        except DuplicateKeyError:
            return None
        return str(result.inserted_id)

    def update(self, repo_id, fields):
        oid = to_object_id(repo_id)
        if oid is None:
            return False
        if 'name' in fields:
            fields = dict(fields, name_lower=fields['name'].lower())
        try:
            result = self.col.update_one({'_id': oid}, {'$set': fields})
        except DuplicateKeyError:
            return False
        return result.matched_count > 0

    def touch(self, repo_id):
        oid = to_object_id(repo_id)
        if oid is not None:
            self.col.update_one({'_id': oid}, {'$set': {'updated_at': now()}})

    def add_member(self, repo_id, user_id, role):
        oid = to_object_id(repo_id)
        if oid is None:
            return False
        result = self.col.update_one(
            {'_id': oid, 'members.user_id': {'$ne': user_id}},
            {'$push': {'members': {'user_id': user_id, 'role': role}}},
        )
        return result.modified_count > 0

    def set_member_role(self, repo_id, user_id, role):
        oid = to_object_id(repo_id)
        if oid is None:
            return False
        result = self.col.update_one(
            {'_id': oid, 'members.user_id': user_id},
            {'$set': {'members.$.role': role}},
        )
        return result.matched_count > 0

    def remove_member(self, repo_id, user_id):
        oid = to_object_id(repo_id)
        if oid is None:
            return False
        result = self.col.update_one({'_id': oid}, {'$pull': {'members': {'user_id': user_id}}})
        return result.modified_count > 0

    def star(self, repo_id, user_id):
        oid = to_object_id(repo_id)
        if oid is not None:
            self.col.update_one({'_id': oid}, {'$addToSet': {'stars': user_id}})

    def unstar(self, repo_id, user_id):
        oid = to_object_id(repo_id)
        if oid is not None:
            self.col.update_one({'_id': oid}, {'$pull': {'stars': user_id}})

    def delete(self, repo_id):
        oid = to_object_id(repo_id)
        if oid is not None:
            self.col.delete_one({'_id': oid})

