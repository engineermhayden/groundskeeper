from channels.db import database_sync_to_async


@database_sync_to_async
def active_member(user):
    return bool(user and user.is_authenticated and user.is_active
                and user.email_confirmed and user.has_active_organization)
