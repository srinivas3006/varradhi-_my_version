from __future__ import annotations

from dataclasses import dataclass

from celery import current_app
from django.conf import settings
from django.core.cache import cache
from django.core.checks import Error, Warning, run_checks
from django.core.management.base import BaseCommand
from django.db import connection

from apps.core.utils.logging import structured_log
from apps.ugc.services.media_service import MediaService


@dataclass
class ReadinessResult:
    name: str
    status: str
    detail: str


class Command(BaseCommand):
    help = 'Run deployment readiness checks for CI/CD and runtime startup gates.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--fail-on-warn',
            action='store_true',
            help='Return a failing exit code when any warning is present.',
        )

    def handle(self, *args, **options):
        fail_on_warn = bool(options.get('fail_on_warn'))
        results = [
            *self._system_checks(),
            self._database_check(),
            self._cache_check(),
            self._celery_check(),
            self._storage_check(),
            self._youtube_check(),
        ]
        status = self._overall_status(results, fail_on_warn=fail_on_warn)

        for result in results:
            writer = self.stderr if result.status == 'FAIL' else self.stdout
            writer.write(f'{result.status}: {result.name} - {result.detail}')

        self.stdout.write(f'{status}: readiness_check')
        structured_log(
            'info' if status == 'PASS' else 'warning' if status == 'WARN' else 'error',
            'readiness_check_completed',
            status=status,
            checks=[result.__dict__ for result in results],
        )
        if status == 'FAIL':
            raise SystemExit(1)

    def _system_checks(self) -> list[ReadinessResult]:
        messages = run_checks()
        if not messages:
            return [ReadinessResult('django_system_checks', 'PASS', 'no issues')]
        results: list[ReadinessResult] = []
        for message in messages:
            status = 'FAIL' if isinstance(message, Error) else 'WARN' if isinstance(message, Warning) else 'WARN'
            results.append(ReadinessResult('django_system_checks', status, f'{message.id}: {message.msg}'))
        return results

    def _database_check(self) -> ReadinessResult:
        try:
            connection.ensure_connection()
            return ReadinessResult('database', 'PASS', 'connection available')
        except Exception as exc:
            return ReadinessResult('database', self._external_failure_status(), str(exc))

    def _cache_check(self) -> ReadinessResult:
        try:
            key = 'readiness_check_cache'
            cache.set(key, 'ok', timeout=5)
            if cache.get(key) == 'ok':
                return ReadinessResult('cache', 'PASS', 'read/write available')
            return ReadinessResult('cache', 'WARN', 'cache write did not round trip')
        except Exception as exc:
            return ReadinessResult('cache', self._external_failure_status(), str(exc))

    def _celery_check(self) -> ReadinessResult:
        broker = getattr(current_app.conf, 'broker_url', '') or getattr(settings, 'CELERY_BROKER_URL', '')
        backend = getattr(current_app.conf, 'result_backend', '') or getattr(settings, 'CELERY_RESULT_BACKEND', '')
        if broker and backend:
            return ReadinessResult('celery', 'PASS', 'broker and result backend configured')
        return ReadinessResult('celery', self._external_failure_status(), 'broker/result backend missing')

    def _storage_check(self) -> ReadinessResult:
        readiness = MediaService().readiness()
        if not readiness.get('supported'):
            return ReadinessResult('storage', 'FAIL', f"unsupported provider {readiness.get('provider')}")
        if not readiness.get('configured'):
            return ReadinessResult('storage', self._external_failure_status(), f"provider {readiness.get('provider')} is not configured")
        if not readiness.get('implemented'):
            return ReadinessResult('storage', 'WARN', f"provider {readiness.get('provider')} is configured but unavailable")
        return ReadinessResult('storage', 'PASS', f"provider {readiness.get('provider')} ready")

    def _youtube_check(self) -> ReadinessResult:
        client_only = bool(getattr(settings, 'ENABLE_CLIENT_YOUTUBE_ONLY', True))
        channel_id = (getattr(settings, 'CLIENT_YOUTUBE_CHANNEL_ID', '') or '').strip()
        if client_only and not channel_id:
            if bool(getattr(settings, 'DEBUG', False)) and (getattr(settings, 'ENVIRONMENT', '') or '').strip().lower() not in {'production', 'prod', 'staging'}:
                return ReadinessResult('youtube', 'PASS', 'client channel not required outside production/staging')
            return ReadinessResult('youtube', self._external_failure_status(), 'CLIENT_YOUTUBE_CHANNEL_ID missing')
        return ReadinessResult('youtube', 'PASS', 'client channel configuration present')

    @staticmethod
    def _overall_status(results: list[ReadinessResult], *, fail_on_warn: bool) -> str:
        statuses = {result.status for result in results}
        if 'FAIL' in statuses:
            return 'FAIL'
        if 'WARN' in statuses:
            return 'FAIL' if fail_on_warn else 'WARN'
        return 'PASS'

    @staticmethod
    def _external_failure_status() -> str:
        environment = (getattr(settings, 'ENVIRONMENT', '') or '').strip().lower()
        debug = bool(getattr(settings, 'DEBUG', False))
        if not debug and environment in {'production', 'prod', 'staging'}:
            return 'FAIL'
        return 'WARN'
