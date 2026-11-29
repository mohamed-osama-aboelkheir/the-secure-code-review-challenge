from pymongo import ASCENDING, DESCENDING, ReturnDocument

from . import now, serialize

STATES = ('open', 'closed', 'merged')


class PullRequestStore:
    def __init__(self, db):
        self.col = db['pull_requests']
        self.counters = db['counters']

    def _next_number(self, repo_id):
        doc = self.counters.find_one_and_update(
            {'repo_id': repo_id},
            {'$inc': {'pulls': 1}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return doc['pulls']

    def create(self, repo_id, author_id, title, body, head, base):
        number = self._next_number(repo_id)
        self.col.insert_one({
            'repo_id': repo_id,
            'number': number,
            'author_id': author_id,
            'title': title,
            'body': body,
            'head': head,
            'base': base,
            'state': 'open',
            'created_at': now(),
            'updated_at': now(),
        })
        return number

    def find_by_number(self, repo_id, number):
        try:
            n = int(number)
        except (TypeError, ValueError):
            return None
        return serialize(self.col.find_one({'repo_id': repo_id, 'number': n}))

    def find_all_for_repo(self, repo_id, state=None):
        criteria = {'repo_id': repo_id}
        if state in STATES:
            criteria['state'] = state
        docs = self.col.find(criteria).sort('number', DESCENDING)
        return [serialize(d) for d in docs]

    def count_by_state(self, repo_id):
        counts = {s: 0 for s in STATES}
        for row in self.col.aggregate([
            {'$match': {'repo_id': repo_id}},
            {'$group': {'_id': '$state', 'n': {'$sum': 1}}},
        ]):
            counts[row['_id']] = row['n']
        return counts

    def find_recent_for_repos(self, repo_ids, limit=10):
        docs = self.col.find({'repo_id': {'$in': repo_ids}}).sort('updated_at', DESCENDING).limit(limit)
        return [serialize(d) for d in docs]

    def find_open_by_author(self, author_id):
        docs = self.col.find({'author_id': author_id, 'state': 'open'}).sort('updated_at', DESCENDING)
        return [serialize(d) for d in docs]

    def set_state(self, repo_id, number, state, **extra):
        fields = {'state': state, 'updated_at': now()}
        fields.update(extra)
        self.col.update_one({'repo_id': repo_id, 'number': number}, {'$set': fields})

    def update_text(self, repo_id, number, title, body):
        self.col.update_one(
            {'repo_id': repo_id, 'number': number},
            {'$set': {'title': title, 'body': body, 'updated_at': now()}},
        )

    def delete_for_repo(self, repo_id):
        self.col.delete_many({'repo_id': repo_id})
        self.counters.delete_one({'repo_id': repo_id})


class CommentStore:
    def __init__(self, db):
        self.col = db['comments']

    def create(self, repo_id, number, author_id, body):
        self.col.insert_one({
            'repo_id': repo_id,
            'number': number,
            'author_id': author_id,
            'body': body,
            'created_at': now(),
        })

    def find_for_pull(self, repo_id, number):
        docs = self.col.find({'repo_id': repo_id, 'number': number}).sort('created_at', ASCENDING)
        return [serialize(d) for d in docs]

    def delete_for_repo(self, repo_id):
        self.col.delete_many({'repo_id': repo_id})
