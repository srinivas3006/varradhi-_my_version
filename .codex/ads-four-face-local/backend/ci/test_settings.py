"""CI-optimized Django settings.

Import production/base settings and override for fast, safe CI runs.
This file is intended to be used only in CI by setting
`DJANGO_SETTINGS_MODULE=ci.test_settings` in workflows.
"""
from config.settings.base import *  # noqa: F401,F403
import os
from pathlib import Path

# Base dir available from imported settings
BASE_DIR = Path(__file__).resolve().parent.parent

# Keep CI on the non-production branch of deployment checks. Production and
# staging validation still use config.settings.prod with real environment vars.
DEBUG = True
ENVIRONMENT = 'test'
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
SECRET_KEY = 'ci-test-secret-key-not-for-production-' + ('x' * 64)
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOW_CREDENTIALS = True
SIMPLE_JWT['SIGNING_KEY'] = SECRET_KEY
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_HSTS_SECONDS = 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False

# Run Celery tasks eagerly in CI
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
# Publication tests opt in and mock the queue; never send fixture content.
AUTOMATIC_PUBLICATION_NOTIFICATIONS = False

# Test runs must not inherit local/production strict mode from .env. Individual
# tests enable SAFE_DEPLOYMENT_MODE explicitly when they exercise strict checks.
SAFE_DEPLOYMENT_MODE = False

# Use in-memory cache for speed
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
    }
}

# Fast password hasher to speed up user creation in tests
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.MD5PasswordHasher',
]

# In-memory email backend
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'

# Use filesystem media in temp directory to avoid S3 calls
STORAGES['default']['BACKEND'] = 'django.core.files.storage.FileSystemStorage'
MEDIA_ROOT = str(BASE_DIR / 'tmp_media')

# Disable external credentials in CI by default
AWS_ACCESS_KEY_ID = os.environ.get('AWS_ACCESS_KEY_ID', '')
AWS_SECRET_ACCESS_KEY = os.environ.get('AWS_SECRET_ACCESS_KEY', '')
AWS_STORAGE_BUCKET_NAME = os.environ.get('AWS_STORAGE_BUCKET_NAME', '')

# Use harmless placeholder keys so mocked provider tests exercise the normal
# request path without requiring real external credentials.
YOUTUBE_API_KEY = os.environ.get('YOUTUBE_API_KEY', 'ci-youtube-test-key')
YOUTUBE_FEED_MODE = ''
ENABLE_CLIENT_YOUTUBE_ONLY = False
CLIENT_YOUTUBE_CHANNEL_ID = ''
CLIENT_YOUTUBE_CHANNEL_NAME = ''
NEWSAPI_KEY = os.environ.get('NEWSAPI_KEY', '')
GNEWS_API_KEY = os.environ.get('GNEWS_API_KEY', '')

# Use SQLite by default in CI for fast isolated tests. If you want to use
# Postgres in CI (service container), set CI_USE_POSTGRES=1 in the workflow env.
if os.getenv('CI_USE_POSTGRES', '') == '1':
    # Leave DATABASES as defined in base (expects env vars)
    pass
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': str(BASE_DIR / 'test_db.sqlite3'),
        }
    }

# Reduce logging noise in CI
LOGGING['loggers']['apps']['level'] = 'INFO'

# Make tests deterministic: remove slow password validators
AUTH_PASSWORD_VALIDATORS = []
