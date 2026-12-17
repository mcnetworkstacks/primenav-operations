"""Automatic audit of model changes and authentication events.

Call `register_audited(Model)` for every business model. Phase 1 models (companies,
vessels, voyages ...) will be registered in their own apps.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_save
from django.dispatch import receiver

from . import audit

_registered: set = set()


def _label(model) -> str:
    return f"{model._meta.app_label}.{model._meta.model_name}"


def _pre_save(sender, instance, **kwargs):
    if instance.pk is None:
        instance._audit_before = None
        return
    try:
        old = sender.objects.get(pk=instance.pk)
        instance._audit_before = audit.snapshot(old)
    except sender.DoesNotExist:
        instance._audit_before = None


def _post_save(sender, instance, created, **kwargs):
    if kwargs.get("raw"):
        return
    after = audit.snapshot(instance)
    before = getattr(instance, "_audit_before", None)
    if not created and before == after:
        return
    audit.record(
        "create" if created else "update", entity=_label(sender), entity_id=instance.pk, before=before, after=after
    )


def _post_delete(sender, instance, **kwargs):
    audit.record("delete", entity=_label(sender), entity_id=instance.pk, before=audit.snapshot(instance))


def _m2m_changed(sender, instance, action, pk_set, model, **kwargs):
    if action not in ("post_add", "post_remove", "post_clear"):
        return
    audit.record(
        f"m2m_{action[5:]}",
        entity=_label(type(instance)),
        entity_id=instance.pk,
        after={"relation": _label(model), "ids": sorted(pk_set or [])},
    )


def register_audited(model):
    if model in _registered:
        return
    _registered.add(model)
    uid = _label(model)
    pre_save.connect(_pre_save, sender=model, dispatch_uid=f"audit_pre_{uid}")
    post_save.connect(_post_save, sender=model, dispatch_uid=f"audit_post_{uid}")
    post_delete.connect(_post_delete, sender=model, dispatch_uid=f"audit_del_{uid}")
    for field in model._meta.many_to_many:
        m2m_changed.connect(
            _m2m_changed, sender=field.remote_field.through, dispatch_uid=f"audit_m2m_{uid}_{field.name}"
        )


def register_defaults():
    User = get_user_model()
    register_audited(User)
    register_audited(Group)


@receiver(user_logged_in, dispatch_uid="audit_login")
def _on_login(sender, request, user, **kwargs):
    audit.record("login", entity="auth.user", entity_id=user.pk)


@receiver(user_logged_out, dispatch_uid="audit_logout")
def _on_logout(sender, request, user, **kwargs):
    if user is not None:
        audit.record("logout", entity="auth.user", entity_id=user.pk)


@receiver(user_login_failed, dispatch_uid="audit_login_failed")
def _on_login_failed(sender, credentials, request=None, **kwargs):
    audit.record("login_failed", entity="auth.user", after={"username": credentials.get("username", "")})
