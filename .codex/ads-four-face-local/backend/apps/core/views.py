from __future__ import annotations

import platform

from celery import current_app
import django
from django.conf import settings
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.db import connection
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema

from apps.core.permissions import IsAdminUser
from apps.ugc.services.media_service import MediaService


class SystemHealthView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['System'],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Admin-only detailed system health status.')},
    )
    def get(self, request):
        checks = {
            'database': self._check_database(),
            'cache': self._check_cache(),
            'celery': self._check_celery(),
            'storage': self._check_storage(),
        }
        values = set(checks.values())
        if values == {'healthy'}:
            status_label = 'healthy'
        elif 'unhealthy' in values:
            status_label = 'unhealthy'
        else:
            status_label = 'degraded'
        return Response({
            'status': status_label,
            'checks': checks,
            'environment': self._environment(),
            'runtime': self._runtime_info(),
            'storage': MediaService().readiness(),
            'cache': self._cache_summary(),
            'celery': self._celery_summary(),
        }, status=200)

    @staticmethod
    def _check_database() -> str:
        try:
            connection.ensure_connection()
            return 'healthy'
        except Exception:
            return 'unhealthy'

    @staticmethod
    def _check_cache() -> str:
        try:
            cache.set('system_health_check', 'ok', timeout=5)
            return 'healthy' if cache.get('system_health_check') == 'ok' else 'degraded'
        except Exception:
            return 'unhealthy'

    @staticmethod
    def _check_celery() -> str:
        try:
            broker = getattr(current_app.conf, 'broker_url', '') or ''
            return 'healthy' if broker else 'degraded'
        except Exception:
            return 'degraded'

    @staticmethod
    def _check_storage() -> str:
        try:
            readiness = MediaService().readiness()
            if not readiness.get('supported'):
                return 'unhealthy'
            if not readiness.get('configured'):
                return 'degraded'
            if not readiness.get('implemented'):
                return 'degraded'
            default_storage.exists('__healthcheck__')
            return 'healthy'
        except Exception:
            return 'unhealthy'

    @staticmethod
    def _environment() -> dict:
        return {
            'mode': getattr(settings, 'ENVIRONMENT', ''),
            'debug': bool(getattr(settings, 'DEBUG', False)),
            'version': getattr(settings, 'APP_VERSION', 'dev'),
        }

    @staticmethod
    def _runtime_info() -> dict:
        return {
            'python': platform.python_version(),
            'django': django.get_version(),
            'platform': platform.system(),
        }

    @staticmethod
    def _cache_summary() -> dict:
        config = (getattr(settings, 'CACHES', {}) or {}).get('default', {}) or {}
        return {
            'backend': config.get('BACKEND', ''),
            'location_configured': bool(config.get('LOCATION')),
        }

    @staticmethod
    def _celery_summary() -> dict:
        try:
            broker = getattr(current_app.conf, 'broker_url', '') or ''
            backend = getattr(current_app.conf, 'result_backend', '') or ''
            eager = bool(getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False))
            return {
                'broker_configured': bool(broker),
                'result_backend_configured': bool(backend),
                'eager': eager,
            }
        except Exception:
            return {
                'broker_configured': False,
                'result_backend_configured': False,
                'eager': bool(getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False)),
            }
