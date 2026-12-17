from datetime import date

import pytest
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from apps.core import roles
from apps.core.models import AuditLog
from apps.directory.models import ImportBatch, Service, Vessel, Voyage

from .factories import add_company_sheet, dt, vessel, voyage, workbook_bytes

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("_no_mfa")]


@pytest.fixture
def _no_mfa(settings):
    settings.PRIMENAV_REQUIRE_MFA = False


def login(client, role):
    u = User.objects.create_user(role.lower(), password="x-test-pass-123")
    u.groups.add(Group.objects.get(name=role))
    client.force_login(u)
    return u


@pytest.mark.parametrize("url", ["/directory/", "/directory/fleet/", "/directory/import/"])
def test_anonymous_redirected(client, url):
    r = client.get(url)
    assert r.status_code == 302 and "/accounts/login/" in r.url


@pytest.mark.parametrize("role", [roles.OPERATIONS, roles.ACCOUNTING, roles.ADMIN])
def test_every_role_can_read(client, role):
    v = voyage()
    login(client, role)
    assert client.get("/directory/?month=2026-11").status_code == 200
    assert client.get(f"/directory/companies/{v.company_id}/month/?month=2026-11").status_code == 200
    assert client.get("/directory/fleet/").status_code == 200
    assert client.get(f"/directory/vessels/{v.vessel_id}/").status_code == 200
    r = client.get("/directory/export/?month=2026-11")
    assert r.status_code == 200 and r["Content-Type"].startswith("application/vnd.openxmlformats")


def test_accounting_cannot_edit_or_import(client):
    v = voyage()
    login(client, roles.ACCOUNTING)
    assert client.get(f"/directory/voyages/{v.pk}/edit/").status_code == 403
    assert client.post(f"/directory/voyages/{v.pk}/delete/").status_code == 403
    assert client.get("/directory/import/").status_code == 403
    assert client.get("/directory/vessels/new/").status_code == 403


def _voyage_post(v, **over):
    data = {
        "month": "2026-11",
        "service": Service.objects.get(code="RM").pk,
        "vessel": v.pk,
        "reference": "RM-20260000077",
        "departure": "PIRAEUS",
        "arrival": "GENOA",
        "sosp": "2026-11-04T09:30",
        "eosp": "",
        "steaming_days": "",
        "remarks": "",
        "general_note": "",
    }
    data.update(over)
    return data


def test_operations_create_edit_delete_voyage_with_audit(client):
    v = vessel()
    login(client, roles.OPERATIONS)
    r = client.post(f"/directory/companies/{v.company_id}/voyages/new/", _voyage_post(v))
    assert r.status_code == 302
    voy = Voyage.objects.get(reference="RM-20260000077")
    assert voy.sosp == dt(2026, 11, 4, 9, 30) and voy.eosp is None

    r = client.get(f"/directory/voyages/{voy.pk}/edit/?month=2026-11", HTTP_HX_REQUEST="true")
    assert r.status_code == 200 and "hx-post" in r.content.decode()
    r = client.post(
        f"/directory/voyages/{voy.pk}/edit/",
        _voyage_post(v, eosp="2026-11-12T18:00", steaming_days="8.35"),
        HTTP_HX_REQUEST="true",
    )
    assert r.status_code == 200
    voy.refresh_from_db()
    assert voy.eosp == dt(2026, 11, 12, 18)

    r = client.post(f"/directory/voyages/{voy.pk}/delete/", HTTP_HX_REQUEST="true")
    assert r.status_code == 200 and r.content == b""
    assert not Voyage.objects.filter(pk=voy.pk).exists()
    actions = set(AuditLog.objects.filter(entity="directory.voyage").values_list("action", flat=True))
    assert {"create", "update", "delete"} <= actions


def test_invalid_voyage_is_rejected_with_400(client):
    v = vessel()
    login(client, roles.OPERATIONS)
    r = client.post(
        f"/directory/companies/{v.company_id}/voyages/new/",
        _voyage_post(v, eosp="2026-11-01T00:00"),
    )
    assert r.status_code == 400
    assert not Voyage.objects.exists()


def test_vessel_with_voyages_cannot_be_deleted(client):
    v = voyage()
    login(client, roles.OPERATIONS)
    r = client.post(f"/directory/vessels/{v.vessel_id}/delete/")
    assert r.status_code == 302
    assert Vessel.objects.filter(pk=v.vessel_id).exists()


@override_settings(PRIMENAV_REQUIRE_MFA=False)
def test_import_upload_preview_apply(client):
    def build(wb):
        add_company_sheet(
            wb,
            "ALPHA",
            "Alpha Test",
            [("RM", "TEST STAR", "RM-20260000001", "A", "B", dt(2026, 11, 2), None, None, "")],
        )

    login(client, roles.OPERATIONS)
    upload = SimpleUploadedFile("test.xlsx", workbook_bytes(build).read())
    r = client.post("/directory/import/", {"workbook": upload, "month": "2026-11"})
    assert r.status_code == 302
    batch = ImportBatch.objects.get()
    assert batch.status == ImportBatch.Status.PREVIEW and batch.month == date(2026, 11, 1)
    assert not Voyage.objects.exists()  # preview writes nothing
    assert client.get(f"/directory/import/{batch.pk}/").status_code == 200

    r = client.post(f"/directory/import/{batch.pk}/apply/", {"action": "apply"})
    assert r.status_code == 302
    batch.refresh_from_db()
    assert batch.status == ImportBatch.Status.APPLIED and batch.summary["voyages_created"] == 1
    assert Voyage.objects.count() == 1
    assert AuditLog.objects.filter(action="import").exists()
    # A processed batch cannot be applied twice.
    assert client.post(f"/directory/import/{batch.pk}/apply/", {"action": "apply"}).status_code == 400


def test_import_rejects_non_excel(client):
    login(client, roles.OPERATIONS)
    upload = SimpleUploadedFile("notes.txt", b"hello")
    r = client.post("/directory/import/", {"workbook": upload, "month": "2026-11"})
    assert r.status_code == 200
    assert not ImportBatch.objects.exists()
