import io
import os
import subprocess
import sys
from pathlib import Path

import pytest
from rest_framework.test import APIClient

from django.conf import settings
from django.core.management import call_command
from django.test import Client, override_settings
from apps.core.checks import deployment_readiness_checks
from apps.core.schema_hooks import hide_legacy_admin_endpoints


ROOT = Path(__file__).resolve().parents[2]


def _read_text(path: Path) -> str:
    return path.read_text(encoding='utf-8', errors='replace')


@pytest.mark.django_db
def test_public_health_remains_guest_accessible(settings):
    settings.MEDIA_PROVIDER = 'local'

    response = APIClient().get('/api/v1/health/')

    assert response.status_code in {200, 503}


@pytest.mark.django_db
def test_public_health_is_not_throttled_by_deploy_probes(settings):
    settings.MEDIA_PROVIDER = 'local'
    rest_framework = {
        **settings.REST_FRAMEWORK,
        'DEFAULT_THROTTLE_RATES': {
            **settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES'],
            'anon': '1/hour',
        },
    }
    settings.REST_FRAMEWORK = rest_framework

    client = APIClient()
    responses = [client.get('/api/v1/health/') for _ in range(3)]

    assert all(response.status_code in {200, 503} for response in responses)
    assert all(response.status_code != 429 for response in responses)


@pytest.mark.django_db
def test_public_health_exposes_configured_app_version(settings):
    settings.MEDIA_PROVIDER = 'local'
    settings.APP_VERSION = 'abc123'

    response = APIClient().get('/api/v1/health/')

    assert response.status_code in {200, 503}
    payload = response.json()
    assert set(payload) == {'data', 'meta', 'errors'}
    assert payload['errors'] is None
    assert payload['data']['version'] == 'abc123'


@pytest.mark.django_db
def test_public_health_uses_unknown_version_when_missing(settings):
    settings.MEDIA_PROVIDER = 'local'
    settings.APP_VERSION = ''

    response = APIClient().get('/api/v1/health/')

    assert response.status_code in {200, 503}
    data = response.json()['data']
    assert data['version'] == 'unknown'


@pytest.mark.django_db
def test_public_health_preserves_status_and_dependency_checks(settings):
    settings.MEDIA_PROVIDER = 'local'

    response = APIClient().get('/api/v1/health/')

    assert response.status_code in {200, 503}
    data = response.json()['data']
    assert data['status'] in {'ok', 'degraded'}
    assert {'database', 'cache'} <= set(data['checks'])
    if response.status_code == 200:
        assert data['status'] == 'ok'
        assert data['checks']['database'] == 'ok'
        assert data['checks']['cache'] == 'ok'


@pytest.mark.django_db
def test_detailed_system_health_rejects_guest(settings):
    settings.MEDIA_PROVIDER = 'local'

    response = APIClient().get('/api/v1/system/health/')

    assert response.status_code in {401, 403}


@pytest.mark.django_db
def test_detailed_system_health_rejects_non_admin(settings, django_user_model):
    settings.MEDIA_PROVIDER = 'local'
    user = django_user_model.objects.create_user(
        email='phase-e-user@example.com',
        password='pass12345',
        full_name='Phase E User',
    )
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.get('/api/v1/system/health/')

    assert response.status_code == 403


@pytest.mark.django_db
def test_detailed_system_health_allows_admin(settings, django_user_model):
    settings.MEDIA_PROVIDER = 'local'
    admin = django_user_model.objects.create_user(
        email='phase-e-admin@example.com',
        password='pass12345',
        full_name='Phase E Admin',
        is_admin=True,
    )
    client = APIClient()
    client.force_authenticate(user=admin)

    response = client.get('/api/v1/system/health/')

    assert response.status_code in {200, 503}
    if response.status_code == 200:
        data = response.json()['data']
        assert {'database', 'cache', 'celery', 'storage'} <= set(data['checks'])


def test_docker_and_deploy_use_same_production_requirements_file():
    dockerfile = _read_text(ROOT / 'Dockerfile')
    deploy_script = _read_text(ROOT / 'scripts' / 'deploy.sh')

    assert 'requirements/prod.txt' in dockerfile
    assert 'requirements/prod.txt' in deploy_script
    assert 'pip wheel --no-cache-dir --no-deps --wheel-dir /wheels -r requirements.txt' not in dockerfile
    assert '--no-deps' not in dockerfile


def test_env_loader_does_not_override_existing_settings_module(tmp_path, monkeypatch):
    from config.env_loader import load_env_before_settings

    (tmp_path / '.env').write_text(
        'DJANGO_SETTINGS_MODULE=config.settings.prod\n'
        'MEDIA_PROVIDER=s3\n',
        encoding='utf-8',
    )
    monkeypatch.setenv('DJANGO_SETTINGS_MODULE', 'config.settings.dev')

    load_env_before_settings(tmp_path)

    assert __import__('os').environ['DJANGO_SETTINGS_MODULE'] == 'config.settings.dev'


def test_manage_settings_flag_selects_prod_s3_storage():
    env = os.environ.copy()
    env.update({
        'DJANGO_SETTINGS_MODULE': 'config.settings.dev',
        'DJANGO_SECRET_KEY': 'x' * 64,
        'DEBUG': 'False',
        'ENVIRONMENT': 'production',
        'ALLOWED_HOSTS': 'api.varadhi.example.com',
        'MEDIA_PROVIDER': 's3',
        'AWS_STORAGE_BUCKET_NAME': 'varadhi-media-test',
        'AWS_ACCESS_KEY_ID': 'test-key',
        'AWS_SECRET_ACCESS_KEY': 'test-secret',
        'AWS_S3_REGION_NAME': 'ap-south-1',
        'EMAIL_HOST': 'smtp.example.com',
        'EMAIL_HOST_USER': 'noreply@example.com',
        'EMAIL_HOST_PASSWORD': 'password',
        'CLIENT_YOUTUBE_CHANNEL_ID': 'UCtest',
        'ENABLE_NOTIFICATIONS': 'False',
    })
    result = subprocess.run(
        [
            sys.executable,
            'manage.py',
            'shell',
            '--settings=config.settings.prod',
            '-c',
            (
                'from django.conf import settings; '
                'print(settings.SETTINGS_MODULE); '
                'print(settings.STORAGES["default"]["BACKEND"])'
            ),
        ],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert 'config.settings.prod' in result.stdout
    assert 'storages.backends.s3boto3.S3Boto3Storage' in result.stdout


def test_celery_beat_schedule_source_is_settings_only():
    celery_app_source = _read_text(ROOT / 'celery_app' / 'celery.py')

    assert 'app.conf.beat_schedule =' not in celery_app_source
    expected_tasks = {
        'fetch-external-news',
        'publish-scheduled-articles',
        'sync-view-counts',
        'fetch-live-news',
        'fetch-regional-rss',
        'refresh-trending',
        'refresh-trending-videos',
        'compute-daily-stats',
        'decay-user-preferences',
        'anonymize-search-logs',
        'send-scheduled-notifications',
        'tts-cleanup-daily',
        'tts-metrics-aggregate-daily',
        'ugc-expired-otp-cleanup-hourly',
    }
    assert expected_tasks <= set(settings.CELERY_BEAT_SCHEDULE)


def test_prometheus_config_matches_supported_runtime_targets():
    prometheus = _read_text(ROOT / 'prometheus.yml')
    env_example = _read_text(ROOT / '.env.example')

    assert 'celery_worker:9414' not in prometheus
    assert 'ENABLE_PROMETHEUS_METRICS=True' in prometheus
    assert 'ENABLE_PROMETHEUS_METRICS=False' in env_example
    assert 'internal Prometheus' in env_example


def test_ecr_deployment_pipeline_uses_immutable_images():
    workflow = _read_text(ROOT / '.github' / 'workflows' / 'deploy.yml')
    compose = _read_text(ROOT / 'docker-compose.prod.yml')
    deploy_script = _read_text(ROOT / 'scripts' / 'deploy_compose.sh')
    rollback_script = _read_text(ROOT / 'scripts' / 'rollback_compose.sh')

    assert 'aws-actions/amazon-ecr-login' in workflow
    assert 'varadhi/backend:${GITHUB_SHA}' not in workflow
    assert 'IMAGE_TAG: ${{ github.sha }}' in workflow
    assert 'docker/build-push-action' in workflow
    assert 'bash scripts/deploy_compose.sh' in workflow
    assert 'Sync deployment control files' in workflow
    assert 'install -m 0644 docker-compose.prod.yml' in workflow
    assert '${BACKEND_IMAGE:-varadhi/backend:latest}' in compose
    assert 'PREVIOUS_BACKEND_IMAGE' in deploy_script
    assert 'bash scripts/rollback_compose.sh' in deploy_script
    assert 'Rollback successful' in rollback_script


def test_production_compose_mounts_firebase_secrets_read_only():
    compose = _read_text(ROOT / 'docker-compose.prod.yml')

    assert './run/secrets:/run/secrets:ro' in compose


def test_production_container_healthcheck_handles_https_redirect():
    compose = _read_text(ROOT / 'docker-compose.prod.yml')

    assert "X-Forwarded-Proto: https" in compose
    assert 'http://localhost:8000/api/v1/health/' in compose


def test_collectstatic_service_can_repair_legacy_staticfile_ownership():
    compose = _read_text(ROOT / 'docker-compose.prod.yml')

    assert 'collectstatic:' in compose
    assert 'user: "0:0"' in compose
    assert 'collectstatic --noinput --clear' in compose
    collectstatic_block = compose.split('collectstatic:', 1)[1].split('readiness:', 1)[0]
    assert 'depends_on:' not in collectstatic_block


def test_production_settings_do_not_default_to_wildcard_cors():
    prod_settings = _read_text(ROOT / 'config' / 'settings' / 'prod.py')

    assert 'CORS_ALLOW_ALL_ORIGINS = False' in prod_settings


def test_csrf_trusted_origins_do_not_nest_admin_origin_list():
    base_settings = _read_text(ROOT / 'config' / 'settings' / 'base.py')

    assert '+ [ADMIN_FRONTEND_ORIGIN]' not in base_settings
    assert '+ ADMIN_FRONTEND_ORIGIN' in base_settings


def test_api_docs_are_private_by_default_in_production_settings():
    prod_settings = _read_text(ROOT / 'config' / 'settings' / 'prod.py')
    env_example = _read_text(ROOT / '.env.example')

    assert "API_DOCS_PUBLIC = env.bool('API_DOCS_PUBLIC', default=False)" in prod_settings
    assert 'API_DOCS_PUBLIC=False' in env_example


@override_settings(
    DEBUG=False,
    API_DOCS_PUBLIC=False,
    STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    },
)
def test_api_docs_require_staff_session_by_default_in_production(django_user_model):
    response = Client().get('/api/docs/')

    assert response.status_code == 302
    assert '/admin/login/' in response['Location']

    staff = django_user_model.objects.create_user(
        email='docs-admin@example.com',
        password='pass12345',
        full_name='Docs Admin',
        is_staff=True,
        is_admin=True,
    )
    client = Client()
    client.force_login(staff)

    response = client.get('/api/docs/')

    assert response.status_code == 200


def test_aws_server_provisioning_doc_covers_manual_setup():
    doc = _read_text(ROOT / 'docs' / 'aws_server_provisioning.md')

    required_sections = [
        'AWS Resources Checklist',
        'Server Bootstrap Guide',
        'Production Env Template',
        'GitHub Secrets Checklist',
        'IAM And Security Policy Guide',
        'RDS PostgreSQL Setup',
        'Redis Setup',
        'S3 And Media Setup',
        'Nginx And TLS Setup',
        'First Staging Deploy Runbook',
    ]
    for section in required_sections:
        assert section in doc

    assert 'EC2_HOST -> DEPLOY_HOST' in doc
    assert 'EC2_USER -> DEPLOY_USER' in doc
    assert 'EC2_SSH_KEY -> DEPLOY_SSH_KEY' in doc
    assert 'MEDIA_PROVIDER=s3' in doc
    assert '/api/v1/health/' in doc
    assert '/api/v1/system/health/' in doc


@override_settings(
    DEBUG=False,
    ENVIRONMENT='production',
    SECRET_KEY='test-secret',
    ALLOWED_HOSTS=['api.varadhi.example.com'],
    DATABASE_URL='postgresql://user:pass@db:5432/varadhi',
    REDIS_URL='redis://redis:6379/0',
    CELERY_BROKER_URL='redis://redis:6379/0',
    CELERY_RESULT_BACKEND='redis://redis:6379/1',
    MEDIA_PROVIDER='s3',
    AWS_STORAGE_BUCKET_NAME='varadhi-media',
    STORAGES={
        'default': {'BACKEND': 'storages.backends.s3boto3.S3Boto3Storage'},
        'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
    },
    PRIMARY_SMS_PROVIDER='aws_sns',
    FIREBASE_CREDENTIALS_PATH='/run/secrets/firebase.json',
    YOUTUBE_API_KEY='youtube-key',
    CLIENT_YOUTUBE_CHANNEL_ID='UC123',
    EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
    EMAIL_HOST='smtp.example.com',
    SENTRY_DSN='https://example@sentry.io/1',
)
def test_production_checklist_reports_ok_when_required_config_present():
    stdout = io.StringIO()

    call_command('production_checklist', stdout=stdout)

    output = stdout.getvalue()
    assert 'OK: production_checklist' in output
    assert 'test-secret' not in output
    assert 'youtube-key' not in output


@override_settings(
    DEBUG=False,
    ENVIRONMENT='production',
    SECRET_KEY='test-secret',
    ALLOWED_HOSTS=[],
    DATABASE_URL='',
    REDIS_URL='',
    CELERY_BROKER_URL='',
    CELERY_RESULT_BACKEND='',
    MEDIA_PROVIDER='local',
    AWS_STORAGE_BUCKET_NAME='',
    STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
    },
    PRIMARY_SMS_PROVIDER='mock',
    YOUTUBE_API_KEY='',
    CLIENT_YOUTUBE_CHANNEL_ID='',
)
def test_production_checklist_reports_errors_for_missing_production_config():
    stdout = io.StringIO()
    stderr = io.StringIO()

    call_command('production_checklist', stdout=stdout, stderr=stderr)

    assert 'ERROR: production_checklist' in stdout.getvalue()
    assert 'ERROR: allowed_hosts' in stderr.getvalue()
    assert 'ERROR: celery_broker_url' in stderr.getvalue()
    assert 'ERROR: storage' in stderr.getvalue()


@override_settings(
    DEBUG=False,
    SAFE_DEPLOYMENT_MODE=True,
    ENABLE_NOTIFICATIONS=True,
    FIREBASE_CREDENTIALS_PATH='',
    FIREBASE_CREDENTIALS_JSON='{"type":"service_account"}',
)
def test_deployment_checks_accept_firebase_credentials_json():
    issue_ids = {issue.id for issue in deployment_readiness_checks(None)}

    assert 'incite.E008' not in issue_ids
    assert 'incite.E014' not in issue_ids


@override_settings(
    DEBUG=False,
    SAFE_DEPLOYMENT_MODE=True,
    ENABLE_NOTIFICATIONS=True,
    FIREBASE_CREDENTIALS_PATH='/run/secrets/firebase.json',
    FIREBASE_CREDENTIALS_JSON='',
)
def test_deployment_checks_still_accept_firebase_credentials_path():
    issue_ids = {issue.id for issue in deployment_readiness_checks(None)}

    assert 'incite.E008' not in issue_ids
    assert 'incite.E014' not in issue_ids


@override_settings(
    DEBUG=False,
    SAFE_DEPLOYMENT_MODE=True,
    ENABLE_NOTIFICATIONS=True,
    FIREBASE_CREDENTIALS_PATH='',
    FIREBASE_CREDENTIALS_JSON='',
)
def test_deployment_checks_require_firebase_credentials_when_notifications_enabled():
    issue_ids = {issue.id for issue in deployment_readiness_checks(None)}

    assert 'incite.E008' in issue_ids
    assert 'incite.E014' in issue_ids


@override_settings(
    DEBUG=False,
    CORS_ALLOW_ALL_ORIGINS=True,
    CORS_ALLOWED_ORIGINS=[],
    CSRF_TRUSTED_ORIGINS=['https://admin.example.com'],
)
def test_deployment_checks_reject_wildcard_cors_in_production():
    issue_ids = {issue.id for issue in deployment_readiness_checks(None)}

    assert 'incite.E020' in issue_ids


@override_settings(
    DEBUG=False,
    CORS_ALLOW_ALL_ORIGINS=False,
    CORS_ALLOWED_ORIGINS=['admin.example.com'],
    CSRF_TRUSTED_ORIGINS=['https://admin.example.com'],
)
def test_deployment_checks_reject_malformed_cors_origins():
    issue_ids = {issue.id for issue in deployment_readiness_checks(None)}

    assert 'incite.E021' in issue_ids


def test_schema_hook_hides_legacy_admin_aliases_only():
    endpoints = [
        ('/api/v1/categories/admin/', None, 'POST', object()),
        ('/api/v1/ads/admin/areas/', None, 'GET', object()),
        ('/api/v1/posters/admin/abc/images/', None, 'POST', object()),
        ('/api/v1/polls/admin/', None, 'POST', object()),
        ('/api/v1/notifications/admin/target-preview/', None, 'POST', object()),
        ('/api/v1/ugc/admin/submissions/abc/branded-media/', None, 'POST', object()),
        ('/api/v1/rewards/admin/dashboard/', None, 'GET', object()),
        ('/admin/api/categories/', None, 'GET', object()),
        ('/api/v1/categories/', None, 'GET', object()),
    ]

    filtered = hide_legacy_admin_endpoints(endpoints)
    paths = [path for path, _path_regex, _method, _callback in filtered]

    assert '/admin/api/categories/' in paths
    assert '/api/v1/categories/' in paths
    assert '/api/v1/categories/admin/' not in paths
    assert '/api/v1/ads/admin/areas/' not in paths
    assert '/api/v1/posters/admin/abc/images/' not in paths
    assert '/api/v1/polls/admin/' not in paths
    assert '/api/v1/notifications/admin/target-preview/' not in paths
    assert '/api/v1/ugc/admin/submissions/abc/branded-media/' not in paths
    assert '/api/v1/rewards/admin/dashboard/' not in paths
