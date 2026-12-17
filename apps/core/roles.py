"""Application roles, implemented as Django groups.

Phase 1 roles:
- OPERATIONS: enters and edits companies, vessels and voyages.
- ACCOUNTING: reads and exports; cannot edit.
- ADMIN: manages users and reads the audit trail.

Model permissions for Phase 1 data are added to these groups when those models are
created (step 2). Superusers bypass groups and should be limited to NetworkStacks.
"""

OPERATIONS = "OPERATIONS"
ACCOUNTING = "ACCOUNTING"
ADMIN = "ADMIN"

ALL_ROLES = (OPERATIONS, ACCOUNTING, ADMIN)

# Permissions (app_label.codename) each role gets. Extended in later steps.
ROLE_PERMISSIONS = {
    OPERATIONS: [],
    ACCOUNTING: [],
    ADMIN: [
        "core.view_audit_trail",
        "auth.view_user",
        "auth.add_user",
        "auth.change_user",
        "auth.view_group",
    ],
}


def user_roles(user) -> set[str]:
    if not user.is_authenticated:
        return set()
    return set(user.groups.filter(name__in=ALL_ROLES).values_list("name", flat=True))


def has_role(user, role: str) -> bool:
    return user.is_superuser or role in user_roles(user)
