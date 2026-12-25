"""
Custom rate limiters. Extend DRF's built-in throttle classes
to use Redis-backed cache (already configured as default cache).
"""
from rest_framework.throttling import AnonRateThrottle as _AnonThrottle
from rest_framework.throttling import UserRateThrottle as _UserThrottle
from rest_framework.throttling import ScopedRateThrottle


class AnonRateThrottle(_AnonThrottle):
    scope = 'anon'


class UserRateThrottle(_UserThrottle):
    scope = 'user'


class LoginRateThrottle(ScopedRateThrottle):
    """
    Applied ONLY to the login endpoint.
    5 attempts per minute per IP — blocks brute force.
    """
    scope = 'login'


class TokenRefreshRateThrottle(ScopedRateThrottle):
    """Bound refresh-token validation and rotation work per client IP."""
    scope = 'token_refresh'


class TTSRateThrottle(ScopedRateThrottle):
    """Aggressive throttle for TTS generation endpoints."""
    scope = 'tts'


class AccountDeletionRateThrottle(ScopedRateThrottle):
    """Account deletion requests — low volume by nature, abuse-prone if not capped."""
    scope = 'account_deletion'


class GuestReportDeviceRateThrottle(ScopedRateThrottle):
    """Limit guest story reports per app installation as well as per IP."""
    scope = 'guest_report_device'

    def get_cache_key(self, request, view):
        user = getattr(request, 'user', None)
        if user and getattr(user, 'is_authenticated', False):
            return None
        device_id = (request.headers.get('X-Device-ID') or '').strip().lower()
        if not device_id:
            return None
        return self.cache_format % {
            'scope': self.scope,
            'ident': device_id,
        }
