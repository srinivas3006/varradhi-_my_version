import hashlib
from collections.abc import Mapping

from rest_framework.throttling import SimpleRateThrottle

from apps.core.client_ip import get_client_ip


class FeedbackIPThrottle(SimpleRateThrottle):
    scope = 'feedback'

    def get_cache_key(self, request, view):
        actor = f'ip:{get_client_ip(request)}'
        return self.cache_format % {'scope': self.scope, 'ident': hashlib.sha256(actor.encode()).hexdigest()}


class FeedbackActorThrottle(FeedbackIPThrottle):
    def get_cache_key(self, request, view):
        if request.user.is_authenticated:
            actor = f'user:{request.user.pk}'
        else:
            body_device = request.data.get('device_id', '') if isinstance(request.data, Mapping) else ''
            device = request.headers.get('X-Device-ID') or body_device
            if not isinstance(device, str) or not device.strip():
                return None
            actor = f'device:{device.strip()}'
        return self.cache_format % {'scope': self.scope, 'ident': hashlib.sha256(actor.encode()).hexdigest()}
