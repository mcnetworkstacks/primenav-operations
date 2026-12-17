from django.contrib.auth.models import Group, Permission

from .roles import ROLE_PERMISSIONS


def sync_roles(group_model=Group, permission_model=Permission):
    """Create role groups and set their permissions exactly as defined in roles.py."""
    for role, perms in ROLE_PERMISSIONS.items():
        group, _ = group_model.objects.get_or_create(name=role)
        wanted = []
        for perm in perms:
            app_label, codename = perm.split(".", 1)
            wanted.append(permission_model.objects.get(content_type__app_label=app_label, codename=codename))
        group.permissions.set(wanted)
