"""Template context processors for user role and MongoDB profile."""

from .decorators import get_user_profile, get_user_role


def user_role_context(request):
    """Expose `user_role` and `user_profile` to all templates."""
    if not hasattr(request, 'user') or not request.user.is_authenticated:
        return {'user_role': None, 'user_profile': None}
    return {
        'user_role': get_user_role(request.user),
        'user_profile': get_user_profile(request.user),
    }
