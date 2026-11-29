from pymongo import MongoClient, ASCENDING

_client = None


def init_db(app):
    global _client
    _client = MongoClient(app.config['MONGO_URI'])
    db = _client[app.config['MONGO_DB']]

    db.users.create_index([('username_lower', ASCENDING)], unique=True)
    db.repos.create_index([('owner_id', ASCENDING), ('name_lower', ASCENDING)], unique=True)
    db.repos.create_index([('members.user_id', ASCENDING)])
    db.pull_requests.create_index([('repo_id', ASCENDING), ('number', ASCENDING)], unique=True)
    db.comments.create_index([('repo_id', ASCENDING), ('number', ASCENDING), ('created_at', ASCENDING)])
    db.counters.create_index([('repo_id', ASCENDING)], unique=True)
    return db
