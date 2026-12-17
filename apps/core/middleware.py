import uuid

from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse

from . import audit


class AuditContextMiddleware:
    """Makes the current user, request id and IP available to the audit service."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            ctx = audit.AuditContext("USER", user.get_username(), request.request_id, _client_ip(request))
        else:
            ctx = audit.AuditContext("ANONYMOUS", "", request.request_id, _client_ip(request))
        token = audit.set_context(ctx)
        try:
            response = self.get_response(request)
        finally:
            audit.reset_context(token)
        response["X-Request-ID"] = request.request_id
        return response


def _client_ip(request):
    # Behind the reverse proxy the real client address is the first X-Forwarded-For entry.
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


class RequireMFAMiddleware:
    """Signed-in users must complete TOTP verification before using the app."""

    EXEMPT_PREFIXES = ("/accounts/", "/static/", "/healthz", "/i18n/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            settings.PRIMENAV_REQUIRE_MFA
            and request.user.is_authenticated
            and not request.user.is_verified()
            and not request.path.startswith(self.EXEMPT_PREFIXES)
        ):
            from django_otp.plugins.otp_totp.models import TOTPDevice

            has_device = TOTPDevice.objects.filter(user=request.user, confirmed=True).exists()
            target = "mfa_verify" if has_device else "mfa_setup"
            return redirect(f"{reverse(target)}?next={request.get_full_path()}")
        return self.get_response(request)
