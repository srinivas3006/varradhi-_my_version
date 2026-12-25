from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.urls import Resolver404, resolve

from apps.core.management.commands.readiness_check import Command as ReadinessCommand
from apps.core.utils.logging import structured_log
from apps.ugc.services.media_service import MediaService


@dataclass(frozen=True)
class VerificationResult:
    name: str
    status: str
    detail: str


class PlatformVerificationService:
    ENDPOINTS = {
        'feed': '/api/v1/feed/',
        'article_feed': '/api/v1/articles/feed/',
        'ugc_feed': '/api/v1/ugc/feed/',
        'search': '/api/v1/search/',
        'notifications': '/admin/api/notifications/',
        'editorial_queue': '/admin/api/articles/',
        'youtube_channel': '/api/v1/live/channel-info/',
        'admin_dashboard': '/admin/api/dashboard/summary/',
        'health': '/api/v1/system/health/',
        'system_health': '/admin/api/system/health/',
        'system_readiness': '/admin/api/system/readiness/',
        'system_release_audit': '/admin/api/system/release-audit/',
    }

    def run(self) -> list[VerificationResult]:
        structured_log('info', 'platform_verification_started', endpoint_count=len(self.ENDPOINTS))
        results = [self._verify_url(name, path) for name, path in self.ENDPOINTS.items()]
        structured_log(
            'info',
            'platform_verification_completed',
            status=self.overall_status(results),
            results=[result.__dict__ for result in results],
        )
        return results

    @staticmethod
    def overall_status(results: list[VerificationResult]) -> str:
        statuses = {result.status for result in results}
        if 'FAIL' in statuses:
            return 'FAIL'
        if 'WARN' in statuses:
            return 'WARN'
        return 'PASS'

    @staticmethod
    def _verify_url(name: str, path: str) -> VerificationResult:
        try:
            match = resolve(path)
        except Resolver404:
            structured_log('error', 'platform_verification_endpoint_missing', endpoint=name, path=path)
            return VerificationResult(name, 'FAIL', f'{path} does not resolve')
        except Exception as exc:
            structured_log('error', 'platform_verification_endpoint_error', endpoint=name, path=path, error=str(exc))
            return VerificationResult(name, 'FAIL', str(exc))
        return VerificationResult(name, 'PASS', f'{path} -> {match.view_name or match.func.__name__}')


class ReleaseAuditService:
    def run(self) -> dict:
        readiness = self._readiness_results()
        verification = PlatformVerificationService().run()
        summaries = {
            'environment': self._environment_summary(),
            'storage': MediaService().readiness(),
            'database': self._database_summary(),
            'cache': self._cache_summary(),
            'celery': self._celery_summary(readiness),
            'youtube': self._youtube_summary(),
            'search': self._search_summary(),
            'notifications': self._notification_summary(),
            'ugc': self._ugc_summary(),
            'admin_api': self._admin_api_summary(verification),
        }
        findings = self._audit_findings(readiness, verification, summaries)
        status = self._overall_status(readiness, verification, findings)
        payload = {
            'status': status,
            'summaries': summaries,
            'readiness': [result.__dict__ for result in readiness],
            'verification': [result.__dict__ for result in verification],
            'findings': findings,
        }
        structured_log('info' if status == 'PASS' else 'warning' if status == 'WARN' else 'error', 'release_audit_completed', **payload)
        return payload

    @staticmethod
    def _readiness_results():
        command = ReadinessCommand()
        return [
            *command._system_checks(),
            command._database_check(),
            command._cache_check(),
            command._celery_check(),
            command._storage_check(),
            command._youtube_check(),
        ]

    @staticmethod
    def _overall_status(readiness, verification, findings: list[dict]) -> str:
        statuses = {result.status for result in readiness} | {result.status for result in verification} | {finding['status'] for finding in findings}
        if 'FAIL' in statuses:
            return 'FAIL'
        if 'WARN' in statuses:
            return 'WARN'
        return 'PASS'

    @staticmethod
    def _environment_summary() -> dict:
        return {
            'environment': getattr(settings, 'ENVIRONMENT', ''),
            'debug': bool(getattr(settings, 'DEBUG', False)),
            'safe_deployment_mode': bool(getattr(settings, 'SAFE_DEPLOYMENT_MODE', False)),
            'app_version': getattr(settings, 'APP_VERSION', 'dev'),
            'allowed_hosts_configured': bool(getattr(settings, 'ALLOWED_HOSTS', [])),
        }

    @staticmethod
    def _database_summary() -> dict:
        config = (getattr(settings, 'DATABASES', {}) or {}).get('default', {}) or {}
        return {
            'engine': config.get('ENGINE', ''),
            'vendor': connection.vendor,
        }

    @staticmethod
    def _cache_summary() -> dict:
        config = (getattr(settings, 'CACHES', {}) or {}).get('default', {}) or {}
        return {
            'backend': config.get('BACKEND', ''),
            'location_configured': bool(config.get('LOCATION')),
            'roundtrip': ReleaseAuditService._cache_roundtrip(),
        }

    @staticmethod
    def _cache_roundtrip() -> bool:
        try:
            cache.set('release_audit_cache', 'ok', timeout=5)
            return cache.get('release_audit_cache') == 'ok'
        except Exception:
            return False

    @staticmethod
    def _celery_summary(readiness) -> dict:
        result = next((item for item in readiness if item.name == 'celery'), None)
        return {
            'status': result.status if result else 'WARN',
            'detail': result.detail if result else 'not checked',
            'task_time_limit': getattr(settings, 'CELERY_TASK_TIME_LIMIT', None),
            'task_soft_time_limit': getattr(settings, 'CELERY_TASK_SOFT_TIME_LIMIT', None),
        }

    @staticmethod
    def _youtube_summary() -> dict:
        return {
            'client_only': bool(getattr(settings, 'ENABLE_CLIENT_YOUTUBE_ONLY', True)),
            'channel_id_configured': bool((getattr(settings, 'CLIENT_YOUTUBE_CHANNEL_ID', '') or '').strip()),
            'channel_name_configured': bool((getattr(settings, 'CLIENT_YOUTUBE_CHANNEL_NAME', '') or '').strip()),
        }

    @staticmethod
    def _search_summary() -> dict:
        return {
            'enabled': bool(getattr(settings, 'ENABLE_SEARCH', True)),
            'cache_ttl_seconds': int(getattr(settings, 'SEARCH_CACHE_TTL_SECONDS', 300)),
            'database_vendor': connection.vendor,
        }

    @staticmethod
    def _notification_summary() -> dict:
        return {
            'enabled': bool(getattr(settings, 'ENABLE_NOTIFICATIONS', True)),
            'firebase_credentials_configured': bool(
                (getattr(settings, 'FIREBASE_CREDENTIALS_JSON', '') or '').strip()
                or (getattr(settings, 'FIREBASE_CREDENTIALS_PATH', '') or '').strip()
            ),
            'invalid_token_cleanup_enabled': bool(getattr(settings, 'NOTIFICATION_INVALID_TOKEN_CLEANUP_ENABLED', True)),
        }

    @staticmethod
    def _ugc_summary() -> dict:
        return {
            'otp_debug_mode': bool(getattr(settings, 'OTP_DEBUG_MODE', False)),
            'media_provider': getattr(settings, 'MEDIA_PROVIDER', ''),
            'max_image_mb': getattr(settings, 'MAX_IMAGE_MB', None),
            'max_video_mb': getattr(settings, 'MAX_VIDEO_MB', None),
        }

    @staticmethod
    def _admin_api_summary(verification) -> dict:
        admin_results = [result for result in verification if result.name in {'admin_dashboard', 'notifications', 'editorial_queue', 'system_health', 'system_readiness', 'system_release_audit'}]
        return {
            'status': PlatformVerificationService.overall_status(admin_results),
            'endpoints_checked': len(admin_results),
        }

    @staticmethod
    def _audit_findings(readiness, verification, summaries: dict) -> list[dict]:
        findings: list[dict] = []
        env = summaries['environment']
        ugc = summaries['ugc']
        storage = summaries['storage']

        if env['debug']:
            findings.append({'status': 'WARN', 'code': 'debug_enabled', 'detail': 'DEBUG is enabled; acceptable only outside production.'})
        if ugc['otp_debug_mode']:
            findings.append({'status': 'WARN', 'code': 'otp_debug_mode', 'detail': 'OTP_DEBUG_MODE should remain disabled; OTP responses never include plaintext codes.'})
        if storage.get('provider') in {'local', 'mock'}:
            findings.append({'status': 'WARN', 'code': 'local_media_provider', 'detail': 'MEDIA_PROVIDER is local/mock.'})
        for result in readiness:
            if result.status in {'WARN', 'FAIL'}:
                findings.append({'status': result.status, 'code': f'readiness_{result.name}', 'detail': result.detail})
        for result in verification:
            if result.status in {'WARN', 'FAIL'}:
                findings.append({'status': result.status, 'code': f'verification_{result.name}', 'detail': result.detail})
        return findings
