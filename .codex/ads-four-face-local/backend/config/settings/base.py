"""
Base settings shared across all environments.
Do NOT put secrets here. All secrets come from environment variables.
"""

import os
from pathlib import Path
import environ
import secrets
from django.core.exceptions import ImproperlyConfigured
from datetime import timedelta

# Optional third-party imports — tolerate missing packages in minimal
# environments used for static checks.
try:
    from celery.schedules import crontab
    from kombu import Exchange, Queue
    _HAS_CELERY = True
except Exception:
    crontab = None
    class Exchange:  # pragma: no cover - placeholder
        def __init__(self, *args, **kwargs):
            pass
    class Queue:  # pragma: no cover - placeholder
        def __init__(self, *args, **kwargs):
            pass
    _HAS_CELERY = False

try:
    from corsheaders.defaults import default_headers
except Exception:
    default_headers = None

try:
    import dj_database_url
except Exception:
    dj_database_url = None
# ── Path & Env Setup ──────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent.parent
env = environ.Env()
environ.Env.read_env(os.path.join(BASE_DIR, '.env'), overwrite=False)

# ── Core Django ───────────────────────────────────────────────────────────────
# Pull from environment; dev settings default to DEBUG while production stays safe.
_SETTINGS_MODULE = os.getenv('DJANGO_SETTINGS_MODULE', '')
_IS_DEV_SETTINGS = _SETTINGS_MODULE.endswith('.dev')
_IS_TEST_SETTINGS = _SETTINGS_MODULE == 'ci.test_settings' or _SETTINGS_MODULE.endswith('.test_settings')
SECRET_KEY = env('DJANGO_SECRET_KEY', default='')
DEBUG = env.bool('DEBUG', default=_IS_DEV_SETTINGS)
ENVIRONMENT = env('ENVIRONMENT', default='development' if DEBUG else 'production')
APP_VERSION = env('APP_VERSION', default='dev')
ALLOWED_HOSTS = env.list('ALLOWED_HOSTS', default=[])
SAFE_DEPLOYMENT_MODE = env.bool('SAFE_DEPLOYMENT_MODE', default=False)
APP_LOG_LEVEL = env('APP_LOG_LEVEL', default='INFO').upper()
if APP_LOG_LEVEL not in {'DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'}:
    APP_LOG_LEVEL = 'INFO'

# Public sharing / mobile deep-link configuration.
# PUBLIC_SHARE_BASE_URL should be the canonical web domain used in APK shares,
# for example: https://vaaradhinews.com
PUBLIC_SHARE_BASE_URL = env('PUBLIC_SHARE_BASE_URL', default='').strip().rstrip('/')
ANDROID_APP_PACKAGE_NAME = env('ANDROID_APP_PACKAGE_NAME', default='').strip()
ANDROID_SHA256_CERT_FINGERPRINTS = env.list('ANDROID_SHA256_CERT_FINGERPRINTS', default=[])
IOS_APP_TEAM_ID = env('IOS_APP_TEAM_ID', default='').strip()
IOS_APP_BUNDLE_ID = env('IOS_APP_BUNDLE_ID', default='').strip()

# Critical: AUTH_USER_MODEL must be set before any migration
AUTH_USER_MODEL = 'accounts.User'

# ── Installed Apps ────────────────────────────────────────────────────────────
DJANGO_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.postgres',      # Enables GIN indexes, JSONField, pg_trgm
]

THIRD_PARTY_APPS = [
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'corsheaders',
    'django_filters',
    'django_celery_beat',
    'storages',
    'django_prometheus',
    'drf_spectacular',
    'drf_spectacular_sidecar',
    'csp',
]

LOCAL_APPS = [
    'apps.core',
    'apps.accounts',
    'apps.categories',
    'apps.articles',
    'apps.ads',
    'apps.polls',
    'apps.bookmarks',
    'apps.search',
    'apps.notifications',
    'apps.analytics',
    'apps.cms',
    'apps.quotes',
    'apps.posters',
    'apps.ugc',
    'apps.rewards',
    'apps.locations',
    'apps.feed',
    'apps.feedback',
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

SMS_PROVIDER = env('SMS_PROVIDER', default='mock')
PRIMARY_SMS_PROVIDER = env('PRIMARY_SMS_PROVIDER', default=SMS_PROVIDER)
FALLBACK_SMS_PROVIDER = env('FALLBACK_SMS_PROVIDER', default='')
SMS_SEND_TIMEOUT_SECONDS = env.int('SMS_SEND_TIMEOUT_SECONDS', default=15)
SMS_TASK_QUEUE = env('SMS_TASK_QUEUE', default='default')
OTP_DEBUG_MODE = env.bool('OTP_DEBUG_MODE', default=False)
OTP_EXPIRY_MINUTES = env.int('OTP_EXPIRY_MINUTES', default=5)
OTP_RESEND_COOLDOWN_SECONDS = env.int('OTP_RESEND_COOLDOWN_SECONDS', default=60)
OTP_SEND_THROTTLE_WINDOW_SECONDS = env.int('OTP_SEND_THROTTLE_WINDOW_SECONDS', default=3600)
OTP_SEND_LIMIT_PER_MOBILE = env.int('OTP_SEND_LIMIT_PER_MOBILE', default=5)
OTP_SEND_LIMIT_PER_USER = env.int('OTP_SEND_LIMIT_PER_USER', default=10)
OTP_SEND_LIMIT_PER_IP = env.int('OTP_SEND_LIMIT_PER_IP', default=20)
OTP_VERIFY_THROTTLE_WINDOW_SECONDS = env.int('OTP_VERIFY_THROTTLE_WINDOW_SECONDS', default=3600)
OTP_VERIFY_LIMIT_PER_MOBILE = env.int('OTP_VERIFY_LIMIT_PER_MOBILE', default=10)
OTP_VERIFY_LIMIT_PER_USER = env.int('OTP_VERIFY_LIMIT_PER_USER', default=20)
OTP_VERIFY_LIMIT_PER_IP = env.int('OTP_VERIFY_LIMIT_PER_IP', default=50)
OTP_MAX_VERIFY_ATTEMPTS = env.int('OTP_MAX_VERIFY_ATTEMPTS', default=5)
OTP_CLEANUP_RETENTION_HOURS = env.int('OTP_CLEANUP_RETENTION_HOURS', default=24)
OTP_CLEANUP_BATCH_SIZE = env.int('OTP_CLEANUP_BATCH_SIZE', default=5000)
PASSWORD_RESET_TOKEN_EXPIRY_MINUTES = env.int('PASSWORD_RESET_TOKEN_EXPIRY_MINUTES', default=30)
PASSWORD_RESET_RATE_LIMIT_SECONDS = env.int('PASSWORD_RESET_RATE_LIMIT_SECONDS', default=60)
PASSWORD_RESET_REQUEST_LIMIT_PER_HOUR = env.int('PASSWORD_RESET_REQUEST_LIMIT_PER_HOUR', default=5)
PASSWORD_RESET_EXPOSE_TOKEN = env.bool('PASSWORD_RESET_EXPOSE_TOKEN', default=False)
MEDIA_PROVIDER = env('MEDIA_PROVIDER', default='local')
CLOUDINARY_URL = env('CLOUDINARY_URL', default='')
CLOUDINARY_CLOUD_NAME = env('CLOUDINARY_CLOUD_NAME', default='')
CLOUDINARY_API_KEY = env('CLOUDINARY_API_KEY', default='')
CLOUDINARY_API_SECRET = env('CLOUDINARY_API_SECRET', default='')
MAX_IMAGE_MB = env.int('MAX_IMAGE_MB', default=5)
MAX_VIDEO_MB = env.int('MAX_VIDEO_MB', default=50)
ENABLE_VIDEO_PROCESSING = env.bool('ENABLE_VIDEO_PROCESSING', default=True)
VIDEO_PROCESSING_FFMPEG_BINARY = env('VIDEO_PROCESSING_FFMPEG_BINARY', default='ffmpeg')
VIDEO_PROCESSING_FFPROBE_BINARY = env('VIDEO_PROCESSING_FFPROBE_BINARY', default='ffprobe')
VIDEO_PROCESSING_TIMEOUT_SECONDS = env.int('VIDEO_PROCESSING_TIMEOUT_SECONDS', default=30)
VIDEO_THUMBNAIL_CAPTURE_SECONDS = env.float('VIDEO_THUMBNAIL_CAPTURE_SECONDS', default=1.0)
VIDEO_PROCESSING_TASK_QUEUE = env('VIDEO_PROCESSING_TASK_QUEUE', default='default')
ARTICLE_VIDEO_MAX_DURATION_SECONDS = env.int('ARTICLE_VIDEO_MAX_DURATION_SECONDS', default=120)
YOUTUBE_OEMBED_VALIDATION_ENABLED = env.bool('YOUTUBE_OEMBED_VALIDATION_ENABLED', default=True)
YOUTUBE_OEMBED_VALIDATION_TIMEOUT_SECONDS = env.int('YOUTUBE_OEMBED_VALIDATION_TIMEOUT_SECONDS', default=4)
ARTICLE_MAX_MEDIA_ITEMS = env.int('ARTICLE_MAX_MEDIA_ITEMS', default=10)
UGC_MAX_MEDIA_ITEMS = env.int('UGC_MAX_MEDIA_ITEMS', default=10)
ALLOWED_TYPES = env.list(
    'ALLOWED_TYPES',
    default=['image/jpeg', 'image/png', 'image/webp', 'video/mp4', 'video/quicktime', 'video/webm'],
)
UGC_DEFAULT_TRUST_SCORE = env.int('UGC_DEFAULT_TRUST_SCORE', default=0)
UGC_DEFAULT_REPORTER_LEVEL = env('UGC_DEFAULT_REPORTER_LEVEL', default='NEW_USER')
UGC_VERIFIED_DAILY_UPLOAD_LIMIT = env.int('UGC_VERIFIED_DAILY_UPLOAD_LIMIT', default=10)
UGC_TRUSTED_DAILY_UPLOAD_LIMIT = env.int('UGC_TRUSTED_DAILY_UPLOAD_LIMIT', default=50)
UGC_ADMIN_DAILY_UPLOAD_LIMIT = env.int('UGC_ADMIN_DAILY_UPLOAD_LIMIT', default=100)
ADS_WHATSAPP_PHONE = env('ADS_WHATSAPP_PHONE', default='')
ENABLE_PROMETHEUS_METRICS = env.bool('ENABLE_PROMETHEUS_METRICS', default=False)
PROMETHEUS_SCRAPE_TOKEN_FILE = env('PROMETHEUS_SCRAPE_TOKEN_FILE', default='/run/secrets/prometheus_scrape_token')
UGC_TRUST_STEP = env.int('UGC_TRUST_STEP', default=10)
UGC_TRUSTED_SCORE_THRESHOLD = env.int('UGC_TRUSTED_SCORE_THRESHOLD', default=50)
UGC_DUPLICATE_WINDOW_HOURS = env.int('UGC_DUPLICATE_WINDOW_HOURS', default=168)
UGC_DUPLICATE_REVIEW_THRESHOLD = env('UGC_DUPLICATE_REVIEW_THRESHOLD', default='0.75')
UGC_DUPLICATE_LOCATION_DELTA = env('UGC_DUPLICATE_LOCATION_DELTA', default='0.02')
UGC_DUPLICATE_CANDIDATE_LIMIT = env.int('UGC_DUPLICATE_CANDIDATE_LIMIT', default=500)
UGC_REQUIRE_BRANDED_MEDIA_BEFORE_APPROVAL = env.bool('UGC_REQUIRE_BRANDED_MEDIA_BEFORE_APPROVAL', default=False)
UGC_REVIEW_EMAIL_ENABLED = env.bool('UGC_REVIEW_EMAIL_ENABLED', default=False)
UGC_REVIEW_ALERT_EMAILS = env.list('UGC_REVIEW_ALERT_EMAILS', default=[])
UGC_ADMIN_REVIEW_BASE_URL = env('UGC_ADMIN_REVIEW_BASE_URL', default='')

ENABLE_EXTERNAL_NEWS = env.bool('ENABLE_EXTERNAL_NEWS', default=False)
ENABLE_NEWSAPI = env.bool('ENABLE_NEWSAPI', default=False)
ENABLE_GNEWS = env.bool('ENABLE_GNEWS', default=False)
ENABLE_EXTERNAL_RSS = env.bool('ENABLE_EXTERNAL_RSS', default=False)
ENABLE_MULTI_PROVIDER_FETCH = env.bool('ENABLE_MULTI_PROVIDER_FETCH', default=False)
ENABLE_LEGACY_INGESTION = env.bool('ENABLE_LEGACY_INGESTION', default=False)
YOUTUBE_FEED_MODE = env('YOUTUBE_FEED_MODE', default='')
CLIENT_YOUTUBE_CHANNEL_ID = env('CLIENT_YOUTUBE_CHANNEL_ID', default='')
CLIENT_YOUTUBE_CHANNEL_NAME = env('CLIENT_YOUTUBE_CHANNEL_NAME', default='')
ENABLE_CLIENT_YOUTUBE_ONLY = env.bool('ENABLE_CLIENT_YOUTUBE_ONLY', default=True)
YOUTUBE_CHANNEL_COOLDOWN_SECONDS = env.int('YOUTUBE_CHANNEL_COOLDOWN_SECONDS', default=600)
YOUTUBE_GLOBAL_SUSPEND_SECONDS = env.int('YOUTUBE_GLOBAL_SUSPEND_SECONDS', default=1800)
YOUTUBE_RETRY_AFTER_MAX_SECONDS = env.int('YOUTUBE_RETRY_AFTER_MAX_SECONDS', default=3600)
YOUTUBE_VIDEO_FETCH_LIMIT = env.int('YOUTUBE_VIDEO_FETCH_LIMIT', default=50)
FEED_ARTICLE_LIMIT = env.int('FEED_ARTICLE_LIMIT', default=50)
FEED_UGC_LIMIT = env.int('FEED_UGC_LIMIT', default=50)
FEED_LIVE_LIMIT = env.int('FEED_LIVE_LIMIT', default=10)
UNIFIED_FEED_CACHE_TTL_SECONDS = env.int('UNIFIED_FEED_CACHE_TTL_SECONDS', default=60)
ENABLE_SEARCH = env.bool('ENABLE_SEARCH', default=True)
SEARCH_CACHE_TTL_SECONDS = env.int('SEARCH_CACHE_TTL_SECONDS', default=300)
ENABLE_NOTIFICATIONS = env.bool('ENABLE_NOTIFICATIONS', default=True)
FIREBASE_CREDENTIALS_PATH = env('FIREBASE_CREDENTIALS_PATH', default='')
FIREBASE_CREDENTIALS_JSON = env('FIREBASE_CREDENTIALS_JSON', default='')
FIREBASE_PROJECT_ID = env('FIREBASE_PROJECT_ID', default='')
NOTIFICATION_INVALID_TOKEN_CLEANUP_ENABLED = env.bool('NOTIFICATION_INVALID_TOKEN_CLEANUP_ENABLED', default=True)
AUTOMATIC_PUBLICATION_NOTIFICATIONS = env.bool('AUTOMATIC_PUBLICATION_NOTIFICATIONS', default=True)
NOTIFICATION_QUIET_HOURS_ENABLED = env.bool('NOTIFICATION_QUIET_HOURS_ENABLED', default=True)
NOTIFICATION_DEFAULT_MAX_PER_HOUR = env.int('NOTIFICATION_DEFAULT_MAX_PER_HOUR', default=5)
NOTIFICATION_DEFAULT_MAX_PER_DAY = env.int('NOTIFICATION_DEFAULT_MAX_PER_DAY', default=25)
SLOW_REQUEST_LOG_MS = env.int('SLOW_REQUEST_LOG_MS', default=1000)
TWILIO_ACCOUNT_SID = env('TWILIO_ACCOUNT_SID', default='')
TWILIO_AUTH_TOKEN = env('TWILIO_AUTH_TOKEN', default='')
TWILIO_FROM_NUMBER = env('TWILIO_FROM_NUMBER', default='')

# ── Middleware ────────────────────────────────────────────────────────────────
MIDDLEWARE = [
    'apps.core.monitoring.InternalMetricsMiddleware',
    'corsheaders.middleware.CorsMiddleware',  # Must be before CommonMiddleware
    'django.middleware.common.CommonMiddleware',
    'django_prometheus.middleware.PrometheusBeforeMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'csp.middleware.CSPMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',    # Serve static files efficiently
    'apps.core.middleware.RequestTracingMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'django_prometheus.middleware.PrometheusAfterMiddleware',
]

ROOT_URLCONF = 'config.urls'
WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

# ── Templates ─────────────────────────────────────────────────────────────────
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

# ── Database ──────────────────────────────────────────────────────────────────
def _database_config():
    database_url = env('DATABASE_URL', default='').strip()
    if database_url:
        if dj_database_url is None:
            raise ImproperlyConfigured('dj-database-url is required when DATABASE_URL is set')
        return dj_database_url.parse(database_url, conn_max_age=600)

    if not DEBUG and not _IS_DEV_SETTINGS and not _IS_TEST_SETTINGS:
        raise ImproperlyConfigured('DATABASE_URL environment variable is required in production')

    return {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': env('DB_NAME', default='incite_db'),
        'USER': env('DB_USER', default='incite_user'),
        'PASSWORD': env('DB_PASSWORD', default=''),
        'HOST': env('DB_HOST', default='localhost'),
        'PORT': env('DB_PORT', default='5432'),
        'OPTIONS': {
            'connect_timeout': 30,
        },
        'CONN_MAX_AGE': 300,
    }


DATABASES = {
    'default': _database_config()
}

# ── Cache — Redis ─────────────────────────────────────────────────────────────
CACHES = {
    'default': {
        'BACKEND': 'django_redis.cache.RedisCache',
        'LOCATION': env('REDIS_URL', default='redis://localhost:6379/0'),
        'OPTIONS': {
            'CLIENT_CLASS': 'django_redis.client.DefaultClient',
            'SOCKET_CONNECT_TIMEOUT': 5,
            'SOCKET_TIMEOUT': 5,
            'RETRY_ON_TIMEOUT': True,
            'MAX_CONNECTIONS': 1000,
            'COMPRESSOR': 'django_redis.compressors.zlib.ZlibCompressor',
        },
        'KEY_PREFIX': 'incite',
        'TIMEOUT': 300,             # Default 5 min TTL
    }
}

# Redis auth helper (used by external exporters/clients)
REDIS_PASSWORD = env('REDIS_PASSWORD', default='')

SESSION_ENGINE = 'django.contrib.sessions.backends.cache'
SESSION_CACHE_ALIAS = 'default'

# ── Celery (optional) ───────────────────────────────────────────────────────
# Provide sensible defaults when Celery/Kombu are not installed so Django
# management commands (checks, etc.) can run in lightweight developer
# environments without the full worker stack.
CELERY_BROKER_URL = env('CELERY_BROKER_URL', default='redis://localhost:6379/1')
CELERY_RESULT_BACKEND = env('CELERY_RESULT_BACKEND', default='redis://localhost:6379/2')
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = 'Asia/Kolkata'
CELERY_BEAT_SCHEDULER = 'django_celery_beat.schedulers:DatabaseScheduler'
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_TIME_LIMIT = 300        # Kill tasks running > 5 min (safety net)
CELERY_TASK_SOFT_TIME_LIMIT = 240   # Graceful shutdown warning at 4 min
CELERY_TASK_DEFAULT_QUEUE = 'default'
ANALYTICS_PROFILE_REBUILD_EVENT_LIMIT = env.int('ANALYTICS_PROFILE_REBUILD_EVENT_LIMIT', default=50000)
ANALYTICS_RETENTION_DELETE_ENABLED = env.bool('ANALYTICS_RETENTION_DELETE_ENABLED', default=False)
ANALYTICS_EVENT_RETENTION_DAYS = env.int('ANALYTICS_EVENT_RETENTION_DAYS', default=185)
READING_HISTORY_RETENTION_DAYS = env.int('READING_HISTORY_RETENTION_DAYS', default=90)
ANALYTICS_HOURLY_RETENTION_DAYS = env.int('ANALYTICS_HOURLY_RETENTION_DAYS', default=90)
ANALYTICS_SUMMARY_RETENTION_DAYS = env.int('ANALYTICS_SUMMARY_RETENTION_DAYS', default=365)
ANALYTICS_RETENTION_BATCH_SIZE = env.int('ANALYTICS_RETENTION_BATCH_SIZE', default=500)
ANALYTICS_RETENTION_MAX_ROWS = env.int('ANALYTICS_RETENTION_MAX_ROWS', default=5000)
ANALYTICS_RETENTION_MAX_SECONDS = env.int('ANALYTICS_RETENTION_MAX_SECONDS', default=60)

if _HAS_CELERY:
    # Celery Beat schedule for periodic tasks
    CELERY_BEAT_SCHEDULE = {
        'fetch-external-news': {
            'task': 'apps.articles.tasks.fetch_external_news',
            'schedule': crontab(minute='*/15'),
            'options': {'expires': 840},
        },
        'publish-scheduled-articles': {
            'task': 'apps.articles.tasks.publish_scheduled_articles',
            'schedule': crontab(),
            'options': {'expires': 55},
        },
        'flush-expired-tokens': {
            'task': 'apps.accounts.tasks.flush_expired_tokens',
            'schedule': crontab(hour=2, minute=0),
        },
        'sync-view-counts': {
            'task': 'apps.analytics.tasks.sync_view_counts_to_db',
            'schedule': crontab(minute='*/10'),
        },
        'fetch-live-news': {
            'task': 'apps.articles.tasks.fetch_live_news',
            'schedule': crontab(minute='*/2'),
            'options': {'expires': 540},
        },
        'fetch-regional-rss': {
            'task': 'apps.articles.tasks.fetch_regional_rss_news',
            'schedule': crontab(minute='*/5'),
            'options': {'expires': 240},
        },
        'refresh-trending': {
            'task': 'apps.articles.tasks.refresh_trending',
            'schedule': crontab(minute='*/10'),
            'options': {'expires': 540},
        },
        'refresh-trending-videos': {
            'task': 'apps.articles.tasks.refresh_trending_videos',
            'schedule': crontab(minute='*/30'),
            'options': {'expires': 1700},
        },
        'compute-daily-stats': {
            'task': 'apps.analytics.tasks.compute_daily_stats',
            'schedule': crontab(hour=0, minute=30),
        },
        'decay-user-preferences': {
            'task': 'apps.analytics.tasks.decay_user_preferences',
            'schedule': crontab(hour=3, minute=0, day_of_week=0),
        },
        'aggregate-analytics-events-hourly': {
            'task': 'apps.analytics.tasks.aggregate_analytics_events',
            'schedule': crontab(minute=20),
            'args': ('hour', 25),
            'options': {'expires': 300},
        },
        'refresh-live-trends': {
            'task': 'apps.analytics.tasks.refresh_live_trends',
            'schedule': crontab(minute='*/5'),
            'args': (['5m', '15m', '30m', '1h', '6h', '24h'], 50),
            'options': {'expires': 240},
        },
        'rebuild-interest-profiles-nightly': {
            'task': 'apps.analytics.tasks.rebuild_interest_profiles',
            'schedule': crontab(hour=2, minute=40),
            'args': (30, ANALYTICS_PROFILE_REBUILD_EVENT_LIMIT),
            'options': {'expires': 1800},
        },
        'purge-old-analytics-events': {
            'task': 'apps.analytics.tasks.purge_old_analytics_events',
            'schedule': crontab(hour=4, minute=40),
            'args': (),
            'options': {'expires': 3600},
        },
        'anonymize-search-logs': {
            'task': 'apps.search.tasks.anonymize_old_search_logs',
            'schedule': crontab(hour=1, minute=0),
        },
        'send-scheduled-notifications': {
            'task': 'apps.notifications.tasks.send_scheduled_notifications',
            'schedule': crontab(minute='*/1'),
            'options': {'expires': 55},
        },
        'tts-cleanup-daily': {
            'task': 'apps.articles.tasks.tts_cleanup',
            'schedule': crontab(hour=3, minute=0),
            'args': (7,),
        },
        'tts-metrics-aggregate-daily': {
            'task': 'apps.articles.tasks.aggregate_tts_metrics',
            'schedule': crontab(hour=3, minute=30),
            'args': (),
        },
        'ugc-expired-otp-cleanup-hourly': {
            'task': 'apps.ugc.tasks.cleanup_expired_otps_task',
            'schedule': crontab(minute=15),
            'args': (),
        },
    }

    # Celery queues for prioritization
    CELERY_TASK_QUEUES = (
        Queue('default', Exchange('default', type='direct'), routing_key='default'),
        Queue('high_priority', Exchange('high_priority', type='direct'), routing_key='high_priority'),
    )

    # Default routes — we will pass queue explicitly from views when enqueueing
    CELERY_TASK_ROUTES = {
        'apps.articles.tasks.generate_tts_task': {'queue': 'default'},
        'apps.ugc.tasks.send_otp_sms_task': {'queue': SMS_TASK_QUEUE},
        'apps.ugc.tasks.cleanup_expired_otps_task': {'queue': 'default'},
    }
else:
    CELERY_BEAT_SCHEDULE = {}
    CELERY_TASK_QUEUES = ()
    CELERY_TASK_ROUTES = {}

# ── DRF — Django REST Framework ──────────────────────────────────────────────



TREND_DETECTION_WEIGHTS = {
    'article_open': env.float('TREND_WEIGHT_ARTICLE_OPEN', default=5.0),
    'article_impression': env.float('TREND_WEIGHT_ARTICLE_IMPRESSION', default=1.0),
    'read_completion': env.float('TREND_WEIGHT_READ_COMPLETION', default=6.0),
    'bookmark': env.float('TREND_WEIGHT_BOOKMARK', default=7.0),
    'share': env.float('TREND_WEIGHT_SHARE', default=9.0),
    'reaction': env.float('TREND_WEIGHT_REACTION', default=3.0),
    'recommendation_click': env.float('TREND_WEIGHT_RECOMMENDATION_CLICK', default=4.0),
    'recommendation_impression': env.float('TREND_WEIGHT_RECOMMENDATION_IMPRESSION', default=0.5),
    'recommendation_dwell': env.float('TREND_WEIGHT_RECOMMENDATION_DWELL', default=2.0),
    'notification_opened': env.float('TREND_WEIGHT_NOTIFICATION_OPENED', default=4.0),
    'notification_delivered': env.float('TREND_WEIGHT_NOTIFICATION_DELIVERED', default=0.25),
    'search_query': env.float('TREND_WEIGHT_SEARCH_QUERY', default=2.0),
    'freshness': env.float('TREND_WEIGHT_FRESHNESS', default=1.5),
    'acceleration': env.float('TREND_WEIGHT_ACCELERATION', default=2.0),
    'editorial_boost': env.float('TREND_WEIGHT_EDITORIAL_BOOST', default=3.0),
}
TREND_BREAKING_SCORE_THRESHOLD = env.float('TREND_BREAKING_SCORE_THRESHOLD', default=20.0)
TREND_RECOMMENDATION_WEIGHT = env.float('TREND_RECOMMENDATION_WEIGHT', default=0.05)

AD_DECISION_WEIGHTS = {
    'location_relevance': env.float('AD_DECISION_LOCATION_RELEVANCE', default=4.0),
    'interest_relevance': env.float('AD_DECISION_INTEREST_RELEVANCE', default=2.0),
    'language_relevance': env.float('AD_DECISION_LANGUAGE_RELEVANCE', default=1.0),
    'historical_ctr': env.float('AD_DECISION_HISTORICAL_CTR', default=2.5),
    'campaign_priority': env.float('AD_DECISION_CAMPAIGN_PRIORITY', default=1.0),
    'freshness': env.float('AD_DECISION_FRESHNESS', default=0.5),
    'pacing': env.float('AD_DECISION_PACING', default=1.5),
    'frequency_penalty': env.float('AD_DECISION_FREQUENCY_PENALTY', default=3.0),
}
ADS_FREQUENCY_HOURLY_CAP = env.int('ADS_FREQUENCY_HOURLY_CAP', default=4)
ADS_EXPOSURE_TTL_SECONDS = env.int('ADS_EXPOSURE_TTL_SECONDS', default=86400)
ADS_REQUIRE_EXPOSURE_IDS = env.bool('ADS_REQUIRE_EXPOSURE_IDS', default=False)
ADS_FREQUENCY_DAILY_CAP = env.int('ADS_FREQUENCY_DAILY_CAP', default=20)
ADS_CAMPAIGN_DAILY_IMPRESSION_CAP = env.int('ADS_CAMPAIGN_DAILY_IMPRESSION_CAP', default=0)

AI_RANKING_WEIGHTS = {
    'enabled': env.bool('AI_RANKING_ENABLED', default=True),
    'ai_weight': env.float('AI_RANKING_AI_WEIGHT', default=1.0),
    'category_affinity': env.float('AI_RANKING_CATEGORY_AFFINITY', default=3.0),
    'location_affinity': env.float('AI_RANKING_LOCATION_AFFINITY', default=2.5),
    'language_match': env.float('AI_RANKING_LANGUAGE_MATCH', default=1.0),
    'freshness': env.float('AI_RANKING_FRESHNESS', default=2.0),
    'trending': env.float('AI_RANKING_TRENDING', default=1.5),
    'editorial_priority': env.float('AI_RANKING_EDITORIAL_PRIORITY', default=1.0),
    'breaking_boost': env.float('AI_RANKING_BREAKING_BOOST', default=2.0),
    'featured_boost': env.float('AI_RANKING_FEATURED_BOOST', default=1.2),
    'notification_engagement': env.float('AI_RANKING_NOTIFICATION_ENGAGEMENT', default=1.0),
    'search_engagement': env.float('AI_RANKING_SEARCH_ENGAGEMENT', default=0.8),
    'historical_ctr': env.float('AI_RANKING_HISTORICAL_CTR', default=2.0),
}

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_RENDERER_CLASSES': [
        'apps.core.renderers.UnifiedJSONRenderer',  # Custom envelope renderer
    ],
    'DEFAULT_PAGINATION_CLASS': 'apps.core.pagination.CursorPagination',
    'PAGE_SIZE': 20,
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ],
    'DEFAULT_THROTTLE_CLASSES': [
        'apps.core.throttles.AnonRateThrottle',
        'apps.core.throttles.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': env('DRF_THROTTLE_ANON', default='2000/hour'),
        'user': env('DRF_THROTTLE_USER', default='10000/hour'),
        'login': env('DRF_THROTTLE_LOGIN', default='5/min'),
        'token_refresh': env('DRF_THROTTLE_TOKEN_REFRESH', default='30/min'),
        'ads_booking': env('DRF_THROTTLE_ADS_BOOKING', default='5/hour'),
        'feedback': env('DRF_THROTTLE_FEEDBACK', default='5/hour'),
        'ads_event': env('DRF_THROTTLE_ADS_EVENT', default='120/min'),
        'recommendation_tracking': env('DRF_THROTTLE_RECOMMENDATION_TRACKING', default='120/min'),
        'search': env('DRF_THROTTLE_SEARCH', default='120/min'),
        'analytics_event': env('DRF_THROTTLE_ANALYTICS_EVENT', default='240/min'),
        'article_reaction': env('DRF_THROTTLE_ARTICLE_REACTION', default='60/min'),
        'article_comment_create': env('DRF_THROTTLE_ARTICLE_COMMENT_CREATE', default='20/hour'),
        'article_comment_edit': env('DRF_THROTTLE_ARTICLE_COMMENT_EDIT', default='30/hour'),
        'article_comment_report': env('DRF_THROTTLE_ARTICLE_COMMENT_REPORT', default='10/hour'),
        'guest_report_device': env('DRF_THROTTLE_GUEST_REPORT_DEVICE', default='10/hour'),
        'poll_vote': env('DRF_THROTTLE_POLL_VOTE', default='30/hour'),
        'tts': env('DRF_THROTTLE_TTS', default='10/hour'),
        'account_deletion': env('DRF_THROTTLE_ACCOUNT_DELETION', default='10/hour'),
    },
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'EXCEPTION_HANDLER': 'apps.core.exceptions.custom_exception_handler',
    # The production path has one trusted edge proxy (nginx/Render). DRF uses
    # the right-most forwarded address so client-supplied prefixes cannot
    # evade anonymous throttles.
    'NUM_PROXIES': env.int('DRF_NUM_PROXIES', default=1),
}

TRUSTED_PROXY_HOPS = env.int('TRUSTED_PROXY_HOPS', default=1)

SPECTACULAR_SETTINGS = {
    'TITLE': 'VARADHI Backend API',
    'DESCRIPTION': (
        'OpenAPI documentation for VARADHI backend services.\n\n'
        'All responses are wrapped by a unified envelope at runtime: '
        '{"data": ..., "meta": ..., "errors": ...}.\n\n'
        'Frontend code generators must model this envelope and should not assume '
        'raw serializer responses at the HTTP response root.'
    ),
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    'COMPONENT_SPLIT_REQUEST': True,
    'PREPROCESSING_HOOKS': [
        'apps.core.schema_hooks.hide_legacy_admin_endpoints',
    ],
    'SWAGGER_UI_SETTINGS': {
        'persistAuthorization': True,
        'displayRequestDuration': True,
    },
    'ENUM_NAME_OVERRIDES': {
        'ArticleStatusEnum': [
            ('draft', 'Draft'),
            ('in_review', 'In Review'),
            ('approved', 'Approved'),
            ('scheduled', 'Scheduled'),
            ('published', 'Published'),
            ('rejected', 'Rejected'),
            ('archived', 'Archived'),
        ],
        'ArticleMediaTypeEnum': [
            ('image', 'Image'),
            ('video', 'Video'),
        ],
        'UGCMediaTypeEnum': [
            ('IMAGE', 'Image'),
            ('VIDEO', 'Video'),
            ('SHORT_VIDEO', 'Short Video'),
        ],
        'NotificationStatusEnum': [
            ('pending', 'Pending'),
            ('processing', 'Processing'),
            ('sent', 'Sent'),
            ('failed', 'Failed'),
            ('partial', 'Partially Sent'),
        ],
        'NotificationDeliveryStatusEnum': [
            ('success', 'Delivered'),
            ('failed', 'Failed'),
            ('invalid_token', 'Invalid Token'),
        ],
        'NotificationTypeEnum': [
            ('breaking', 'Breaking News'),
            ('local', 'Local News'),
            ('alert', 'Important Alert'),
            ('festival', 'Festival Greeting'),
            ('promotion', 'Promotional Update'),
        ],
        'UGCSubmissionStatusEnum': [
            ('PENDING', 'Pending'),
            ('PENDING_REVIEW', 'Pending Review'),
            ('UNDER_REVIEW', 'Under Review'),
            ('APPROVED', 'Approved'),
            ('REJECTED', 'Rejected'),
            ('FLAGGED', 'Flagged'),
        ],
        'AdBannerTypeEnum': [
            ('banner', 'Banner Image'),
            ('interstitial', 'Full Screen Interstitial'),
            ('native', 'Native Feed Ad'),
            ('video', 'Video Ad'),
            ('poster', 'Poster Ad'),
            ('sponsored_card', 'Sponsored Card'),
            ('breaking_strip', 'Breaking Strip'),
            ('local_listing', 'Local Listing'),
            ('full_screen', 'Full Screen'),
            ('bottom_sticky', 'Bottom Sticky'),
        ],
        'AdTargetScopeEnum': [
            ('global', 'Global'),
            ('area', 'Area'),
        ],
        'AdvertisementTypeEnum': [
            ('local', 'Local Advertisement'),
            ('main', 'Main Advertisement'),
        ],
        'AdvertisementBookingStatusEnum': [
            ('pending', 'Pending'),
            ('contacted', 'Contacted'),
            ('approved', 'Approved'),
            ('rejected', 'Rejected'),
        ],
        'UGCReportStatusEnum': [
            ('PENDING', 'Pending'),
            ('REVIEWED', 'Reviewed'),
            ('DISMISSED', 'Dismissed'),
        ],
        'RewardTransactionStatusEnum': [
            ('SUCCESS', 'Success'),
            ('REVERSED', 'Reversed'),
            ('FAILED', 'Failed'),
        ],
        'ReactionTypeEnum': [
            ('like', 'Like'),
            ('dislike', 'Dislike'),
        ],
        'ArticleCommentStatusEnum': [
            ('pending', 'Pending'),
            ('published', 'Published'),
            ('held', 'Held'),
            ('rejected', 'Rejected'),
            ('hidden', 'Hidden'),
            ('deleted', 'Deleted'),
        ],
        'ArticleCommentReportStatusEnum': [
            ('pending', 'Pending'),
            ('reviewed', 'Reviewed'),
            ('dismissed', 'Dismissed'),
        ],
        'RewardPayoutStatusEnum': [
            ('PENDING', 'Pending'),
            ('APPROVED', 'Approved'),
            ('PAID', 'Paid'),
            ('REJECTED', 'Rejected'),
            ('CANCELLED', 'Cancelled'),
        ],
    },
    'SWAGGER_UI_DIST': 'SIDECAR',
    'SWAGGER_UI_FAVICON_HREF': 'SIDECAR',
    'REDOC_DIST': 'SIDECAR',
    'APPEND_COMPONENTS': {
        'securitySchemes': {
            'BearerAuth': {
                'type': 'http',
                'scheme': 'bearer',
                'bearerFormat': 'JWT',
            }
        },
        'examples': {
            'ValidationError400': {
                'summary': '400 validation error envelope',
                'value': {
                    'data': None,
                    'meta': {},
                    'errors': {
                        'code': 400,
                        'message': 'Validation error',
                        'details': {'field': ['This field is required.']},
                    },
                },
            },
            'Unauthenticated401': {
                'summary': '401 unauthenticated envelope',
                'value': {
                    'data': None,
                    'meta': {},
                    'errors': {
                        'code': 401,
                        'message': 'Authentication credentials were not provided.',
                        'details': {'detail': 'Authentication credentials were not provided.'},
                    },
                },
            },
            'Forbidden403': {
                'summary': '403 forbidden envelope',
                'value': {
                    'data': None,
                    'meta': {},
                    'errors': {
                        'code': 403,
                        'message': 'You do not have permission to perform this action.',
                        'details': {'detail': 'You do not have permission to perform this action.'},
                    },
                },
            },
            'NotFound404': {
                'summary': '404 not found envelope',
                'value': {
                    'data': None,
                    'meta': {},
                    'errors': {
                        'code': 404,
                        'message': 'Not found.',
                        'details': {'detail': 'Not found.'},
                    },
                },
            },
            'Throttled429': {
                'summary': '429 throttled envelope',
                'value': {
                    'data': None,
                    'meta': {},
                    'errors': {
                        'code': 429,
                        'message': 'Request was throttled.',
                        'details': {'detail': 'Request was throttled.'},
                    },
                },
            },
            'ServerError500': {
                'summary': '500 server error envelope',
                'value': {
                    'data': None,
                    'meta': {},
                    'errors': {
                        'code': 500,
                        'message': 'Internal server error',
                        'details': {},
                    },
                },
            },
        },
    },
    'SECURITY': [{'BearerAuth': []}],
}

# ── JWT Configuration ─────────────────────────────────────────────────────────

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=env.int('JWT_ACCESS_TOKEN_LIFETIME_MINUTES', default=15)),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=env.int('JWT_REFRESH_TOKEN_LIFETIME_DAYS', default=7)),
    'ROTATE_REFRESH_TOKENS': True,           # New refresh token on every use
    'BLACKLIST_AFTER_ROTATION': True,        # Old refresh token invalidated
    'UPDATE_LAST_LOGIN': True,
    'ALGORITHM': 'HS256',
    'SIGNING_KEY': env('JWT_SIGNING_KEY', default='').strip() or SECRET_KEY,
    'AUTH_HEADER_TYPES': ('Bearer',),
    'AUTH_TOKEN_CLASSES': ('rest_framework_simplejwt.tokens.AccessToken',),
    'TOKEN_TYPE_CLAIM': 'token_type',
    'JTI_CLAIM': 'jti',
    'SLIDING_TOKEN_REFRESH_EXP_CLAIM': 'refresh_exp',
}

# Optional: store JWTs in secure cookies for browser flows (opt-in)
JWT_USE_COOKIES = env.bool('JWT_USE_COOKIES', default=False)
JWT_ACCESS_COOKIE_NAME = env('JWT_ACCESS_COOKIE_NAME', default='access')
JWT_REFRESH_COOKIE_NAME = env('JWT_REFRESH_COOKIE_NAME', default='refresh')
JWT_COOKIE_SECURE = env.bool('JWT_COOKIE_SECURE', default=True)
JWT_COOKIE_SAMESITE = env('JWT_COOKIE_SAMESITE', default='Lax')

# If you want cookie support, add to SIMPLE_JWT:
if JWT_USE_COOKIES:
    SIMPLE_JWT['AUTH_COOKIE'] = JWT_ACCESS_COOKIE_NAME
    SIMPLE_JWT['AUTH_COOKIE_REFRESH'] = JWT_REFRESH_COOKIE_NAME
    SIMPLE_JWT['AUTH_COOKIE_SECURE'] = JWT_COOKIE_SECURE
    SIMPLE_JWT['AUTH_COOKIE_SAMESITE'] = JWT_COOKIE_SAMESITE


# ── AWS S3 Storage ────────────────────────────────────────────────────────────

AWS_ACCESS_KEY_ID = env('AWS_ACCESS_KEY_ID', default='')

AWS_SECRET_ACCESS_KEY = env('AWS_SECRET_ACCESS_KEY', default='')

AWS_STORAGE_BUCKET_NAME = env('AWS_STORAGE_BUCKET_NAME', default='')

AWS_S3_REGION_NAME = env('AWS_S3_REGION_NAME', default='ap-south-1')
AWS_REGION = env('AWS_REGION', default=AWS_S3_REGION_NAME)

AWS_CLOUDFRONT_DOMAIN = env('AWS_CLOUDFRONT_DOMAIN', default='')

AWS_S3_CUSTOM_DOMAIN = env('AWS_S3_CUSTOM_DOMAIN', default=AWS_CLOUDFRONT_DOMAIN)

AWS_S3_FILE_OVERWRITE = False

AWS_DEFAULT_ACL = None

AWS_QUERYSTRING_AUTH = False

AWS_S3_OBJECT_PARAMETERS = {
    'CacheControl': 'max-age=86400',
}

ARTICLE_THUMBNAIL_UPLOAD_MAX_BYTES = env.int(
    'ARTICLE_THUMBNAIL_UPLOAD_MAX_BYTES',
    default=5 * 1024 * 1024,
)

ARTICLE_THUMBNAIL_UPLOAD_EXPIRES_SECONDS = env.int(
    'ARTICLE_THUMBNAIL_UPLOAD_EXPIRES_SECONDS',
    default=300,
)

# ── Static & Media ────────────────────────────────────────────────────────────

STATIC_URL = '/static/'

STATIC_ROOT = BASE_DIR / 'staticfiles'
WHITENOISE_MANIFEST_STRICT = env.bool('WHITENOISE_MANIFEST_STRICT', default=False)

MEDIA_ROOT = BASE_DIR / 'media'

if MEDIA_PROVIDER.lower() == 's3':
    _default_storage_backend = 'storages.backends.s3boto3.S3Boto3Storage'
    MEDIA_URL = env(
        'MEDIA_URL',
        default=(f'https://{AWS_S3_CUSTOM_DOMAIN}/' if AWS_S3_CUSTOM_DOMAIN else '/media/'),
    )
else:
    _default_storage_backend = 'django.core.files.storage.FileSystemStorage'
    MEDIA_URL = env('MEDIA_URL', default='/media/')

STORAGES = {
    'default': {
        'BACKEND': _default_storage_backend,
    },
    'staticfiles': {
        'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage',
    },
}

# ── Internationalization ──────────────────────────────────────────────────────
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True

# ── Password Validators ───────────────────────────────────────────────────────
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 8}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher',
    'django.contrib.auth.hashers.ScryptPasswordHasher',
]

# ── Logging ───────────────────────────────────────────────────────────────────

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'filters': {
        'request_context': {
            '()': 'apps.core.logging.RequestContextFilter'
        }
    },
    'formatters': {
        'verbose': {
            'format': '[{asctime}] {levelname} {name} {process:d} {thread:d} — {message}',
            'style': '{',
        },
        'simple': {
            'format': '[{asctime}] {levelname} — {message}',
            'style': '{',
        },
        'json': {
            '()': 'pythonjsonlogger.jsonlogger.JsonFormatter',
            'fmt': '%(asctime)s %(levelname)s %(name)s %(message)s %(request_id)s %(trace_id)s %(user_id)s %(path)s %(method)s %(status_code)s %(duration_ms)s'
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'json',
            'filters': ['request_context'],
        },
    },
    'loggers': {
        'django': {'handlers': ['console'], 'level': 'WARNING'},
        'apps': {'handlers': ['console'], 'level': APP_LOG_LEVEL, 'propagate': False},
        'celery': {'handlers': ['console'], 'level': APP_LOG_LEVEL, 'propagate': False},
        'django.server': {'handlers': ['console'],'level': 'WARNING','propagate': False,},
    },
}

# ✅ Add file logging ONLY if not running in CI
if not os.getenv("GITHUB_ACTIONS"):
    import pathlib

    log_dir = BASE_DIR / 'logs'
    log_dir.mkdir(exist_ok=True)

    # Prefer concurrent rotation on platforms where file locks cause issues (Windows).
    try:
        import concurrent_log_handler  # noqa: F401
        file_handler_class = 'concurrent_log_handler.ConcurrentRotatingFileHandler'
        file_handler_kwargs = {
            'class': file_handler_class,
            'filename': log_dir / 'incite.log',
            'maxBytes': 1024 * 1024 * 10,
            'backupCount': 5,
            'formatter': 'verbose',
        }
    except Exception:
        # Fall back to a time-based rotating handler with delay to reduce lock contention
        file_handler_class = 'logging.handlers.TimedRotatingFileHandler'
        file_handler_kwargs = {
            'class': file_handler_class,
            'filename': log_dir / 'incite.log',
            'when': 'midnight',
            'backupCount': 7,
            'delay': True,
            'formatter': 'verbose',
        }

    LOGGING['handlers']['file'] = file_handler_kwargs

    LOGGING['loggers']['apps']['handlers'].append('file')
    LOGGING['loggers']['celery']['handlers'].append('file')

    # Emit a startup log entry describing the chosen logging configuration
    try:
        from apps.core.utils.logging import structured_log
        structured_log('info', 'RSS_LOGGING_CONFIG', debug=bool(DEBUG), handler=file_handler_class)
    except Exception:
        import logging as _logging
        _logging.getLogger(__name__).info('RSS_LOGGING_CONFIG debug=%s handler=%s', bool(DEBUG), file_handler_class)
    
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ── CORS ──────────────────────────────────────────────────────────────────────
LOCAL_FRONTEND_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:5000",
    "http://localhost:8000",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5000",
    "http://127.0.0.1:8000",
]


def _normalize_origin_list(origins):
    cleaned = []
    for origin in origins:
        origin = str(origin or "").strip().rstrip("/")
        if origin:
            cleaned.append(origin)
    return list(dict.fromkeys(cleaned))


# ADMIN_FRONTEND_ORIGIN = env("ADMIN_FRONTEND_ORIGIN", default="https://varadhiadmin.netlify.app")

ADMIN_FRONTEND_ORIGIN = env.list(
    "ADMIN_FRONTEND_ORIGIN",
    default=["https://varadhiadmin.netlify.app"],
)

# In production this must stay False.
CORS_ALLOW_ALL_ORIGINS = env.bool("CORS_ALLOW_ALL_ORIGINS", default=False)

# Safety: never allow wildcard CORS in production.
if not DEBUG:
    CORS_ALLOW_ALL_ORIGINS = False

ENV_CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=[])

CORS_ALLOWED_ORIGINS = _normalize_origin_list(
    (LOCAL_FRONTEND_ORIGINS if DEBUG else [])
    + ADMIN_FRONTEND_ORIGIN
    + ENV_CORS_ALLOWED_ORIGINS
)

# JWT_USE_COOKIES=False, so credentials should be False.
CORS_ALLOW_CREDENTIALS = env.bool("CORS_ALLOW_CREDENTIALS", default=False)

if CORS_ALLOW_ALL_ORIGINS:
    CORS_ALLOWED_ORIGINS = []
    CORS_ALLOW_CREDENTIALS = False

CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^http://localhost:\d+$",
    r"^http://127\.0\.0\.1:\d+$",
] if DEBUG else []

ENV_CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

CSRF_TRUSTED_ORIGINS = _normalize_origin_list(
    (LOCAL_FRONTEND_ORIGINS if DEBUG else [])
    + ADMIN_FRONTEND_ORIGIN
    + ENV_CSRF_TRUSTED_ORIGINS
)

CORS_ALLOW_HEADERS = [
    "accept",
    "accept-encoding",
    "authorization",
    "content-type",
    "dnt",
    "origin",
    "user-agent",
    "x-csrftoken",
    "x-requested-with",
    "x-app-version",
    "x-device-id",
    "x-installation-secret",
    "x-platform",
]

CORS_ALLOW_METHODS = [
    "DELETE",
    "GET",
    "OPTIONS",
    "PATCH",
    "POST",
    "PUT",
]

# ── YouTube API Key ─────────────────────────────────────────────────────────
# External API keys for news ingestion and YouTube. Use `None` when not set
# so callers can distinguish between empty-string and absent values.
NEWS_API_KEY = env('NEWS_API_KEY', default=None)
GNEWS_API_KEY = env('GNEWS_API_KEY', default=None)
YOUTUBE_API_KEY = env('YOUTUBE_API_KEY', default=None)

# Control verbose RSS/item-level logs in ingestion tasks. Defaults to False in prod.
RSS_VERBOSE_LOGS = env.bool('RSS_VERBOSE_LOGS', default=False)

# Backwards-compatible alias and new canonical name for verbose RSS logs
# Prefer `RSS_VERBOSE_LOGGING` across the codebase; keep old name for compatibility.
RSS_VERBOSE_LOGGING = env.bool('RSS_VERBOSE_LOGGING', default=RSS_VERBOSE_LOGS)

# Optional: region-based filter used by `fetch_external_news` to keep only
# articles mentioning the provided regions (case-insensitive). Set to `None`
# to disable filtering. Example targets: Telangana and Andhra Pradesh.
NEWS_REGION_FILTER = [
    'telangana',
    'andhra pradesh',
    'andhra',
    'hyderabad',
    'visakhapatnam',
    'vizag',
    'vijayawada',
    'warangal',
    'guntur',
    'nellore',
    'tirupati',
]

# Validate SECRET_KEY and provide a generated development key when appropriate.
# In production (DEBUG=False) we require a strong DJANGO_SECRET_KEY to be present.
if not SECRET_KEY:
    if DEBUG or _IS_DEV_SETTINGS or _IS_TEST_SETTINGS:
        # Generate an ephemeral strong key for local development to avoid
        # hardcoding weak defaults into the repo.
        SECRET_KEY = secrets.token_urlsafe(50)
    else:
        raise ImproperlyConfigured('DJANGO_SECRET_KEY environment variable is required in production')

# Reject obviously weak keys in production
if not DEBUG and not _IS_DEV_SETTINGS and not _IS_TEST_SETTINGS:
    if 'django-insecure' in SECRET_KEY or len(SECRET_KEY) < 50:
        raise ImproperlyConfigured('DJANGO_SECRET_KEY is too weak; provide a secure secret key')

# ── Security Hardening Defaults (override per-env as needed) ────────────────
SECURE_SSL_REDIRECT = env.bool('SECURE_SSL_REDIRECT', default=not DEBUG)
SESSION_COOKIE_SECURE = env.bool('SESSION_COOKIE_SECURE', default=True)
CSRF_COOKIE_SECURE = env.bool('CSRF_COOKIE_SECURE', default=True)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = env('SESSION_COOKIE_SAMESITE', default='Lax')
CSRF_COOKIE_SAMESITE = env('CSRF_COOKIE_SAMESITE', default='Lax')
SECURE_HSTS_SECONDS = env.int('SECURE_HSTS_SECONDS', default=31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env.bool('SECURE_HSTS_INCLUDE_SUBDOMAINS', default=True)
SECURE_HSTS_PRELOAD = env.bool('SECURE_HSTS_PRELOAD', default=True)
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

# # Content Security Policy (django-csp)
# CSP_DEFAULT_SRC = ("'self'",)
# CSP_SCRIPT_SRC = (
#     "'self'",
#     "'unsafe-inline'",
#     "'unsafe-eval'",
#     'https://www.googletagmanager.com',
#     'https://www.google-analytics.com',
# )
# CSP_STYLE_SRC = ("'self'", "'unsafe-inline'", 'https://fonts.googleapis.com')
# CSP_IMG_SRC = ("'self'", 'data:', 'https://*.cloudfront.net', 'https://*.amazonaws.com')
# CSP_FONT_SRC = ("'self'", 'https://fonts.gstatic.com')

# django-csp 4.x format

CONTENT_SECURITY_POLICY = {

    "DIRECTIVES": {

        "default-src": ("'self'",),

        "script-src": (
            "'self'",
            "'unsafe-inline'",
            "'unsafe-eval'",
            "https://www.googletagmanager.com",
            "https://www.google-analytics.com",
        ),

        "style-src": (
            "'self'",
            "'unsafe-inline'",
            "https://fonts.googleapis.com",
        ),

        "img-src": (
            "'self'",
            "data:",
            "https://*.cloudfront.net",
            "https://*.amazonaws.com",
        ),

        "font-src": (
            "'self'",
            "https://fonts.gstatic.com",
        ),
    }
}
