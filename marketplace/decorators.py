"""Role-based access control helpers and decorators."""

from __future__ import annotations

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from .db import serialize_doc, users_col


def get_user_profile(user) -> dict | None:
    """Fetch the MongoDB `users` document for an authenticated Django user."""
    if not user or not user.is_authenticated:
        return None
    try:
        doc = users_col().find_one({'django_user_id': user.id})
        return serialize_doc(doc)
    except Exception:
        return None


def get_user_role(user) -> str | None:
    """Resolve the role ('admin', 'farmer', 'buyer') for a Django user."""
    if not user or not user.is_authenticated:
        return None
    if user.is_superuser or user.is_staff:
        return 'admin'
    profile = get_user_profile(user)
    if profile:
        return profile.get('role')
    return None


def role_required(*allowed_roles: str):
    """Restrict a view to authenticated users whose role is in `allowed_roles`."""

    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            role = get_user_role(request.user)
            if role not in allowed_roles:
                return render(
                    request,
                    'marketplace/403.html',
                    {'required_roles': allowed_roles, 'current_role': role},
                    status=403,
                )
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator


farmer_required = role_required('farmer')
buyer_required = role_required('buyer')
admin_required = role_required('admin')
