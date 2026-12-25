from django.conf import settings
from django.core.checks import Error, Warning, register
from django.db import connection


@register()
def deployment_readiness_checks(app_configs, **kwargs):
    issues = []
    environment = (getattr(settings, 'ENVIRONMENT', '') or '').strip().lower()
    debug = bool(getattr(settings, 'DEBUG', False))
    safe_deployment_mode = bool(getattr(settings, 'SAFE_DEPLOYMENT_MODE', False))
    secret_key = getattr(settings, 'SECRET_KEY', '') or ''
    allowed_hosts = getattr(settings, 'ALLOWED_HOSTS', []) or []
    client_youtube_only = bool(getattr(settings, 'ENABLE_CLIENT_YOUTUBE_ONLY', True))
    client_channel_id = (getattr(settings, 'CLIENT_YOUTUBE_CHANNEL_ID', '') or '').strip()
    media_provider = (getattr(settings, 'MEDIA_PROVIDER', '') or '').strip().lower()
    celery_broker = getattr(settings, 'CELERY_BROKER_URL', '') or ''
    celery_backend = getattr(settings, 'CELERY_RESULT_BACKEND', '') or ''
    cache_location = (
        (getattr(settings, 'CACHES', {}) or {})
        .get('default', {})
        .get('LOCATION', '')
    )
    storages = getattr(settings, 'STORAGES', {}) or {}
    default_storage_backend = (storages.get('default', {}) or {}).get('BACKEND', '')
    aws_bucket = getattr(settings, 'AWS_STORAGE_BUCKET_NAME', '') or ''
    cloudinary_configured = bool(
        getattr(settings, 'CLOUDINARY_URL', '')
        or (
            getattr(settings, 'CLOUDINARY_CLOUD_NAME', '')
            and getattr(settings, 'CLOUDINARY_API_KEY', '')
            and getattr(settings, 'CLOUDINARY_API_SECRET', '')
        )
    )
    search_enabled = bool(getattr(settings, 'ENABLE_SEARCH', True))
    notifications_enabled = bool(getattr(settings, 'ENABLE_NOTIFICATIONS', True))
    firebase_credentials_path = (getattr(settings, 'FIREBASE_CREDENTIALS_PATH', '') or '').strip()
    firebase_credentials_json = (getattr(settings, 'FIREBASE_CREDENTIALS_JSON', '') or '').strip()
    firebase_credentials_configured = bool(firebase_credentials_json or firebase_credentials_path)
    invalid_token_cleanup_enabled = bool(getattr(settings, 'NOTIFICATION_INVALID_TOKEN_CLEANUP_ENABLED', True))
    otp_debug_mode = bool(getattr(settings, 'OTP_DEBUG_MODE', False))
    primary_sms_provider = (
        getattr(settings, 'PRIMARY_SMS_PROVIDER', '')
        or getattr(settings, 'SMS_PROVIDER', 'mock')
        or 'mock'
    ).strip().lower()
    fallback_sms_provider = (getattr(settings, 'FALLBACK_SMS_PROVIDER', '') or '').strip().lower()
    sms_providers = [name for name in (primary_sms_provider, fallback_sms_provider) if name]
    database_engine = (
        (getattr(settings, 'DATABASES', {}) or {})
        .get('default', {})
        .get('ENGINE', '')
    )
    cors_allow_all = bool(getattr(settings, 'CORS_ALLOW_ALL_ORIGINS', False))
    cors_allowed_origins = getattr(settings, 'CORS_ALLOWED_ORIGINS', []) or []
    csrf_trusted_origins = getattr(settings, 'CSRF_TRUSTED_ORIGINS', []) or []

    if debug:
        if environment in {'production', 'prod', 'staging'}:
            issues.append(Error('DEBUG must be disabled for production/staging environments.', id='incite.E004'))
        if safe_deployment_mode:
            issues.append(Error('DEBUG must be disabled when SAFE_DEPLOYMENT_MODE is enabled.', id='incite.E009'))

    if safe_deployment_mode:
        if otp_debug_mode:
            issues.append(Error('OTP_DEBUG_MODE must be disabled when SAFE_DEPLOYMENT_MODE is enabled.', id='incite.E010'))
        if primary_sms_provider == 'mock':
            issues.append(Error('SAFE_DEPLOYMENT_MODE requires PRIMARY_SMS_PROVIDER to be aws_sns or twilio.', id='incite.E015'))
        if media_provider in {'', 'local', 'mock'}:
            issues.append(Error('SAFE_DEPLOYMENT_MODE requires MEDIA_PROVIDER to be s3 or cloudinary.', id='incite.E011'))
        if not str(cache_location).startswith(('redis://', 'rediss://')):
            issues.append(Error('SAFE_DEPLOYMENT_MODE requires Redis cache configuration.', id='incite.E012'))
        if not str(celery_broker).startswith(('redis://', 'rediss://', 'amqp://')):
            issues.append(Error('SAFE_DEPLOYMENT_MODE requires a production Celery broker.', id='incite.E013'))
        if notifications_enabled and not firebase_credentials_configured:
            issues.append(Error('SAFE_DEPLOYMENT_MODE requires Firebase credentials when notifications are enabled.', id='incite.E014'))

    for sms_provider in sms_providers:
        if sms_provider not in {'aws_sns', 'twilio', 'firebase', 'mock'}:
            issues.append(Error('SMS providers must be one of aws_sns, twilio, firebase, mock.', id='incite.E016'))
        if sms_provider == 'aws_sns':
            missing = [
                name for name in ('AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_REGION')
                if not getattr(settings, name, '')
            ]
            if missing:
                issues.append(Error(f'Missing AWS SNS SMS settings: {", ".join(missing)}.', id='incite.E017'))
        if sms_provider == 'twilio':
            missing = [
                name for name in ('TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'TWILIO_FROM_NUMBER')
                if not getattr(settings, name, '')
            ]
            if missing:
                issues.append(Error(f'Missing Twilio SMS settings: {", ".join(missing)}.', id='incite.E018'))
        if sms_provider == 'firebase':
            issues.append(Error('Firebase Admin cannot deliver backend-generated SMS OTPs; use aws_sns or twilio.', id='incite.E019'))

    if debug:
        return issues

    if not secret_key or 'django-insecure' in secret_key or len(secret_key) < 50:
        issues.append(Error('Production SECRET_KEY must be strong and environment-provided.', id='incite.E001'))
    if not allowed_hosts or '*' in allowed_hosts:
        issues.append(Error('Production ALLOWED_HOSTS must be explicit.', id='incite.E002'))
    if cors_allow_all:
        issues.append(Error('Production CORS must use explicit origins, not CORS_ALLOW_ALL_ORIGINS.', id='incite.E020'))
    malformed_cors = [origin for origin in cors_allowed_origins if not str(origin).startswith(('https://', 'http://'))]
    if malformed_cors:
        issues.append(Error('CORS_ALLOWED_ORIGINS entries must be absolute HTTP(S) origins.', id='incite.E021'))
    malformed_csrf = [origin for origin in csrf_trusted_origins if not str(origin).startswith(('https://', 'http://'))]
    if malformed_csrf:
        issues.append(Error('CSRF_TRUSTED_ORIGINS entries must be absolute HTTP(S) origins.', id='incite.E022'))
    if client_youtube_only and not client_channel_id:
        issues.append(Error('CLIENT_YOUTUBE_CHANNEL_ID is required when client-only YouTube mode is enabled.', id='incite.E003'))
    if not str(cache_location).startswith('redis://') and not str(cache_location).startswith('rediss://'):
        issues.append(Warning('Production cache should use Redis.', id='incite.W001'))
    if not str(celery_broker).startswith(('redis://', 'rediss://', 'amqp://')):
        issues.append(Warning('Celery broker URL should point to a production broker.', id='incite.W002'))
    if not str(celery_backend).startswith(('redis://', 'rediss://', 'rpc://')):
        issues.append(Warning('Celery result backend should point to a production backend.', id='incite.W003'))
    if media_provider in {'', 'local', 'mock'}:
        issues.append(Warning('Production media provider should not be local/mock.', id='incite.W004'))
    if media_provider == 's3':
        if not aws_bucket:
            issues.append(Error('AWS_STORAGE_BUCKET_NAME is required when MEDIA_PROVIDER=s3.', id='incite.E005'))
        if 's3boto3' not in str(default_storage_backend).lower():
            issues.append(Warning('MEDIA_PROVIDER=s3 should use S3Boto3Storage in STORAGES.', id='incite.W005'))
    if media_provider == 'cloudinary' and not cloudinary_configured:
        issues.append(Error('Cloudinary credentials are required when MEDIA_PROVIDER=cloudinary.', id='incite.E006'))
    if media_provider not in {'local', 'mock', 's3', 'cloudinary'}:
        issues.append(Error('MEDIA_PROVIDER must be one of local, mock, s3, cloudinary.', id='incite.E007'))
    if search_enabled and 'postgresql' not in str(database_engine).lower():
        issues.append(Warning('Production search ranking requires PostgreSQL.', id='incite.W006'))
    if search_enabled and 'postgresql' in str(database_engine).lower():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm')")
                has_pg_trgm = bool(cursor.fetchone()[0])
            if not has_pg_trgm:
                issues.append(Warning('PostgreSQL extension pg_trgm should be enabled for fuzzy search.', id='incite.W007'))
        except Exception:
            issues.append(Warning('Could not verify pg_trgm extension for search.', id='incite.W008'))
    if notifications_enabled and not firebase_credentials_configured:
        issues.append(Error('Firebase credentials are required when notifications are enabled.', id='incite.E008'))
    if notifications_enabled and not invalid_token_cleanup_enabled:
        issues.append(Warning('Invalid FCM token cleanup is disabled.', id='incite.W009'))
    return issues
