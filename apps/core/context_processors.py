from . import roles as r


def roles(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"user_roles": set()}
    current = r.user_roles(user)
    return {
        "user_roles": current,
        "is_admin_role": user.is_superuser or r.ADMIN in current,
    }
