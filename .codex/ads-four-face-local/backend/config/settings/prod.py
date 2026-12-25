"""
Production settings — hardened security, S3 storage, Sentry error tracking.
"""
from .base import *  # noqa
import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.celery import CeleryIntegration
try:
    from sentry_sdk.integrations.redis import RedisIntegration
except Exception:  # pragma: no cover - depends on installed sentry extras/version
    RedisIntegration = None

DEBUG = False
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOW_CREDENTIALS = env.bool('CORS_ALLOW_CREDENTIALS', default=False)
API_DOCS_PUBLIC = env.bool('API_DOCS_PUBLIC', default=False)
# ── Security Headers ──────────────────────────────────────────────────────────
SECURE_HSTS_SECONDS = 31536000              # 1 year HSTS
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_SSL_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'

# ── Production S3 Storage ─────────────────────────────────────────────────────

STORAGES['default']['BACKEND'] = 'storages.backends.s3boto3.S3Boto3Storage'
STORAGES['staticfiles']['BACKEND'] = 'whitenoise.storage.CompressedManifestStaticFilesStorage'

# ── Sentry Error Tracking ─────────────────────────────────────────────────────
sentry_sdk.init(
    dsn=env('SENTRY_DSN', default=''),
    integrations=[
        integration for integration in [
            DjangoIntegration(transaction_style='url'),
            CeleryIntegration(),
            RedisIntegration() if RedisIntegration else None,
        ] if integration is not None
    ],
    traces_sample_rate=env.float('SENTRY_TRACES_SAMPLE_RATE', default=0.1),
    send_default_pii=False,             # Never send PII to Sentry
    environment=env('SENTRY_ENVIRONMENT', default=ENVIRONMENT),
    release=env('SENTRY_RELEASE', default=APP_VERSION),
)

# ── Production Email ──────────────────────────────────────────────────────────
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = env("EMAIL_HOST")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", default=False)
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=15)
EMAIL_HOST_USER = env("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD")

DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default=EMAIL_HOST_USER)

PASSWORD_RESET_APP_URL = env(
    "PASSWORD_RESET_APP_URL",
    default=""
)

PASSWORD_RESET_TOKEN_EXPIRY_MINUTES = env.int(
    "PASSWORD_RESET_TOKEN_EXPIRY_MINUTES",
    default=30
)

PASSWORD_RESET_RATE_LIMIT_SECONDS = env.int(
    "PASSWORD_RESET_RATE_LIMIT_SECONDS",
    default=60
)

PASSWORD_RESET_REQUEST_LIMIT_PER_HOUR = env.int(
    "PASSWORD_RESET_REQUEST_LIMIT_PER_HOUR",
    default=5
)

