"""Application roles, implemented as Django groups.

Phase 1 roles:
- OPERATIONS: enters and edits companies, vessels and voyages.
- ACCOUNTING: reads and exports; cannot edit.
- ADMIN: manages users and reads the audit trail.

Groups and their permissions are synchronised after every `migrate`.
Superusers bypass groups and should be limited to NetworkStacks administrators.
"""

OPERATIONS = "OPERATIONS"
ACCOUNTING = "ACCOUNTING"
ADMIN = "ADMIN"

ALL_ROLES = (OPERATIONS, ACCOUNTING, ADMIN)

# Permissions (app_label.codename) each role gets. Extended in later steps.
_VIEW = [f"directory.view_{m}" for m in ("company", "service", "vessel", "voyage", "monthlynote")]
_EDIT = [
    f"directory.{action}_{m}"
    for m in ("company", "vessel", "voyage", "monthlynote")
    for action in ("add", "change", "delete")
]

ROLE_PERMISSIONS = {
    OPERATIONS: [
        *_VIEW,
        *_EDIT,
        "directory.import_workbook",
        "directory.export_workbook",
        "directory.view_importbatch",
    ],
    ACCOUNTING: [*_VIEW, "directory.export_workbook"],
    ADMIN: [
        *_VIEW,
        "directory.export_workbook",
        "directory.add_service",
        "directory.change_service",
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
