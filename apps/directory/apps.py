from django.apps import AppConfig


class DirectoryConfig(AppConfig):
    name = "apps.directory"
    label = "directory"
    verbose_name = "Operation Directory"

    def ready(self):
        from apps.core.signals import register_audited

        from .models import Company, ImportBatch, MonthlyNote, Service, Vessel, Voyage

        for model in (Company, Service, Vessel, Voyage, MonthlyNote, ImportBatch):
            register_audited(model)
