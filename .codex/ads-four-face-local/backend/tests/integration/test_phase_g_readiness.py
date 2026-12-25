from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.test import override_settings


@pytest.mark.django_db
@override_settings(
    DEBUG=True,
    ENVIRONMENT='test',
    ENABLE_CLIENT_YOUTUBE_ONLY=True,
    CLIENT_YOUTUBE_CHANNEL_ID='CLIENT_CHAN',
    MEDIA_PROVIDER='local',
)
def test_readiness_command_reports_pass_or_warn(capsys):
    call_command('readiness_check')

    output = capsys.readouterr().out
    assert 'readiness_check' in output
    assert 'database' in output
    assert 'cache' in output
    assert 'celery' in output
    assert output.strip().splitlines()[-1].startswith(('PASS:', 'WARN:'))


@override_settings(
    DEBUG=False,
    ENVIRONMENT='production',
    SECRET_KEY='x' * 64,
    ALLOWED_HOSTS=['api.example.com'],
    ENABLE_CLIENT_YOUTUBE_ONLY=True,
    CLIENT_YOUTUBE_CHANNEL_ID='',
    MEDIA_PROVIDER='local',
)
def test_readiness_command_fails_on_required_production_error():
    with pytest.raises(SystemExit) as exc:
        call_command('readiness_check')

    assert exc.value.code == 1


def test_launch_templates_document_required_values():
    root = Path(__file__).resolve().parents[2]
    env_template = (root / '.env.example').read_text()
    production_doc = (root / 'docs' / 'production_settings_example.md').read_text()

    required_keys = {
        'DJANGO_SECRET_KEY',
        'ALLOWED_HOSTS',
        'DATABASE_URL',
        'REDIS_URL',
        'CELERY_BROKER_URL',
        'MEDIA_PROVIDER',
        'AWS_STORAGE_BUCKET_NAME',
        'CLOUDINARY_URL',
        'CLIENT_YOUTUBE_CHANNEL_ID',
    }
    for key in required_keys:
        assert key in env_template
        assert key in production_doc
    assert 'replace-with' in env_template


def test_celery_task_retry_and_time_limit_metadata():
    from apps.articles.tasks import fetch_live_news, publish_scheduled_articles
    from apps.ugc.tasks import process_ugc_media
    from celery_app.celery import app

    assert app.conf.broker_connection_retry_on_startup is True
    assert app.conf.task_default_retry_delay == 60
    assert fetch_live_news.max_retries == 3
    assert fetch_live_news.default_retry_delay == 60
    assert fetch_live_news.soft_time_limit == 240
    assert fetch_live_news.time_limit == 300
    assert publish_scheduled_articles.max_retries == 3
    assert process_ugc_media.default_retry_delay == 60


def test_request_exception_observability_hook(monkeypatch):
    from apps.core.middleware import RequestTracingMiddleware

    events = []
    monkeypatch.setattr('apps.core.middleware.structured_log', lambda level, message, **data: events.append((level, message, data)))

    request = SimpleNamespace(path='/api/v1/example/', method='GET', request_id='req-123')
    result = RequestTracingMiddleware(lambda req: None).process_exception(request, RuntimeError('boom'))

    assert result is None
    assert events == [
        (
            'error',
            'uncaught_request_exception',
            {
                'path': '/api/v1/example/',
                'method': 'GET',
                'request_id': 'req-123',
                'error': 'boom',
                'exception_class': 'RuntimeError',
            },
        )
    ]
