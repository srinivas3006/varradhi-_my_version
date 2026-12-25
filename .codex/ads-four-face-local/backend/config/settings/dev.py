"""
Development settings — more verbose, relaxed security, local services.
"""
from .base import *  # noqa
import socket
DEBUG = True
ENVIRONMENT = 'development'
SAFE_DEPLOYMENT_MODE = False
ENABLE_PROMETHEUS_METRICS = env.bool('ENABLE_PROMETHEUS_METRICS', default=True)
CORS_ALLOW_ALL_ORIGINS = env.bool('CORS_ALLOW_ALL_ORIGINS', default=True)
CORS_ALLOW_CREDENTIALS = False if CORS_ALLOW_ALL_ORIGINS else env.bool('CORS_ALLOW_CREDENTIALS', default=True)

ALLOWED_HOSTS = ['*']
# ALLOWED_HOSTS = ['127.0.0.1', 'localhost']
# ── Dev-only: Django Debug Toolbar ───────────────────────────────────────────
INSTALLED_APPS += ['debug_toolbar']
MIDDLEWARE = [
    MIDDLEWARE[0],
    'debug_toolbar.middleware.DebugToolbarMiddleware',
] + MIDDLEWARE[1:]
hostname, _, ips = socket.gethostbyname_ex(socket.gethostname())
INTERNAL_IPS = ['127.0.0.1'] + [ip[:-1] + '1' for ip in ips]

# ── Dev: Use local filesystem instead of S3 ──────────────────────────────────
STORAGES['default']['BACKEND'] = 'django.core.files.storage.FileSystemStorage'

# ── Dev: Verbose SQL logging ─────────────────────────────────────────────────
LOGGING['loggers']['django.db.backends'] = {
    'handlers': ['console'],
    'level': 'WARNING',
    'propagate': False,
}

# ── Dev: Email to console ─────────────────────────────────────────────────────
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
    default="http://localhost:5173/reset-password"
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

SECURE_SSL_REDIRECT = False

SESSION_COOKIE_SECURE = False

CSRF_COOKIE_SECURE = False
