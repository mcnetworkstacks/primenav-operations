import base64
import io

import qrcode
import qrcode.image.svg
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from django_otp import login as otp_login
from django_otp.plugins.otp_totp.models import TOTPDevice

from . import audit
from .forms import TokenForm
from .models import AuditLog


class PrimeNavLoginView(LoginView):
    template_name = "registration/login.html"
    redirect_authenticated_user = True


@require_POST
def logout_view(request):
    logout(request)
    return redirect(settings.LOGOUT_REDIRECT_URL)


def healthz(request):
    with connection.cursor() as cur:
        cur.execute("SELECT 1")
    return JsonResponse({"status": "ok"})


@login_required
def home(request):
    ctx = {"open_count": None, "warn_count": 0}
    if request.user.has_perm("directory.view_voyage"):
        from apps.directory.checks import check_voyages
        from apps.directory.models import Voyage

        month = timezone.now().date().replace(day=1)
        this_month = list(Voyage.objects.active_in_month(month).select_related("vessel"))
        ctx["open_count"] = Voyage.objects.filter(eosp__isnull=True).count()
        ctx["warn_count"] = len(check_voyages(this_month))
    return render(request, "core/home.html", ctx)


def _safe_next(request, default="home"):
    nxt = request.GET.get("next") or request.POST.get("next")
    if nxt and url_has_allowed_host_and_scheme(
        nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return nxt
    return default


@login_required
def mfa_setup(request):
    if TOTPDevice.objects.filter(user=request.user, confirmed=True).exists():
        return redirect("mfa_verify")
    device = TOTPDevice.objects.filter(user=request.user, confirmed=False).first()
    if device is None:
        device = TOTPDevice.objects.create(user=request.user, name="default", confirmed=False)
    form = TokenForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if device.verify_token(form.cleaned_data["token"]):
            device.confirmed = True
            device.save()
            otp_login(request, device)
            audit.record("mfa_enrolled", entity="auth.user", entity_id=request.user.pk)
            messages.success(request, _("Two-step verification is now on."))
            return redirect(_safe_next(request))
        form.add_error("token", _("Wrong code. Please try again."))
    img = qrcode.make(device.config_url, image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    qr_data = base64.b64encode(buf.getvalue()).decode()
    return render(request, "registration/mfa_setup.html", {"form": form, "qr_data": qr_data})


@login_required
def mfa_verify(request):
    devices = TOTPDevice.objects.filter(user=request.user, confirmed=True)
    if not devices.exists():
        return redirect("mfa_setup")
    form = TokenForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        for device in devices:
            if device.verify_token(form.cleaned_data["token"]):
                otp_login(request, device)
                audit.record("mfa_verified", entity="auth.user", entity_id=request.user.pk)
                return redirect(_safe_next(request))
        audit.record("mfa_failed", entity="auth.user", entity_id=request.user.pk)
        form.add_error("token", _("Wrong code. Please try again."))
    return render(request, "registration/mfa_verify.html", {"form": form})


@login_required
def audit_log(request):
    if not request.user.has_perm("core.view_audit_trail"):
        raise PermissionDenied
    qs = AuditLog.objects.all()
    entity = request.GET.get("entity", "").strip()
    actor = request.GET.get("actor", "").strip()
    if entity:
        qs = qs.filter(entity__icontains=entity)
    if actor:
        qs = qs.filter(actor_id__icontains=actor)
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "core/audit_log.html", {"page": page, "entity": entity, "actor": actor})
