from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _sync_roles(sender, **kwargs):
    from .permissions_sync import sync_roles

    sync_roles()


class CoreConfig(AppConfig):
    name = "apps.core"
    label = "core"
    verbose_name = "Core"

    def ready(self):
        from . import signals

        signals.register_defaults()
        # Runs after each app's migrations (and after Django created that app's permissions).
        post_migrate.connect(_sync_roles, dispatch_uid="core_sync_roles")
