from django.contrib import admin

from .models import Company, ImportBatch, MonthlyNote, Service, Vessel, Voyage


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ("code", "name_en", "name_el", "is_active")


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("short_name", "name", "is_active")
    search_fields = ("short_name", "name")


@admin.register(Vessel)
class VesselAdmin(admin.ModelAdmin):
    list_display = ("name", "imo_number", "company", "status")
    list_filter = ("status", "company")
    search_fields = ("name", "imo_number")


@admin.register(Voyage)
class VoyageAdmin(admin.ModelAdmin):
    list_display = ("reference", "vessel", "company", "service", "sosp", "eosp")
    list_filter = ("service", "company")
    search_fields = ("reference", "vessel__name")
    date_hierarchy = "sosp"


@admin.register(MonthlyNote)
class MonthlyNoteAdmin(admin.ModelAdmin):
    list_display = ("company", "month", "vessel", "text")


@admin.register(ImportBatch)
class ImportBatchAdmin(admin.ModelAdmin):
    list_display = ("file_name", "month", "status", "uploaded_by", "uploaded_at")
    readonly_fields = [f.name for f in ImportBatch._meta.fields]

    def has_add_permission(self, request):
        return False
