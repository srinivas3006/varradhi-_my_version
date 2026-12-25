from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings
from django.core.management.base import BaseCommand


@dataclass
class ChecklistItem:
    name: str
    status: str
    detail: str


class Command(BaseCommand):
    help = 'Check production configuration presence without printing secrets.'

    def add_arguments(self, parser):
        parser.add_argument('--fail-on-error', action='store_true', help='Exit non-zero when any ERROR is present.')

    def handle(self, *args, **options):
        items = self._items()
        for item in items:
            writer = self.stderr if item.status == 'ERROR' else self.stdout
            writer.write(f'{item.status}: {item.name} - {item.detail}')
        summary = self._summary(items)
        self.stdout.write(f'{summary}: production_checklist')
        if options.get('fail_on_error') and summary == 'ERROR':
            raise SystemExit(1)

    def _items(self) -> list[ChecklistItem]:
        production_like = self._production_like()
        return [
            self._bool_item('debug', not bool(getattr(settings, 'DEBUG', False)), 'DEBUG is False', 'DEBUG is enabled', error=production_like),
            self._present_item('secret_key', getattr(settings, 'SECRET_KEY', ''), error=True),
            self._list_item('allowed_hosts', getattr(settings, 'ALLOWED_HOSTS', []), error=production_like),
            self._present_item('database_url', self._setting_or_env('DATABASE_URL'), error=production_like),
            self._present_item('redis_url', getattr(settings, 'REDIS_URL', '') or self._setting_or_env('REDIS_URL'), error=production_like),
            self._present_item('celery_broker_url', getattr(settings, 'CELERY_BROKER_URL', ''), error=production_like),
            self._present_item('celery_result_backend', getattr(settings, 'CELERY_RESULT_BACKEND', ''), error=production_like),
            self._storage_item(error=production_like),
            self._sms_item(error=production_like),
            self._fcm_item(error=production_like),
            self._youtube_item(error=production_like),
            self._email_item(error=production_like),
            self._present_item('sentry_dsn', getattr(settings, 'SENTRY_DSN', ''), error=False, optional=True),
        ]

    @staticmethod
    def _summary(items: list[ChecklistItem]) -> str:
        statuses = {item.status for item in items}
        if 'ERROR' in statuses:
            return 'ERROR'
        if 'WARNING' in statuses:
            return 'WARNING'
        return 'OK'

    @staticmethod
    def _production_like() -> bool:
        env = (getattr(settings, 'ENVIRONMENT', '') or '').strip().lower()
        return not bool(getattr(settings, 'DEBUG', False)) or env in {'production', 'prod'}

    @staticmethod
    def _setting_or_env(name: str) -> str:
        import os

        return str(getattr(settings, name, '') or os.environ.get(name, '') or '').strip()

    def _present_item(self, name: str, value, *, error: bool, optional: bool = False) -> ChecklistItem:
        if value:
            return ChecklistItem(name, 'OK', 'configured')
        if optional:
            return ChecklistItem(name, 'WARNING', 'optional setting not configured')
        return ChecklistItem(name, 'ERROR' if error else 'WARNING', 'not configured')

    @staticmethod
    def _list_item(name: str, value, *, error: bool) -> ChecklistItem:
        configured = bool(value) and '*' not in value
        if configured:
            return ChecklistItem(name, 'OK', 'configured')
        return ChecklistItem(name, 'ERROR' if error else 'WARNING', 'not explicitly configured')

    @staticmethod
    def _bool_item(name: str, ok: bool, ok_detail: str, fail_detail: str, *, error: bool) -> ChecklistItem:
        return ChecklistItem(name, 'OK' if ok else 'ERROR' if error else 'WARNING', ok_detail if ok else fail_detail)

    def _storage_item(self, *, error: bool) -> ChecklistItem:
        provider = str(getattr(settings, 'MEDIA_PROVIDER', '') or '').strip().lower()
        storages = getattr(settings, 'STORAGES', {}) or {}
        default_backend = str((storages.get('default', {}) or {}).get('BACKEND', '') or '').strip()
        bucket = str(getattr(settings, 'AWS_STORAGE_BUCKET_NAME', '') or '').strip()
        cloudinary_configured = bool(
            getattr(settings, 'CLOUDINARY_URL', '')
            or (
                getattr(settings, 'CLOUDINARY_CLOUD_NAME', '')
                and getattr(settings, 'CLOUDINARY_API_KEY', '')
                and getattr(settings, 'CLOUDINARY_API_SECRET', '')
            )
        )

        if provider == 's3':
            if bucket and 's3boto3' in default_backend.lower():
                return ChecklistItem('storage', 'OK', 's3 storage configured')
            return ChecklistItem(
                'storage',
                'ERROR' if error else 'WARNING',
                'MEDIA_PROVIDER=s3 requires AWS_STORAGE_BUCKET_NAME and S3Boto3Storage',
            )
        if provider == 'cloudinary':
            if cloudinary_configured:
                return ChecklistItem('storage', 'OK', 'cloudinary storage configured')
            return ChecklistItem('storage', 'ERROR' if error else 'WARNING', 'cloudinary credentials not configured')
        if provider in {'local', 'mock', ''}:
            return ChecklistItem('storage', 'ERROR' if error else 'WARNING', 'local/mock media storage configured')
        return ChecklistItem('storage', 'ERROR' if error else 'WARNING', f'unknown media provider: {provider}')

    def _sms_item(self, *, error: bool) -> ChecklistItem:
        provider = str(getattr(settings, 'PRIMARY_SMS_PROVIDER', '') or getattr(settings, 'SMS_PROVIDER', '') or '').strip().lower()
        if provider and provider != 'mock':
            return ChecklistItem('sms_provider', 'OK', f'{provider} configured')
        return ChecklistItem('sms_provider', 'ERROR' if error else 'WARNING', 'mock or missing SMS provider')

    def _fcm_item(self, *, error: bool) -> ChecklistItem:
        configured = bool(
            getattr(settings, 'FIREBASE_CREDENTIALS_JSON', '')
            or getattr(settings, 'FIREBASE_CREDENTIALS_PATH', '')
            or getattr(settings, 'FIREBASE_CREDENTIALS_FILE', '')
            or getattr(settings, 'FIREBASE_SERVICE_ACCOUNT_FILE', '')
        )
        if configured:
            return ChecklistItem('fcm', 'OK', 'Firebase credentials configured')
        return ChecklistItem('fcm', 'ERROR' if error else 'WARNING', 'Firebase credentials not configured')

    def _youtube_item(self, *, error: bool) -> ChecklistItem:
        mode = str(getattr(settings, 'YOUTUBE_FEED_MODE', '') or '').strip().lower()
        enabled = bool(getattr(settings, 'ENABLE_CLIENT_YOUTUBE_ONLY', True)) or mode not in {'disabled', 'off'}
        api_key = str(getattr(settings, 'YOUTUBE_API_KEY', '') or '').strip()
        channel = str(getattr(settings, 'CLIENT_YOUTUBE_CHANNEL_ID', '') or '').strip()
        if not enabled:
            return ChecklistItem('youtube', 'OK', 'YouTube ingestion disabled')
        if api_key and channel:
            return ChecklistItem('youtube', 'OK', 'API key and channel configured')
        return ChecklistItem('youtube', 'ERROR' if error else 'WARNING', 'YouTube API key or channel missing')

    def _email_item(self, *, error: bool) -> ChecklistItem:
        host = str(getattr(settings, 'EMAIL_HOST', '') or '').strip()
        backend = str(getattr(settings, 'EMAIL_BACKEND', '') or '').strip()
        if host or 'console' in backend or 'locmem' in backend:
            status = 'WARNING' if ('console' in backend or 'locmem' in backend) and error else 'OK'
            return ChecklistItem('email', status, 'email backend configured')
        return ChecklistItem('email', 'ERROR' if error else 'WARNING', 'email backend not configured')
