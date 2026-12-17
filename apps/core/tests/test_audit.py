import pytest
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction

from apps.core import audit
from apps.core.models import AuditLog

pytestmark = pytest.mark.django_db


def test_user_create_update_delete_are_audited():
    token = audit.set_context(audit.AuditContext("USER", "tester", "req-1", "10.0.0.1"))
    try:
        u = User.objects.create_user("alice", password="x" * 14)
        u.first_name = "Alice"
        u.save()
        pk = u.pk
        u.delete()
    finally:
        audit.reset_context(token)

    rows = list(AuditLog.objects.filter(entity="auth.user", entity_id=str(pk)).order_by("id"))
    assert [r.action for r in rows] == ["create", "update", "delete"]
    assert all(r.actor_id == "tester" and r.ip == "10.0.0.1" for r in rows)
    assert rows[1].before["first_name"] == "" and rows[1].after["first_name"] == "Alice"
    # Password hash never stored in the audit trail
    assert rows[0].after["password"] == "***"


def test_unchanged_save_is_not_logged():
    u = User.objects.create_user("bob")
    n = AuditLog.objects.count()
    u.save()
    assert AuditLog.objects.count() == n


def test_group_membership_change_is_audited():
    u = User.objects.create_user("carol")
    g = Group.objects.get(name="OPERATIONS")
    u.groups.add(g)
    row = AuditLog.objects.filter(action="m2m_add", entity="auth.user", entity_id=str(u.pk)).get()
    assert row.after == {"relation": "auth.group", "ids": [g.pk]}


def test_model_refuses_update_and_delete():
    row = audit.record("test")
    with pytest.raises(RuntimeError):
        row.save()
    with pytest.raises(RuntimeError):
        row.delete()


@pytest.mark.parametrize(
    "sql", ["UPDATE core_auditlog SET action = 'x'", "DELETE FROM core_auditlog", "TRUNCATE core_auditlog"]
)
def test_database_refuses_changes(sql):
    audit.record("test")
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
        cur.execute(sql)


def test_hash_chain_verifies_and_detects_tampering():
    for i in range(3):
        audit.record("test", entity_id=i)
    ok, bad = audit.verify_chain()
    assert ok and bad is None
    call_command("verify_audit_chain")

    # Simulate tampering by bypassing the trigger (superuser-only in production).
    with connection.cursor() as cur:
        cur.execute("ALTER TABLE core_auditlog DISABLE TRIGGER core_auditlog_no_update_delete")
        cur.execute("UPDATE core_auditlog SET action = 'tampered' WHERE id = (SELECT min(id) FROM core_auditlog)")
        cur.execute("ALTER TABLE core_auditlog ENABLE TRIGGER core_auditlog_no_update_delete")
    ok, bad = audit.verify_chain()
    assert not ok and bad == AuditLog.objects.order_by("id").first().id


def test_failed_login_is_audited(client):
    client.post("/accounts/login/", {"username": "nobody", "password": "wrong"})
    row = AuditLog.objects.filter(action="login_failed").get()
    assert row.after == {"username": "nobody"}
    assert row.actor_type == "ANONYMOUS"
