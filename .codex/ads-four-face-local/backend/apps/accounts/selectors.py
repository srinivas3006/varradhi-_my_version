"""
Selectors = read-only database queries.
Separating reads (selectors) from writes (services) keeps each function
small, testable, and easy to optimize with caching later.
"""
from django.contrib.auth import get_user_model
from .models import DeviceSession

User = get_user_model()


def get_user_by_id(user_id) -> User:
    """Fetch user by UUID. Returns None if not found."""
    try:
        return User.objects.get(id=user_id, is_active=True)
    except User.DoesNotExist:
        return None


def get_active_sessions_for_user(user) -> list:
    """Return all active DeviceSessions for a user, newest first."""
    return (
        DeviceSession.objects
        .filter(user=user, is_active=True)
        .order_by('-last_used_at')
    )


def get_all_fcm_tokens(exclude_user=None) -> list:
    """
    Return all active FCM tokens for push broadcast.
    Used by the notifications app when sending to all users.
    """
    qs = DeviceSession.objects.filter(
        is_active=True,
        fcm_token__isnull=False,
    ).exclude(fcm_token='')

    if exclude_user:
        qs = qs.exclude(user=exclude_user)

    return list(qs.values_list('fcm_token', flat=True).distinct())


def get_fcm_tokens_for_users(user_ids: list) -> list:
    """Return FCM tokens for a specific set of users (targeted notifications)."""
    return list(
        DeviceSession.objects.filter(
            user_id__in=user_ids,
            is_active=True,
            fcm_token__isnull=False,
        ).exclude(fcm_token='')
        .values_list('fcm_token', flat=True)
        .distinct()
    )