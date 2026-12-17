from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Count, ProtectedError, Q
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from . import checks
from .excel_export import build_month_workbook
from .excel_import import apply_import, parse_workbook
from .forms import CompanyForm, ImportForm, MonthlyNoteForm, VesselForm, VoyageForm
from .models import Company, ImportBatch, MonthlyNote, Service, Vessel, Voyage


# ---------------------------------------------------------------- helpers
def _parse_month(value: str | None) -> date:
    if value:
        try:
            return datetime.strptime(value, "%Y-%m").date()
        except ValueError:
            pass
    today = timezone.now().date()
    return today.replace(day=1)


def _shift(month: date, delta: int) -> date:
    idx = month.year * 12 + month.month - 1 + delta
    return date(idx // 12, idx % 12 + 1, 1)


def _month_ctx(month: date) -> dict:
    return {"month": month, "prev_month": _shift(month, -1), "next_month": _shift(month, 1)}


def _with_warnings(voyages):
    voyages = list(voyages)
    warnings = checks.check_voyages(voyages)
    for v in voyages:
        v.warnings = warnings.get(v.id, [])
    return voyages


def _can_edit(user) -> bool:
    return user.has_perm("directory.change_voyage")


# ---------------------------------------------------------------- month views
@login_required
@permission_required("directory.view_voyage", raise_exception=True)
def month_all(request):
    month = _parse_month(request.GET.get("month"))
    qs = Voyage.objects.active_in_month(month).select_related("company", "vessel", "vessel__company", "service")
    company_id = request.GET.get("company") or ""
    service = request.GET.get("service") or ""
    q = (request.GET.get("q") or "").strip()
    only_open = request.GET.get("open") == "1"
    only_warn = request.GET.get("warn") == "1"
    if company_id.isdigit():
        qs = qs.filter(company_id=int(company_id))
    if service:
        qs = qs.filter(service__code=service)
    if q:
        qs = qs.filter(Q(vessel__name__icontains=q) | Q(reference__icontains=q) | Q(remarks__icontains=q))
    if only_open:
        qs = qs.filter(eosp__isnull=True)
    voyages = _with_warnings(qs.order_by("company__short_name", "sosp", "id"))
    if only_warn:
        voyages = [v for v in voyages if v.warnings]
    groups: dict = {}
    for v in voyages:
        groups.setdefault(v.company, []).append(v)
    ctx = {
        **_month_ctx(month),
        "groups": groups,
        "total": len(voyages),
        "companies": Company.objects.filter(is_active=True),
        "services": Service.objects.all(),
        "f": {"company": company_id, "service": service, "q": q, "open": only_open, "warn": only_warn},
    }
    return render(request, "directory/month_all.html", ctx)


@login_required
@permission_required("directory.view_voyage", raise_exception=True)
def company_month(request, pk):
    company = get_object_or_404(Company, pk=pk)
    return _render_company_month(request, company, _parse_month(request.GET.get("month")))


def _render_company_month(request, company, month, form=None, status=200):
    voyages = _with_warnings(
        Voyage.objects.active_in_month(month)
        .filter(company=company)
        .select_related("vessel", "vessel__company", "service")
        .order_by("sosp", "id")
    )
    notes = MonthlyNote.objects.filter(company=company, month=month).select_related("vessel", "service")
    can_edit = _can_edit(request.user)
    if form is None and request.user.has_perm("directory.add_voyage"):
        form = VoyageForm(company=company)
    ctx = {
        **_month_ctx(month),
        "company": company,
        "voyages": voyages,
        "notes": notes,
        "can_edit": can_edit,
        "form": form,
        "note_form": MonthlyNoteForm(company=company) if request.user.has_perm("directory.add_monthlynote") else None,
    }
    return render(request, "directory/company_month.html", ctx, status=status)


# ---------------------------------------------------------------- voyage inline editing (HTMX)
def _row(request, voyage, month):
    voyage = _with_warnings([voyage])[0]
    return render(
        request,
        "directory/_voyage_row.html",
        {"v": voyage, "can_edit": _can_edit(request.user), "month": month},
    )


@login_required
@permission_required("directory.add_voyage", raise_exception=True)
@require_POST
def voyage_create(request, pk):
    company = get_object_or_404(Company, pk=pk)
    month = _parse_month(request.POST.get("month"))
    form = VoyageForm(request.POST, company=company)
    if not form.is_valid():
        return _render_company_month(request, company, month, form=form, status=400)
    voyage = form.save()
    messages.success(request, _("Voyage %(ref)s saved.") % {"ref": voyage.reference})
    return redirect(f"{reverse('directory:company_month', args=[company.pk])}?month={month:%Y-%m}#new")


@login_required
@permission_required("directory.view_voyage", raise_exception=True)
def voyage_row(request, pk):
    voyage = get_object_or_404(Voyage.objects.select_related("vessel", "service", "company"), pk=pk)
    return _row(request, voyage, _parse_month(request.GET.get("month")))


@login_required
@permission_required("directory.change_voyage", raise_exception=True)
@require_http_methods(["GET", "POST"])
def voyage_edit(request, pk):
    voyage = get_object_or_404(Voyage.objects.select_related("vessel", "service", "company"), pk=pk)
    month = _parse_month(request.GET.get("month") or request.POST.get("month"))
    if request.method == "POST":
        form = VoyageForm(request.POST, instance=voyage)
        if form.is_valid():
            voyage = form.save()
            return _row(request, voyage, month)
    else:
        form = VoyageForm(instance=voyage)
    return render(request, "directory/_voyage_edit_row.html", {"v": voyage, "form": form, "month": month})


@login_required
@permission_required("directory.delete_voyage", raise_exception=True)
@require_POST
def voyage_delete(request, pk):
    voyage = get_object_or_404(Voyage, pk=pk)
    voyage.delete()
    if request.headers.get("HX-Request"):
        return HttpResponse("")
    return redirect("directory:month_all")


# ---------------------------------------------------------------- monthly notes
@login_required
@permission_required("directory.add_monthlynote", raise_exception=True)
@require_POST
def note_create(request, pk):
    company = get_object_or_404(Company, pk=pk)
    month = _parse_month(request.POST.get("month"))
    form = MonthlyNoteForm(request.POST, company=company)
    if form.is_valid():
        note = form.save(commit=False)
        note.company = company
        note.month = month
        note.save()
    else:
        messages.error(request, _("The note was not saved: text is required."))
    return redirect(f"{reverse('directory:company_month', args=[company.pk])}?month={month:%Y-%m}#notes")


@login_required
@permission_required("directory.delete_monthlynote", raise_exception=True)
@require_POST
def note_delete(request, pk):
    note = get_object_or_404(MonthlyNote, pk=pk)
    company, month = note.company, note.month
    note.delete()
    return redirect(f"{reverse('directory:company_month', args=[company.pk])}?month={month:%Y-%m}#notes")


# ---------------------------------------------------------------- fleet, companies, vessels
@login_required
@permission_required("directory.view_company", raise_exception=True)
def fleet(request):
    show_inactive = request.GET.get("all") == "1"
    companies = Company.objects.annotate(
        active_vessels=Count("vessels", filter=Q(vessels__status=Vessel.Status.ACTIVE), distinct=True),
        open_voyages=Count("voyages", filter=Q(voyages__eosp__isnull=True), distinct=True),
    )
    if not show_inactive:
        companies = companies.filter(is_active=True)
    total = sum(c.active_vessels for c in companies)
    return render(
        request, "directory/fleet.html", {"companies": companies, "total": total, "show_inactive": show_inactive}
    )


@login_required
@permission_required("directory.view_company", raise_exception=True)
def company_detail(request, pk):
    company = get_object_or_404(Company, pk=pk)
    vessels = company.vessels.annotate(n_voyages=Count("voyages"))
    return render(
        request, "directory/company_detail.html", {"company": company, "vessels": vessels, "month": _parse_month(None)}
    )


@login_required
@require_http_methods(["GET", "POST"])
def company_edit(request, pk=None):
    company = get_object_or_404(Company, pk=pk) if pk else None
    perm = "directory.change_company" if company else "directory.add_company"
    if not request.user.has_perm(perm):
        return HttpResponse(status=403)
    form = CompanyForm(request.POST or None, instance=company)
    if request.method == "POST" and form.is_valid():
        company = form.save()
        messages.success(request, _("Saved."))
        return redirect(company)
    return render(request, "directory/form.html", {"form": form, "title": company or _("New company")})


@login_required
@permission_required("directory.view_vessel", raise_exception=True)
def vessel_detail(request, pk):
    vessel = get_object_or_404(Vessel.objects.select_related("company"), pk=pk)
    voyages = _with_warnings(vessel.voyages.select_related("service", "company", "vessel__company").order_by("-sosp"))
    notes = vessel.monthly_notes.select_related("company").order_by("-month")
    return render(
        request,
        "directory/vessel_detail.html",
        {"vessel": vessel, "voyages": voyages, "notes": notes, "can_edit": _can_edit(request.user)},
    )


@login_required
@require_http_methods(["GET", "POST"])
def vessel_edit(request, pk=None):
    vessel = get_object_or_404(Vessel, pk=pk) if pk else None
    perm = "directory.change_vessel" if vessel else "directory.add_vessel"
    if not request.user.has_perm(perm):
        return HttpResponse(status=403)
    initial = {}
    if vessel is None and request.GET.get("company", "").isdigit():
        initial["company"] = int(request.GET["company"])
    form = VesselForm(request.POST or None, instance=vessel, initial=initial)
    if request.method == "POST" and form.is_valid():
        vessel = form.save()
        messages.success(request, _("Saved."))
        return redirect(vessel)
    return render(request, "directory/form.html", {"form": form, "title": vessel or _("New vessel")})


@login_required
@permission_required("directory.delete_vessel", raise_exception=True)
@require_POST
def vessel_delete(request, pk):
    vessel = get_object_or_404(Vessel, pk=pk)
    company = vessel.company
    try:
        vessel.delete()
        messages.success(request, _("Vessel deleted."))
    except ProtectedError:
        messages.error(
            request, _("This vessel has voyages and cannot be deleted. Mark it as sold or inactive instead.")
        )
        return redirect(vessel)
    return redirect(company)


# ---------------------------------------------------------------- export / import
@login_required
@permission_required("directory.export_workbook", raise_exception=True)
def export_month(request):
    month = _parse_month(request.GET.get("month"))
    companies = None
    if request.GET.get("company", "").isdigit():
        companies = Company.objects.filter(pk=int(request.GET["company"]))
    data = build_month_workbook(month, companies)
    from apps.core import audit

    audit.record("export", entity="directory.month", entity_id=f"{month:%Y-%m}")
    resp = HttpResponse(data, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="Operation Directory - {month:%Y-%m}.xlsx"'
    return resp


@login_required
@permission_required("directory.import_workbook", raise_exception=True)
@require_http_methods(["GET", "POST"])
def import_upload(request):
    form = ImportForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        f = form.cleaned_data["workbook"]
        digest = hashlib.sha256()
        for chunk in f.chunks():
            digest.update(chunk)
        f.seek(0)
        try:
            result = parse_workbook(f)
        except Exception:  # noqa: BLE001 - any unreadable file
            messages.error(request, _("The file could not be read as an Excel workbook."))
            return render(request, "directory/import_upload.html", {"form": form, "batches": _recent_batches()})
        batch = ImportBatch.objects.create(
            file_name=f.name[:255],
            sha256=digest.hexdigest(),
            month=form.cleaned_data["month"],
            parsed=result.to_json(),
            uploaded_by=request.user,
        )
        return redirect("directory:import_preview", pk=batch.pk)
    if request.method == "GET":
        form = ImportForm(initial={"month": _parse_month(None)})
    return render(request, "directory/import_upload.html", {"form": form, "batches": _recent_batches()})


def _recent_batches():
    return ImportBatch.objects.select_related("uploaded_by")[:10]


@login_required
@permission_required("directory.import_workbook", raise_exception=True)
def import_preview(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk)
    sheets = batch.parsed["sheets"]
    issues = batch.parsed["issues"]
    stats = {
        "sheets": len(sheets),
        "voyages": sum(len(s["voyages"]) for s in sheets),
        "open": sum(1 for s in sheets for v in s["voyages"] if not v["eosp"]),
        "placeholders": sum(len(s["placeholders"]) for s in sheets),
        "notes": sum(len(s["notes"]) for s in sheets)
        + sum(1 for s in sheets for v in s["voyages"] if v["general_note"]),
        "errors": sum(1 for i in issues if i["level"] == "ERROR"),
        "warnings": sum(1 for i in issues if i["level"] == "WARNING"),
    }
    duplicate = (
        ImportBatch.objects.filter(sha256=batch.sha256, status=ImportBatch.Status.APPLIED).exclude(pk=batch.pk).first()
    )
    return render(
        request,
        "directory/import_preview.html",
        {"batch": batch, "sheets": sheets, "issues": issues, "stats": stats, "duplicate": duplicate},
    )


@login_required
@permission_required("directory.import_workbook", raise_exception=True)
@require_POST
def import_apply(request, pk):
    batch = get_object_or_404(ImportBatch.objects.select_for_update(), pk=pk)
    if batch.status != ImportBatch.Status.PREVIEW:
        return HttpResponseBadRequest("This import was already processed.")
    if request.POST.get("action") == "discard":
        batch.status = ImportBatch.Status.DISCARDED
        batch.save(update_fields=["status"])
        messages.info(request, _("Import discarded."))
        return redirect("directory:import_upload")
    summary = apply_import(batch.parsed, batch.month)
    batch.status = ImportBatch.Status.APPLIED
    batch.applied_at = datetime.now(UTC)
    batch.summary = summary.__dict__
    batch.save(update_fields=["status", "applied_at", "summary"])
    from apps.core import audit

    audit.record("import", entity="directory.importbatch", entity_id=batch.pk, after=batch.summary)
    messages.success(request, _("Import completed."))
    return redirect("directory:import_result", pk=batch.pk)


@login_required
@permission_required("directory.import_workbook", raise_exception=True)
def import_result(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk)
    return render(request, "directory/import_result.html", {"batch": batch, "s": batch.summary or {}})
