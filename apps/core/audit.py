"""Audit service: the only way rows are written to AuditLog."""

from __future__ import annotations

import contextvars
import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from django.db import connection, transaction
from django.forms.models import model_to_dict

# Arbitrary constant used as a PostgreSQL advisory lock key to serialise hash-chain writes.
_AUDIT_LOCK_KEY = 72_465_001
SENSITIVE_FIELDS = {"password", "key", "secret", "token"}


@dataclass(frozen=True)
class AuditContext:
    actor_type: str = "SYSTEM"
    actor_id: str = ""
    request_id: str = ""
    ip: str | None = None


_current: contextvars.ContextVar[AuditContext] = contextvars.ContextVar("audit_ctx", default=AuditContext())  # noqa: B039 (frozen dataclass)


def set_context(ctx: AuditContext) -> contextvars.Token:
    return _current.set(ctx)


def reset_context(token: contextvars.Token) -> None:
    _current.reset(token)


def get_context() -> AuditContext:
    return _current.get()


def _jsonable(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "pk"):
        return value.pk
    return value


def snapshot(instance) -> dict:
    """Field values of a model instance, with secrets masked."""
    data = model_to_dict(instance)
    for name in list(data):
        if name in SENSITIVE_FIELDS:
            data[name] = "***"
    return _jsonable(data)


def compute_hash(prev_hash: str, payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256((prev_hash + "|" + canonical).encode("utf-8")).hexdigest()


def hash_payload(row) -> dict:
    return {
        "actor_type": row.actor_type,
        "actor_id": row.actor_id,
        "action": row.action,
        "entity": row.entity,
        "entity_id": row.entity_id,
        "before": row.before,
        "after": row.after,
        "request_id": row.request_id,
        "ip": row.ip,
    }


def record(action: str, *, entity: str = "", entity_id="", before=None, after=None, ctx: AuditContext | None = None):
    """Append one audit row. Runs inside the caller's transaction (or its own)."""
    from .models import AuditLog

    ctx = ctx or get_context()
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", [_AUDIT_LOCK_KEY])
        last = AuditLog.objects.order_by("-id").values_list("row_hash", flat=True).first() or ""
        row = AuditLog(
            actor_type=ctx.actor_type,
            actor_id=ctx.actor_id,
            action=action,
            entity=entity,
            entity_id=str(entity_id) if entity_id != "" else "",
            before=_jsonable(before) if before is not None else None,
            after=_jsonable(after) if after is not None else None,
            request_id=ctx.request_id,
            ip=ctx.ip,
            prev_hash=last,
        )
        row.row_hash = compute_hash(last, hash_payload(row))
        row.save()
        return row


def verify_chain() -> tuple[bool, int | None]:
    """Return (ok, first_bad_id)."""
    from .models import AuditLog

    prev = ""
    for row in AuditLog.objects.order_by("id").iterator():
        if row.prev_hash != prev or compute_hash(prev, hash_payload(row)) != row.row_hash:
            return False, row.id
        prev = row.row_hash
    return True, None
