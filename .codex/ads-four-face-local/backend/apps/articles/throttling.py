from rest_framework.throttling import SimpleRateThrottle


class TTSRateThrottle(SimpleRateThrottle):
    """Rate limit TTS API: 10 requests per minute per user or IP."""
    scope = 'tts'
    rate = '10/min'

    def get_cache_key(self, request, view):
        # Use user PK if authenticated, otherwise IP address
        if request.user and request.user.is_authenticated:
            ident = getattr(request.user, 'pk', None)
            if not ident:
                return None
            return self.cache_format % {'scope': self.scope, 'ident': ident}

        # fallback to IP
        ident = self.get_ident(request)
        return self.cache_format % {'scope': self.scope, 'ident': ident}
