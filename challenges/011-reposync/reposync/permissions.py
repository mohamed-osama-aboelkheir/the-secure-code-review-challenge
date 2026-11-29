ROLES = ('read', 'write', 'admin')
COLLABORATOR_ROLES = ('read', 'write')


def member_role(repo, user_id):
    if not user_id:
        return None
    for m in repo.get('members', []):
        if m['user_id'] == user_id:
            return m['role']
    return None


def is_member(repo, user_id):
    return member_role(repo, user_id) is not None


def can_view(repo, user_id):
    return repo.get('visibility') == 'public' or is_member(repo, user_id)


def can_write(repo, user_id):
    return member_role(repo, user_id) in ('write', 'admin')


def is_admin(repo, user_id):
    return member_role(repo, user_id) == 'admin'


def is_owner(repo, user_id):
    return bool(user_id) and repo.get('owner_id') == user_id
