from django.contrib.auth.models import Group, Permission

from .roles import RENAMED_ROLES, ROLE_PERMISSIONS


def sync_roles():
    """Create role groups and set their permissions exactly as defined in roles.py.

    Permissions that do not exist yet (app not migrated yet) are skipped; the sync runs
    after each app's migration, so the last run assigns everything. A test checks that
    every configured permission exists.
    """
    for old, new in RENAMED_ROLES.items():
        if not Group.objects.filter(name=new).exists():
            Group.objects.filter(name=old).update(name=new)
    for role, perms in ROLE_PERMISSIONS.items():
        group, _ = Group.objects.get_or_create(name=role)
        wanted = []
        for perm in perms:
            app_label, codename = perm.split(".", 1)
            wanted.extend(Permission.objects.filter(content_type__app_label=app_label, codename=codename))
        group.permissions.set(wanted)
