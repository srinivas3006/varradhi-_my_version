import importlib
import json
import os
import subprocess
import sys
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
import yaml
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.http import HttpResponse
from django.test import RequestFactory
from kombu.exceptions import ChannelError
from prometheus_client import generate_latest

from apps.core import monitoring
from apps.core.management.commands.prepare_email_alerts import email_config
from apps.core.management.commands.serve_worker_metrics import WorkerStateCollector, queue_depths
from apps.core.monitoring_bootstrap import prepare_directory


@pytest.fixture
def token(settings, tmp_path):
    path = tmp_path / 'scrape-token'
    path.write_text('x' * 48, encoding='utf-8')
    settings.PROMETHEUS_SCRAPE_TOKEN_FILE = str(path)
    return 'Bearer ' + 'x' * 48


def test_metrics_disabled_even_with_valid_token(settings, token):
    settings.ENABLE_PROMETHEUS_METRICS = False
    response = monitoring.metrics_view(RequestFactory().get('/metrics/', HTTP_AUTHORIZATION=token))
    assert response.status_code == 404


@pytest.mark.parametrize('authorization', ['', 'Bearer wrong', 'Basic abc'])
def test_metrics_rejects_bad_credentials(settings, token, authorization):
    settings.ENABLE_PROMETHEUS_METRICS = True
    request = RequestFactory().get('/metrics/', HTTP_AUTHORIZATION=authorization)
    assert monitoring.metrics_view(request).status_code == 403


def test_metrics_missing_secret_fails_closed(settings):
    settings.ENABLE_PROMETHEUS_METRICS = True
    settings.PROMETHEUS_SCRAPE_TOKEN_FILE = '/missing/scrape-token'
    assert monitoring.metrics_view(RequestFactory().get('/metrics/')).status_code == 403


def test_metrics_rejects_weak_secret(settings, tmp_path):
    settings.ENABLE_PROMETHEUS_METRICS = True
    path = tmp_path / 'short'
    path.write_text('short', encoding='utf-8')
    settings.PROMETHEUS_SCRAPE_TOKEN_FILE = str(path)
    assert monitoring.metrics_view(RequestFactory().get('/metrics/', HTTP_AUTHORIZATION='Bearer short')).status_code == 403


def test_authenticated_internal_scrape_bypasses_https_and_host_only_for_metrics(settings, token, client):
    settings.ENABLE_PROMETHEUS_METRICS = True
    settings.SECURE_SSL_REDIRECT = True
    settings.ALLOWED_HOSTS = ['api.example.com']
    response = client.get('/metrics/', HTTP_HOST='backend:8000', HTTP_AUTHORIZATION=token)
    assert response.status_code == 200
    assert response['Cache-Control'] == 'no-store'
    assert b'# HELP' in response.content
    assert client.get('/api/v1/health/', HTTP_HOST='api.example.com').status_code == 301
    assert client.get('/metrics/', HTTP_HOST='backend:8000').status_code == 403


def test_scrape_rejects_post(settings, token):
    settings.ENABLE_PROMETHEUS_METRICS = True
    assert monitoring.metrics_view(RequestFactory().post('/metrics/', HTTP_AUTHORIZATION=token)).status_code == 405


def test_http_labels_use_route_template_not_raw_identifiers(settings, monkeypatch):
    settings.ENABLE_PROMETHEUS_METRICS = True
    instrument = Mock()
    monkeypatch.setattr('apps.core.metrics.instrument_http_request', instrument)
    request = RequestFactory().get('/api/v1/articles/private-slug/?token=secret')
    request.resolver_match = SimpleNamespace(route='api/v1/articles/<slug:slug>/')
    response = monitoring.InternalMetricsMiddleware(lambda r: HttpResponse(status=201))(request)
    assert response.status_code == 201
    assert instrument.call_args.args[:3] == ('GET', 'api/v1/articles/<slug:slug>/', 201)
    assert 'secret' not in str(instrument.call_args)


def test_instrumentation_failure_does_not_fail_request(settings, monkeypatch):
    settings.ENABLE_PROMETHEUS_METRICS = True
    monkeypatch.setattr('apps.core.metrics.instrument_http_request', Mock(side_effect=RuntimeError('metrics unavailable')))
    assert monitoring.InternalMetricsMiddleware(lambda r: HttpResponse())(RequestFactory().get('/')).status_code == 200


def test_monitoring_disabled_does_not_record(settings, monkeypatch):
    settings.ENABLE_PROMETHEUS_METRICS = False
    instrument = Mock()
    monkeypatch.setattr('apps.core.metrics.instrument_http_request', instrument)
    monitoring.InternalMetricsMiddleware(lambda r: HttpResponse())(RequestFactory().get('/'))
    instrument.assert_not_called()


def test_multiprocess_registry_combines_real_child_processes(tmp_path):
    env = {**os.environ, 'PROMETHEUS_MULTIPROC_DIR': str(tmp_path)}
    for count in (3, 5):
        subprocess.run([sys.executable, '-c',
            f'from prometheus_client import Counter; Counter("test_worker_operations", "test").inc({count})'],
            env=env, check=True, timeout=30, capture_output=True)
    text = generate_latest(monitoring.metrics_registry(str(tmp_path))).decode()
    assert 'test_worker_operations_total 8.0' in text


def test_bootstrap_refuses_unrelated_directory(tmp_path):
    keep = tmp_path / 'important.db'
    keep.write_text('keep', encoding='utf-8')
    with pytest.raises(ValueError, match='refusing cleanup'):
        prepare_directory(str(tmp_path))
    assert keep.read_text(encoding='utf-8') == 'keep'


def test_retention_metrics_distinguish_audit_success_failure(settings):
    settings.ENABLE_PROMETHEUS_METRICS = True
    cache.clear()
    monitoring.record_retention({'status': 'dry_run'}, execute=False)
    assert cache.get('monitoring:retention:last_audit')
    assert cache.get('monitoring:retention:last_success') is None
    monitoring.record_retention({'status': 'completed', 'duration_seconds': 1}, execute=True)
    success = cache.get('monitoring:retention:last_success')
    assert success
    monitoring.record_retention(failed=True, execute=True)
    assert cache.get('monitoring:retention:last_failure')
    assert cache.get('monitoring:retention:last_success') == success


def test_retention_observability_failures_are_best_effort(settings, monkeypatch):
    settings.ENABLE_PROMETHEUS_METRICS = True
    monkeypatch.setattr(cache, 'set', Mock(side_effect=RuntimeError('cache unavailable')))
    monitoring.record_retention({'status': 'completed'}, execute=True)


def test_worker_probe_is_not_scrape_up(monkeypatch):
    monkeypatch.setattr('apps.core.management.commands.serve_worker_metrics.queue_depths', lambda app: {'default': 4})
    monkeypatch.setattr('apps.core.management.commands.serve_worker_metrics.worker_count', lambda app: 0)
    families = {f.name: f.samples[0].value for f in WorkerStateCollector().collect()}
    assert families['incite_celery_workers_responding'] == 0
    assert families['incite_celery_probe_success'] == 1
    assert families['incite_celery_ready_messages'] == 4


def test_worker_probe_reports_broker_error(monkeypatch):
    monkeypatch.setattr('apps.core.management.commands.serve_worker_metrics.queue_depths', Mock(side_effect=RuntimeError('broker down')))
    monkeypatch.setattr('apps.core.management.commands.serve_worker_metrics.worker_count', Mock(side_effect=RuntimeError('broker down')))
    families = {f.name: f.samples[0].value for f in WorkerStateCollector().collect()}
    assert families['incite_celery_probe_success'] == 0
    assert families['incite_celery_queue_probe_success'] == 0


@pytest.mark.parametrize('driver', ['redis', 'amqp'])
def test_empty_redis_queue_is_zero_not_probe_failure(monkeypatch, driver):
    connection = MagicMock()
    connection.transport.driver_type = driver
    channel = connection.channel.return_value.__enter__.return_value
    channel.queue_declare.side_effect = ChannelError('queue missing', reply_code=404)
    context = MagicMock()
    context.__enter__.return_value = connection
    monkeypatch.setattr('apps.core.management.commands.serve_worker_metrics.broker_connection', lambda app: context)
    app = SimpleNamespace(conf=SimpleNamespace(task_queues=[], task_default_queue='celery'))
    if driver == 'redis':
        assert queue_depths(app) == {'celery': 0}
    else:
        with pytest.raises(ChannelError):
            queue_depths(app)
    channel.queue_declare.assert_called_once_with(queue='celery', passive=True)


def test_queue_probe_refuses_silent_partial_coverage():
    app = SimpleNamespace(conf=SimpleNamespace(
        task_queues=[SimpleNamespace(name=str(index)) for index in range(9)], task_default_queue='celery'))
    with pytest.raises(ValueError, match='partial coverage'):
        queue_depths(app)


def test_failure_signal_uses_celery_sender(monkeypatch):
    module = importlib.import_module('celery_app.celery')
    counter = Mock()
    monkeypatch.setattr(module, 'CELERY_TASK_FAILURES', counter)
    module._task_failure_handler(sender=SimpleNamespace(name='test.task'), exception=ValueError('test'))
    counter.labels.assert_called_once_with('test.task')
    counter.labels.return_value.inc.assert_called_once()


@pytest.fixture
def smtp(settings):
    settings.EMAIL_HOST = 'smtp.example.com'
    settings.EMAIL_PORT = 587
    settings.EMAIL_USE_TLS = True
    settings.EMAIL_USE_SSL = False
    settings.EMAIL_HOST_USER = 'smtp-user'
    settings.EMAIL_HOST_PASSWORD = 'secret-not-to-print'
    settings.DEFAULT_FROM_EMAIL = 'Operations <ops@example.com>'


def test_email_configuration_does_not_embed_password(smtp):
    config = email_config('alerts@example.com')
    assert config['global']['smtp_require_tls'] is True
    assert 'secret-not-to-print' not in json.dumps(config)
    assert config['receivers'][0]['email_configs'][0]['to'] == 'alerts@example.com'


def test_email_command_creates_private_files_and_refuses_overwrite(settings, tmp_path, smtp):
    settings.BASE_DIR = tmp_path
    output = StringIO()
    call_command('prepare_email_alerts', to='alerts@example.com', stdout=output)
    directory = tmp_path / 'run/secrets/alertmanager'
    assert (directory / 'smtp_password').read_text() == 'secret-not-to-print'
    assert json.loads((directory / 'alertmanager.yml').read_text())['route']['receiver'] == 'operations-email'
    assert 'secret-not-to-print' not in output.getvalue()
    with pytest.raises(CommandError, match='refusing overwrite'):
        call_command('prepare_email_alerts', to='alerts@example.com')


def test_email_rejects_unsupported_implicit_tls(settings, smtp):
    settings.EMAIL_USE_SSL = True
    with pytest.raises(ValueError, match='STARTTLS'):
        email_config('alerts@example.com')


def test_worker_exporter_cannot_start_when_disabled(settings):
    settings.ENABLE_PROMETHEUS_METRICS = False
    with pytest.raises(CommandError, match='disabled'):
        call_command('serve_worker_metrics')


def test_dashboard_and_compose_contracts():
    root = Path(__file__).resolve().parents[2]
    dashboards = [json.loads(p.read_text()) for p in (root / 'grafana/dashboards').glob('*.json')]
    assert len(dashboards) == 7
    assert len({d['uid'] for d in dashboards}) == 7
    for dashboard in dashboards:
        for panel in dashboard['panels']:
            assert panel['datasource']['uid'] == 'prometheus'
            assert panel['gridPos']['w'] <= 24
    compose = yaml.safe_load((root / 'docker-compose.prod.yml').read_text())
    services = compose['services']
    for name in ('prometheus', 'grafana', 'worker-metrics', 'redis-exporter', 'postgres-exporter',
                 'node-exporter', 'cadvisor', 'alertmanager'):
        assert services[name]['profiles'] == ['observability']
        assert services[name]['mem_limit']
        assert services[name]['cpus']
        for port in services[name].get('ports', []):
            assert port.startswith('127.0.0.1:')
    assert 'DATABASE_URL' not in str(services['postgres-exporter'])
    assert '--storage.tsdb.retention.time=15d' in services['prometheus']['command']
    assert 'PROMETHEUS_MULTIPROC_DIR' not in str(services['backend'].get('environment'))
    assert 'ENABLE_PROMETHEUS_METRICS=True' not in str(services['backend'].get('environment'))
    assert 'location ^~ /metrics' in (root / 'nginx/incite.conf').read_text()
    config = yaml.safe_load((root / 'prometheus.yml').read_text())
    jobs = {job['job_name']: job for job in config['scrape_configs']}
    for name in ('django', 'celery'):
        assert jobs[name]['authorization']['credentials_file'] == '/run/secrets/prometheus_scrape_token'
    assert yaml.safe_load((root / 'monitoring/alertmanager.yml').read_text())['receivers'] == [{'name': 'local-only'}]


def test_deploy_preserves_opt_in_monitoring_without_activating_it():
    root = Path(__file__).resolve().parents[2]
    helper = (root / 'scripts/observability_compose_args.sh').read_text()
    assert 'if [ -f run/observability.enabled ]; then' in helper
    assert 'OBSERVABILITY_SERVICES=()' in helper
    assert 'OBSERVABILITY_SERVICES=(worker-metrics)' in helper
    for name in ('deploy_compose.sh', 'rollback_compose.sh'):
        script = (root / 'scripts' / name).read_text()
        assert '/observability_compose_args.sh"' in script
        assert '"${OBSERVABILITY_SERVICES[@]}"' in script
        assert 'docker compose -f "$COMPOSE_FILE"' not in script
    sync = (root / '.github/workflows/deploy.yml').read_text()
    for artifact in ('scripts/observability_compose_args.sh', 'docker-compose.observability.yml', 'prometheus.yml'):
        assert f'install -m 0644 {artifact}' in sync
