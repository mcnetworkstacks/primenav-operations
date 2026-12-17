from django.core.management.base import BaseCommand, CommandError

from apps.core.audit import verify_chain
from apps.core.models import AuditLog


class Command(BaseCommand):
    help = "Verify the hash chain of the audit log (detects edited or removed rows)."

    def handle(self, *args, **options):
        ok, bad_id = verify_chain()
        if not ok:
            raise CommandError(f"Audit chain broken at row id {bad_id}")
        self.stdout.write(self.style.SUCCESS(f"Audit chain OK ({AuditLog.objects.count()} rows)"))
