from pathlib import Path

from django.test import RequestFactory, override_settings
from rest_framework.test import APIRequestFactory

from apps.core.client_ip import get_client_ip
from config.urls import HealthCheckView


ROOT = Path(__file__).resolve().parents[1]


@override_settings(TRUSTED_PROXY_HOPS=1)
def test_client_ip_uses_trusted_edge_not_spoofed_forwarded_prefix():
    request = RequestFactory().get(
        '/',
        HTTP_X_FORWARDED_FOR='198.51.100.200, 203.0.113.25',
        REMOTE_ADDR='172.18.0.6',
    )

    assert get_client_ip(request) == '203.0.113.25'


@override_settings(TRUSTED_PROXY_HOPS=0)
def test_client_ip_ignores_forwarding_headers_without_trusted_proxy():
    request = RequestFactory().get(
        '/',
        HTTP_X_FORWARDED_FOR='198.51.100.200',
        REMOTE_ADDR='127.0.0.1',
    )

    assert get_client_ip(request) == '127.0.0.1'


@override_settings(TRUSTED_PROXY_HOPS=1)
def test_client_ip_rejects_invalid_forwarded_values():
    request = RequestFactory().get(
        '/',
        HTTP_X_FORWARDED_FOR='not-an-ip',
        REMOTE_ADDR='127.0.0.1',
    )

    assert get_client_ip(request) == '127.0.0.1'


def test_public_health_does_not_expose_dependency_exception(monkeypatch):
    secret_detail = 'postgres.internal.example password=do-not-leak'

    def fail_database_check():
        raise RuntimeError(secret_detail)

    monkeypatch.setattr('config.urls.connection.ensure_connection', fail_database_check)

    request = APIRequestFactory().get('/api/v1/health/')
    response = HealthCheckView.as_view()(request)

    assert response.status_code == 503
    assert response.data['checks']['database'] == 'error'
    assert secret_detail not in str(response.data)


def test_nginx_does_not_cache_device_or_session_specific_api_responses():
    config = (ROOT / 'nginx' / 'incite.conf').read_text(encoding='utf-8')

    assert 'proxy_cache_bypass  $http_authorization $http_x_device_id $http_x_installation_secret $http_cookie;' in config
    assert '$upstream_http_set_cookie' in config
