"""Operation Directory data: the same information the Excel workbook holds today."""

from __future__ import annotations

import calendar
import re
from datetime import UTC, date, datetime, timedelta

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

REFERENCE_RE = re.compile(r"^(RM|WR)-\d{11}(_[A-Z0-9]+)?$")


def validate_imo(value: str):
    """IMO number: 7 digits, last digit is a weighted checksum of the first six."""
    if not re.fullmatch(r"\d{7}", value or ""):
        raise ValidationError(_("The IMO number must have 7 digits."))
    total = sum(int(d) * w for d, w in zip(value[:6], range(7, 1, -1), strict=True))
    if total % 10 != int(value[6]):
        raise ValidationError(_("Invalid IMO number (check digit)."))


def month_bounds(month: date) -> tuple[datetime, datetime]:
    """[start, end) of a calendar month in UTC."""
    start = datetime(month.year, month.month, 1, tzinfo=UTC)
    days = calendar.monthrange(month.year, month.month)[1]
    return start, start + timedelta(days=days)


class Company(models.Model):
    short_name = models.CharField(_("short name"), max_length=60, help_text=_("Name used by staff, e.g. NEWPORT"))
    name = models.CharField(_("company name"), max_length=200, help_text=_("Full name as shown on the sheet"))
    is_active = models.BooleanField(_("active"), default=True)
    notes = models.TextField(_("notes"), blank=True)
    import_sheet_names = models.JSONField(
        _("Excel sheet names"), default=list, blank=True, help_text=_("Sheet names that import into this company")
    )

    class Meta:
        ordering = [Lower("short_name")]
        verbose_name = _("company")
        verbose_name_plural = _("companies")
        constraints = [models.UniqueConstraint(Lower("short_name"), name="company_short_name_ci_unique")]
        permissions = [
            ("import_workbook", "Can import the Excel Operation Directory"),
            ("export_workbook", "Can export the Operation Directory to Excel"),
        ]

    def __str__(self):
        return self.short_name

    def get_absolute_url(self):
        return reverse("directory:company_detail", args=[self.pk])


class Service(models.Model):
    code = models.CharField(_("code"), max_length=10, unique=True)
    name_en = models.CharField(_("name (English)"), max_length=100)
    name_el = models.CharField(_("name (Greek)"), max_length=100, blank=True)
    is_active = models.BooleanField(_("active"), default=True)

    class Meta:
        ordering = ["code"]
        verbose_name = _("service")
        verbose_name_plural = _("services")

    def __str__(self):
        return self.code


class Vessel(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", _("Active")
        SOLD = "SOLD", _("Sold")
        INACTIVE = "INACTIVE", _("Inactive")

    name = models.CharField(_("vessel name"), max_length=100)
    imo_number = models.CharField(_("IMO number"), max_length=7, blank=True, validators=[validate_imo])
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="vessels", verbose_name=_("company"))
    status = models.CharField(_("status"), max_length=10, choices=Status.choices, default=Status.ACTIVE)
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        ordering = [Lower("name")]
        verbose_name = _("vessel")
        verbose_name_plural = _("vessels")
        constraints = [
            models.UniqueConstraint(Lower("name"), "company", name="vessel_name_per_company_unique"),
            models.UniqueConstraint("imo_number", condition=~Q(imo_number=""), name="vessel_imo_unique_when_set"),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = " ".join(self.name.split()).upper()
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("directory:vessel_detail", args=[self.pk])


class VoyageQuerySet(models.QuerySet):
    def active_in_month(self, month: date):
        """Voyages with any activity in the month: started before its end, not ended before its start."""
        start, end = month_bounds(month)
        return self.filter(sosp__lt=end).filter(Q(eosp__isnull=True) | Q(eosp__gte=start))


class Voyage(models.Model):
    """One voyage, stored once even when it spans several months."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="voyages", verbose_name=_("company"))
    vessel = models.ForeignKey(Vessel, on_delete=models.PROTECT, related_name="voyages", verbose_name=_("vessel"))
    service = models.ForeignKey(Service, on_delete=models.PROTECT, related_name="voyages", verbose_name=_("service"))
    reference = models.CharField(_("reference number"), max_length=40, db_index=True)
    departure = models.CharField(_("departure"), max_length=100, blank=True)
    arrival = models.CharField(_("arrival"), max_length=100, blank=True)
    sosp = models.DateTimeField(_("SOSP (UTC)"))
    eosp = models.DateTimeField(
        _("EOSP (UTC)"), null=True, blank=True, help_text=_("Leave empty while the voyage is open")
    )
    steaming_days = models.DecimalField(
        _("steaming days"), max_digits=7, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    remarks = models.CharField(_("remarks"), max_length=500, blank=True)
    general_note = models.TextField(_("general note"), blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = VoyageQuerySet.as_manager()

    class Meta:
        ordering = ["sosp", "id"]
        verbose_name = _("voyage")
        verbose_name_plural = _("voyages")
        constraints = [
            models.CheckConstraint(
                condition=Q(eosp__isnull=True) | Q(eosp__gte=models.F("sosp")), name="voyage_eosp_after_sosp"
            ),
        ]
        indexes = [models.Index(fields=["vessel", "sosp"])]

    def __str__(self):
        return f"{self.reference} {self.vessel}"

    @property
    def is_open(self) -> bool:
        return self.eosp is None

    def clean(self):
        if self.eosp and self.sosp and self.eosp < self.sosp:
            raise ValidationError({"eosp": _("EOSP cannot be before SOSP.")})
        self.reference = (self.reference or "").strip().upper()
        self.departure = (self.departure or "").strip()
        self.arrival = (self.arrival or "").strip()


class MonthlyNote(models.Model):
    """A note for a company and month, optionally about one vessel.

    Holds what the Excel keeps in rows without a voyage (e.g. a contracted vessel with
    no activity, "τίποτα") and general notes not linked to a specific voyage.
    """

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="monthly_notes")
    month = models.DateField(_("month"), help_text=_("First day of the month"))
    vessel = models.ForeignKey(Vessel, on_delete=models.SET_NULL, null=True, blank=True, related_name="monthly_notes")
    service = models.ForeignKey(Service, on_delete=models.SET_NULL, null=True, blank=True)
    text = models.TextField(_("note"))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["month", "id"]
        verbose_name = _("monthly note")
        verbose_name_plural = _("monthly notes")
        constraints = [models.CheckConstraint(condition=Q(month__day=1), name="monthly_note_first_of_month")]

    def __str__(self):
        return f"{self.company} {self.month:%Y-%m}"


class ImportBatch(models.Model):
    """One uploaded workbook: parsed preview first, written to the database only on confirmation."""

    class Status(models.TextChoices):
        PREVIEW = "PREVIEW", _("Preview")
        APPLIED = "APPLIED", _("Imported")
        DISCARDED = "DISCARDED", _("Discarded")

    file_name = models.CharField(max_length=255)
    sha256 = models.CharField(max_length=64)
    month = models.DateField(_("month"))
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PREVIEW)
    parsed = models.JSONField()
    summary = models.JSONField(null=True, blank=True)
    uploaded_by = models.ForeignKey("auth.User", on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    applied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-uploaded_at"]
        verbose_name = _("Excel import")
        verbose_name_plural = _("Excel imports")

    def __str__(self):
        return f"{self.file_name} ({self.month:%Y-%m})"
