from django.db import models
from django.utils.translation import gettext_lazy as _


class AuditLog(models.Model):
    """Append-only audit trail.

    Rows are never updated or deleted: the model refuses it, and a database trigger
    (migration 0002) refuses it too. Each row stores the hash of the previous row
    so that tampering with history can be detected (`manage.py verify_audit_chain`).
    """

    class ActorType(models.TextChoices):
        USER = "USER", _("User")
        SYSTEM = "SYSTEM", _("System")
        ANONYMOUS = "ANONYMOUS", _("Anonymous")

    at = models.DateTimeField(_("time"), auto_now_add=True, db_index=True)
    actor_type = models.CharField(_("actor type"), max_length=16, choices=ActorType.choices)
    actor_id = models.CharField(_("actor"), max_length=150, blank=True)
    action = models.CharField(_("action"), max_length=64, db_index=True)
    entity = models.CharField(_("entity"), max_length=100, blank=True, db_index=True)
    entity_id = models.CharField(_("entity id"), max_length=64, blank=True)
    before = models.JSONField(_("before"), null=True, blank=True)
    after = models.JSONField(_("after"), null=True, blank=True)
    request_id = models.CharField(max_length=64, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    prev_hash = models.CharField(max_length=64, blank=True)
    row_hash = models.CharField(max_length=64, unique=True)

    class Meta:
        ordering = ["-id"]
        verbose_name = _("audit entry")
        verbose_name_plural = _("audit log")
        permissions = [("view_audit_trail", "Can view the audit trail")]

    def __str__(self):
        return f"{self.at:%Y-%m-%d %H:%M:%S} {self.actor_id} {self.action} {self.entity}:{self.entity_id}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise RuntimeError("AuditLog rows are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AuditLog rows are append-only")
