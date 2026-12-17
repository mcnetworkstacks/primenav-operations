from django.core.management.base import BaseCommand

from apps.core.permissions_sync import sync_roles


class Command(BaseCommand):
    help = "Create the application roles (groups) and assign their permissions. Safe to re-run."

    def handle(self, *args, **options):
        sync_roles()
        self.stdout.write(self.style.SUCCESS("Roles synchronised"))
