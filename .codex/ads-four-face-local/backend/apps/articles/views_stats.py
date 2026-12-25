from rest_framework.views import APIView
from rest_framework.generics import GenericAPIView
from rest_framework.response import Response
from apps.core.permissions import IsAdminUser

from apps.articles.serializers import TTSStatsSerializer


class TTSStatsAPIView(GenericAPIView):
    permission_classes = [IsAdminUser]
    serializer_class = TTSStatsSerializer

    def get(self, request):
        from django.core.cache import cache

        def get_int(key):
            try:
                v = cache.get(key)
                return int(v or 0)
            except Exception:
                return 0

        stats = {
            'generated': get_int('tts:stats:generated'),
            'cache_hits': get_int('tts:stats:cache_hits'),
            'cache_misses': get_int('tts:stats:cache_misses'),
            'failures': get_int('tts:stats:failures'),
        }
        return Response(stats)
