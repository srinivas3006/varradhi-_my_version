from django.core.checks import run_checks
from django.test import override_settings


def _ids(messages):
    return {message.id for message in messages}


@override_settings(
    DEBUG=False,
    SECRET_KEY='x' * 64,
    ALLOWED_HOSTS=['api.example.com'],
    ENABLE_CLIENT_YOUTUBE_ONLY=True,
    CLIENT_YOUTUBE_CHANNEL_ID='',
    MEDIA_PROVIDER='local',
)
def test_deployment_check_requires_client_youtube_channel():
    messages = run_checks()

    assert 'incite.E003' in _ids(messages)


@override_settings(
    DEBUG=False,
    SECRET_KEY='x' * 64,
    ALLOWED_HOSTS=['api.example.com'],
    ENABLE_CLIENT_YOUTUBE_ONLY=True,
    CLIENT_YOUTUBE_CHANNEL_ID='CLIENT_CHAN',
    CACHES={'default': {'BACKEND': 'django_redis.cache.RedisCache', 'LOCATION': 'redis://redis:6379/0'}},
    CELERY_BROKER_URL='redis://redis:6379/1',
    CELERY_RESULT_BACKEND='redis://redis:6379/2',
    MEDIA_PROVIDER='s3',
    AWS_STORAGE_BUCKET_NAME='incite-media',
    ENABLE_NOTIFICATIONS=True,
    FIREBASE_CREDENTIALS_PATH='/run/secrets/firebase.json',
    STORAGES={
        'default': {'BACKEND': 'storages.backends.s3boto3.S3Boto3Storage'},
        'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
    },
)
def test_deployment_check_accepts_required_production_settings():
    messages = run_checks()

    assert not ({'incite.E001', 'incite.E002', 'incite.E003'} & _ids(messages))


@override_settings(DEBUG=True, ENVIRONMENT='production')
def test_deployment_check_rejects_debug_in_production_mode():
    messages = run_checks()

    assert 'incite.E004' in _ids(messages)


@override_settings(
    DEBUG=False,
    SECRET_KEY='x' * 64,
    ALLOWED_HOSTS=['api.example.com'],
    ENABLE_CLIENT_YOUTUBE_ONLY=False,
    CACHES={'default': {'BACKEND': 'django_redis.cache.RedisCache', 'LOCATION': 'redis://redis:6379/0'}},
    CELERY_BROKER_URL='redis://redis:6379/1',
    CELERY_RESULT_BACKEND='redis://redis:6379/2',
    MEDIA_PROVIDER='s3',
    AWS_STORAGE_BUCKET_NAME='',
)
def test_deployment_check_requires_s3_bucket():
    messages = run_checks()

    assert 'incite.E005' in _ids(messages)


@override_settings(
    DEBUG=False,
    SECRET_KEY='x' * 64,
    ALLOWED_HOSTS=['api.example.com'],
    ENABLE_CLIENT_YOUTUBE_ONLY=False,
    CACHES={'default': {'BACKEND': 'django_redis.cache.RedisCache', 'LOCATION': 'redis://redis:6379/0'}},
    CELERY_BROKER_URL='redis://redis:6379/1',
    CELERY_RESULT_BACKEND='redis://redis:6379/2',
    MEDIA_PROVIDER='cloudinary',
    CLOUDINARY_URL='',
    CLOUDINARY_CLOUD_NAME='',
    CLOUDINARY_API_KEY='',
    CLOUDINARY_API_SECRET='',
)
def test_deployment_check_requires_cloudinary_config():
    messages = run_checks()

    assert 'incite.E006' in _ids(messages)


@override_settings(
    DEBUG=False,
    SECRET_KEY='x' * 64,
    ALLOWED_HOSTS=['api.example.com'],
    ENABLE_CLIENT_YOUTUBE_ONLY=False,
    ENABLE_NOTIFICATIONS=True,
    FIREBASE_CREDENTIALS_PATH='',
    FIREBASE_CREDENTIALS_JSON='',
    MEDIA_PROVIDER='s3',
    AWS_STORAGE_BUCKET_NAME='incite-media',
    STORAGES={
        'default': {'BACKEND': 'storages.backends.s3boto3.S3Boto3Storage'},
        'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
    },
)
def test_deployment_check_requires_firebase_credentials_when_notifications_enabled():
    messages = run_checks()

    assert 'incite.E008' in _ids(messages)


@override_settings(
    DEBUG=False,
    SECRET_KEY='x' * 64,
    ALLOWED_HOSTS=['api.example.com'],
    ENABLE_CLIENT_YOUTUBE_ONLY=False,
    ENABLE_NOTIFICATIONS=True,
    FIREBASE_CREDENTIALS_PATH='/run/secrets/firebase.json',
    NOTIFICATION_INVALID_TOKEN_CLEANUP_ENABLED=False,
    MEDIA_PROVIDER='s3',
    AWS_STORAGE_BUCKET_NAME='incite-media',
    STORAGES={
        'default': {'BACKEND': 'storages.backends.s3boto3.S3Boto3Storage'},
        'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
    },
)
def test_deployment_check_warns_when_invalid_token_cleanup_disabled():
    messages = run_checks()

    assert 'incite.W009' in _ids(messages)
