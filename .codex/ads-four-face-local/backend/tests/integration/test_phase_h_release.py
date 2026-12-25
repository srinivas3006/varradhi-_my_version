import pytest
from django.core.checks import run_checks
from django.core.management import call_command
from django.test import override_settings

from apps.core.services.release_verification_service import PlatformVerificationService, ReleaseAuditService


def _ids(messages):
    return {message.id for message in messages}


@pytest.mark.django_db
@override_settings(DEBUG=True, ENVIRONMENT='test', MEDIA_PROVIDER='local')
def test_release_audit_command_reports_status(capsys):
    call_command('release_audit')

    output = capsys.readouterr().out
    assert 'release_audit' in output
    assert 'environment:' in output
    assert 'storage:' in output
    assert 'admin_api:' in output


@override_settings(
    DEBUG=True,
    ENVIRONMENT='test',
    SAFE_DEPLOYMENT_MODE=True,
    OTP_DEBUG_MODE=True,
    MEDIA_PROVIDER='local',
    CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
    CELERY_BROKER_URL='memory://',
    ENABLE_NOTIFICATIONS=True,
    FIREBASE_CREDENTIALS_PATH='',
    FIREBASE_CREDENTIALS_JSON='',
)
def test_safe_deployment_mode_enforces_strict_checks():
    messages = run_checks()
    ids = _ids(messages)

    assert 'incite.E009' in ids
    assert 'incite.E010' in ids
    assert 'incite.E011' in ids
    assert 'incite.E012' in ids
    assert 'incite.E013' in ids
    assert 'incite.E014' in ids


@override_settings(DEBUG=True, ENVIRONMENT='test', SAFE_DEPLOYMENT_MODE=False, MEDIA_PROVIDER='local')
def test_safe_deployment_mode_has_no_local_impact_when_disabled():
    messages = run_checks()

    assert not ({'incite.E009', 'incite.E010', 'incite.E011', 'incite.E012', 'incite.E013', 'incite.E014'} & _ids(messages))


def test_platform_verification_service_resolves_release_endpoints():
    results = PlatformVerificationService().run()

    assert PlatformVerificationService.overall_status(results) == 'PASS'
    names = {result.name for result in results}
    assert {'feed', 'ugc_feed', 'search', 'admin_dashboard', 'system_release_audit'} <= names


@pytest.mark.django_db
@override_settings(DEBUG=True, ENVIRONMENT='test', MEDIA_PROVIDER='local')
def test_release_audit_service_contains_required_summaries():
    payload = ReleaseAuditService().run()

    assert payload['status'] in {'PASS', 'WARN', 'FAIL'}
    summaries = payload['summaries']
    assert {'environment', 'storage', 'database', 'cache', 'celery', 'youtube', 'search', 'notifications', 'ugc', 'admin_api'} <= set(summaries)
    assert isinstance(payload['verification'], list)


def test_release_observability_logs(monkeypatch):
    events = []
    monkeypatch.setattr(
        'apps.core.services.release_verification_service.structured_log',
        lambda level, message, **data: events.append((level, message, data)),
    )

    PlatformVerificationService().run()

    messages = {message for _level, message, _data in events}
    assert {'platform_verification_started', 'platform_verification_completed'} <= messages
