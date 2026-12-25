"""Authenticated internal metrics and bounded-cardinality HTTP instrumentation."""
import logging
import os
from pathlib import Path
from time import monotonic

from django.conf import settings
from django.http import HttpResponse
from django.utils.crypto import constant_time_compare
from django_prometheus.exports import ExportToDjangoView

logger = logging.getLogger(__name__)


def scrape_authorized(header, token_file):
    try:
        token = Path(token_file).read_text(encoding='utf-8').strip()
    except (OSError, ValueError, TypeError):
        return False
    return len(token) >= 32 and constant_time_compare(header or '', 'Bearer ' + token)


def metrics_view(request):
    if not settings.ENABLE_PROMETHEUS_METRICS:
        return HttpResponse(status=404)
    if not scrape_authorized(request.META.get('HTTP_AUTHORIZATION'), settings.PROMETHEUS_SCRAPE_TOKEN_FILE):
        return HttpResponse(status=403)
    if request.method != 'GET':
        return HttpResponse(status=405)
    response = ExportToDjangoView(request)
    response['Cache-Control'] = 'no-store'
    return response


class InternalMetricsMiddleware:
    """Only the token-authenticated metrics path bypasses HTTPS/Host middleware."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path_info in {'/metrics', '/metrics/'}:
            return metrics_view(request)
        if not settings.ENABLE_PROMETHEUS_METRICS:
            return self.get_response(request)
        started = monotonic()
        response = self.get_response(request)
        try:
            from .metrics import instrument_http_request

            match = getattr(request, 'resolver_match', None)
            route = getattr(match, 'route', None) or '<unmatched>'
            method = request.method if request.method in {'GET', 'POST', 'PATCH', 'PUT', 'DELETE', 'HEAD', 'OPTIONS'} else 'OTHER'
            instrument_http_request(method, route, response.status_code, monotonic() - started)
        except Exception:
            logger.warning('HTTP metrics recording failed', exc_info=True)
        return response


def metrics_registry(path):
    from prometheus_client import CollectorRegistry, multiprocess

    registry = CollectorRegistry()
    multiprocess.MultiProcessCollector(registry, path=path)
    return registry


def record_retention(report=None, *, failed=False, execute=False):
    """Monitoring must never change cleanup success/failure semantics."""
    if not settings.ENABLE_PROMETHEUS_METRICS:
        return
    try:
        import time
        from django.core.cache import cache
        from .metrics import RETENTION_RUNS, RETENTION_DURATION

        mode = 'execute' if execute else 'audit'
        status = 'failed' if failed else report['status']
        RETENTION_RUNS.labels(mode, status).inc()
        if failed:
            cache.set('monitoring:retention:last_failure', time.time(), timeout=None)
            return
        if not execute:
            cache.set('monitoring:retention:last_audit', time.time(), timeout=None)
            return
        if status == 'skipped_overlap':
            return
        RETENTION_DURATION.observe(report.get('duration_seconds', 0))
        if status in {'completed', 'budget_reached'}:
            cache.set('monitoring:retention:last_success', time.time(), timeout=None)
    except Exception:
        logger.warning('Retention metrics recording failed', exc_info=True)


def record_retention_batch(scope, count):
    if settings.ENABLE_PROMETHEUS_METRICS:
        try:
            from .metrics import RETENTION_DELETED
            RETENTION_DELETED.labels(scope).inc(count)
        except Exception:
            logger.warning('Retention batch metrics failed', exc_info=True)


def mark_metrics_process_dead(pid):
    if os.environ.get('PROMETHEUS_MULTIPROC_DIR'):
        from prometheus_client import multiprocess
        multiprocess.mark_process_dead(pid)
