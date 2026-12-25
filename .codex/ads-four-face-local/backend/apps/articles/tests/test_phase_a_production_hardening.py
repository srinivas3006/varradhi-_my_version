import importlib
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.conf import settings
from django.test import override_settings
from django.urls import Resolver404, clear_url_caches, resolve, set_urlconf

from apps.ads.views import AdEventView, AdvertisementBookingCreateView
from apps.articles.throttling import TTSRateThrottle
from apps.articles.views import (
    RecommendationClickAPIView,
    RecommendationDwellAPIView,
    RecommendationImpressionAPIView,
    TTSAPIView,
)
from apps.polls.views import PollVoteView
from apps.search.views import SearchView


def _reload_root_urls():
    import config.urls

    clear_url_caches()
    set_urlconf(None)
    reloaded = importlib.reload(config.urls)
    clear_url_caches()
    set_urlconf(None)
    return reloaded


def test_metrics_route_is_disabled_unless_explicitly_enabled():
    try:
        with override_settings(ENABLE_PROMETHEUS_METRICS=False):
            _reload_root_urls()
            with pytest.raises(Resolver404):
                resolve('/metrics/')

        with override_settings(ENABLE_PROMETHEUS_METRICS=True):
            _reload_root_urls()
            match = resolve('/metrics/')
            assert match.func is not None
    finally:
        _reload_root_urls()


def test_cors_defaults_are_production_safe_in_ci_settings():
    assert settings.CORS_ALLOW_ALL_ORIGINS is False
    assert isinstance(settings.CORS_ALLOWED_ORIGINS, list)


def test_deploy_script_uses_versioned_health_endpoint():
    script = settings.BASE_DIR / 'scripts' / 'deploy.sh'
    content = script.read_text(encoding='utf-8')

    assert 'http://localhost/api/v1/health/' in content
    assert 'http://localhost/health/' not in content


def test_public_cost_views_have_scoped_throttles():
    assert AdvertisementBookingCreateView.throttle_scope == 'ads_booking'
    assert AdEventView.throttle_scope == 'ads_event'
    assert RecommendationImpressionAPIView.throttle_scope == 'recommendation_tracking'
    assert RecommendationClickAPIView.throttle_scope == 'recommendation_tracking'
    assert RecommendationDwellAPIView.throttle_scope == 'recommendation_tracking'
    assert SearchView.throttle_scope == 'search'
    assert PollVoteView.throttle_scope == 'poll_vote'


def test_tts_keeps_existing_custom_throttle_scope():
    assert TTSAPIView.throttle_scope == 'tts'
    assert TTSAPIView.throttle_classes == [TTSRateThrottle]


def test_request_tracing_adds_header_and_request_logs(monkeypatch, settings):
    from apps.core.middleware import RequestTracingMiddleware

    settings.SLOW_REQUEST_LOG_MS = 0
    events = []
    monkeypatch.setattr('apps.core.middleware.structured_log', lambda level, message, **data: events.append((level, message, data)))
    request = SimpleNamespace(META={}, path='/api/v1/health/', method='GET', user=AnonymousUser())
    response = HttpResponse(status=200)
    middleware = RequestTracingMiddleware(lambda req: response)

    middleware.process_request(request)
    response = middleware.process_response(request, response)

    assert response['X-Request-ID'] == request.request_id
    assert any(message == 'request_completed' for _, message, _ in events)
    assert any(message == 'slow_request' for _, message, _ in events)


def test_structured_log_redacts_sensitive_keys(monkeypatch):
    from apps.core.utils import logging as logging_utils

    messages = []
    monkeypatch.setattr(logging_utils.logger, 'info', lambda message: messages.append(message))

    logging_utils.structured_log('info', 'secret_test', password='hidden', nested={'api_key': 'abc'})

    assert 'hidden' not in messages[0]
    assert 'abc' not in messages[0]
    assert '***REDACTED***' in messages[0]
