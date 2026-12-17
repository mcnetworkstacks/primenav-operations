import pytest
from django.contrib.auth.models import Group, User
from django.test import override_settings
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.core import roles
from apps.core.models import AuditLog

pytestmark = pytest.mark.django_db
PASSWORD = "correct-horse-battery"


def make_user(name="dana", *groups):
    u = User.objects.create_user(name, password=PASSWORD)
    for g in groups:
        u.groups.add(Group.objects.get(name=g))
    return u


def current_token(device):
    t = TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift)
    return f"{t.token():06d}"


def test_roles_exist_with_expected_permissions():
    assert set(Group.objects.values_list("name", flat=True)) >= set(roles.ALL_ROLES)
    admin_perms = set(Group.objects.get(name=roles.ADMIN).permissions.values_list("codename", flat=True))
    assert "view_audit_trail" in admin_perms
    accounting = set(Group.objects.get(name=roles.ACCOUNTING).permissions.values_list("codename", flat=True))
    assert "export_workbook" in accounting
    assert not {p for p in accounting if p.startswith(("add_", "change_", "delete_"))}


def test_every_configured_role_permission_exists():
    from django.contrib.auth.models import Permission

    for role, perms in roles.ROLE_PERMISSIONS.items():
        for perm in perms:
            app_label, codename = perm.split(".")
            assert Permission.objects.filter(content_type__app_label=app_label, codename=codename).exists(), (
                role,
                perm,
            )
        group_count = Group.objects.get(name=role).permissions.count()
        assert group_count == len(set(perms)), role


def test_anonymous_redirected_to_login(client):
    r = client.get("/")
    assert r.status_code == 302 and r.url.startswith("/accounts/login/")


def test_mfa_setup_required_after_password_login(client):
    make_user()
    client.post("/accounts/login/", {"username": "dana", "password": PASSWORD})
    r = client.get("/")
    assert r.status_code == 302 and r.url.startswith("/accounts/mfa/setup/")


def test_mfa_enrolment_then_access(client):
    u = make_user()
    client.post("/accounts/login/", {"username": "dana", "password": PASSWORD})
    assert client.get("/accounts/mfa/setup/").status_code == 200
    device = TOTPDevice.objects.get(user=u)
    r = client.post("/accounts/mfa/setup/", {"token": current_token(device)})
    assert r.status_code == 302
    assert client.get("/").status_code == 200
    assert AuditLog.objects.filter(action="mfa_enrolled").exists()


def test_wrong_mfa_code_rejected(client):
    u = make_user()
    TOTPDevice.objects.create(user=u, name="default", confirmed=True)
    client.post("/accounts/login/", {"username": "dana", "password": PASSWORD})
    r = client.post("/accounts/mfa/verify/", {"token": "000000"})
    assert r.status_code == 200
    assert client.get("/").status_code == 302
    assert AuditLog.objects.filter(action="mfa_failed").exists()


def test_open_redirect_blocked(client):
    u = make_user()
    device = TOTPDevice.objects.create(user=u, name="default", confirmed=True)
    client.post("/accounts/login/", {"username": "dana", "password": PASSWORD})
    r = client.post("/accounts/mfa/verify/?next=https://evil.example/", {"token": current_token(device)})
    assert r.status_code == 302 and r.url == "/"


@override_settings(PRIMENAV_REQUIRE_MFA=False)
@pytest.mark.parametrize("role,status", [(roles.ADMIN, 200), (roles.USER, 403), (roles.ACCOUNTING, 403)])
def test_audit_log_page_by_role(client, role, status):
    make_user("erin", role)
    client.login(username="erin", password=PASSWORD)
    assert client.get("/audit/").status_code == status


def test_healthz(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


@override_settings(PRIMENAV_REQUIRE_MFA=False)
def test_language_switch(client):
    make_user()
    client.login(username="dana", password=PASSWORD)
    assert "Αρχική" in client.get("/").content.decode()
    client.post("/i18n/setlang/", {"language": "en", "next": "/"})
    page = client.get("/").content.decode()
    assert '<html lang="en">' in page and "Home" in page


def test_logout_requires_post(client):
    make_user()
    client.login(username="dana", password=PASSWORD)
    assert client.get("/accounts/logout/").status_code == 405


def test_old_operations_group_renamed_to_user_keeping_members():
    from apps.core.permissions_sync import sync_roles

    user_group = Group.objects.get(name=roles.USER)
    user_group.name = "OPERATIONS"
    user_group.save()
    u = make_user("ops")
    u.groups.add(user_group)
    sync_roles()
    assert not Group.objects.filter(name="OPERATIONS").exists()
    assert u.groups.filter(name=roles.USER).exists()
    assert u.has_perm("directory.change_voyage")
