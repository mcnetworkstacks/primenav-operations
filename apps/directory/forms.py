from django import forms
from django.db.models import Case, IntegerField, When
from django.utils.translation import gettext_lazy as _

from .models import Company, MonthlyNote, Service, Vessel, Voyage

DT_FORMATS = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%d-%m-%Y %H:%M", "%d/%m/%Y %H:%M"]


class UTCDateTimeInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%dT%H:%M", **kwargs)


class CompanyForm(forms.ModelForm):
    class Meta:
        model = Company
        fields = ["short_name", "name", "is_active", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}

    def clean_short_name(self):
        value = " ".join(self.cleaned_data["short_name"].split()).upper()
        qs = Company.objects.filter(short_name__iexact=value)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(_("A company with this short name already exists."))
        return value


class VesselForm(forms.ModelForm):
    class Meta:
        model = Vessel
        fields = ["name", "imo_number", "company", "status", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}

    def clean(self):
        data = super().clean()
        name, company = data.get("name"), data.get("company")
        if name and company:
            norm = " ".join(name.split()).upper()
            qs = Vessel.objects.filter(name__iexact=norm, company=company)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("name", _("This company already has a vessel with this name."))
        return data


class VoyageForm(forms.ModelForm):
    sosp = forms.DateTimeField(label=_("SOSP (UTC)"), input_formats=DT_FORMATS, widget=UTCDateTimeInput())
    eosp = forms.DateTimeField(
        label=_("EOSP (UTC)"), input_formats=DT_FORMATS, widget=UTCDateTimeInput(), required=False
    )

    class Meta:
        model = Voyage
        fields = [
            "service",
            "vessel",
            "reference",
            "departure",
            "arrival",
            "sosp",
            "eosp",
            "steaming_days",
            "remarks",
            "general_note",
        ]
        widgets = {"general_note": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company or getattr(self.instance, "company", None)
        self.fields["service"].queryset = Service.objects.filter(is_active=True)
        if self.company is not None:
            # Own vessels first; other companies' vessels stay selectable (warning shown).
            self.fields["vessel"].queryset = Vessel.objects.select_related("company").order_by(
                Case(When(company=self.company, then=0), default=1, output_field=IntegerField()),
                "name",
            )
        for field in self.fields.values():
            css = (
                "form-select form-select-sm"
                if isinstance(field.widget, forms.Select)
                else "form-control form-control-sm"
            )
            field.widget.attrs.setdefault("class", css)
            field.widget.attrs.setdefault("aria-label", str(field.label))

    def save(self, commit=True):
        voyage = super().save(commit=False)
        if self.company is not None and not voyage.company_id:
            voyage.company = self.company
        if commit:
            voyage.save()
        return voyage


class MonthlyNoteForm(forms.ModelForm):
    class Meta:
        model = MonthlyNote
        fields = ["vessel", "service", "text"]
        widgets = {"text": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        if company is not None:
            self.fields["vessel"].queryset = Vessel.objects.filter(company=company)
        for field in self.fields.values():
            css = (
                "form-select form-select-sm"
                if isinstance(field.widget, forms.Select)
                else "form-control form-control-sm"
            )
            field.widget.attrs.setdefault("class", css)


class ImportForm(forms.Form):
    workbook = forms.FileField(label=_("Excel file (.xlsx)"))
    month = forms.DateField(
        label=_("Month of the file"), input_formats=["%Y-%m"], widget=forms.DateInput(attrs={"type": "month"})
    )

    def clean_workbook(self):
        f = self.cleaned_data["workbook"]
        if not f.name.lower().endswith((".xlsx", ".xlsm")):
            raise forms.ValidationError(_("Please upload an .xlsx file."))
        if f.size > 20 * 1024 * 1024:
            raise forms.ValidationError(_("The file is larger than 20 MB."))
        return f

    def clean_month(self):
        return self.cleaned_data["month"].replace(day=1)
