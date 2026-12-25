import logging
from http.server import BaseHTTPRequestHandler, HTTPServer
from time import monotonic

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from kombu.exceptions import ChannelError
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from prometheus_client.core import GaugeMetricFamily

from apps.core.monitoring import metrics_registry, scrape_authorized

logger = logging.getLogger(__name__)


def broker_connection(app):
    options = {**(app.conf.broker_transport_options or {}), 'socket_connect_timeout': 2, 'socket_timeout': 2}
    return app.connection_for_read(connect_timeout=2, transport_options=options)


def worker_count(app):
    with broker_connection(app) as connection:
        connection.ensure_connection(max_retries=0)
        return len(app.control.ping(timeout=1.0, connection=connection))


def queue_depths(app):
    queues = sorted({queue.name for queue in app.conf.task_queues or []} | {app.conf.task_default_queue})
    if len(queues) > 8:
        raise ValueError('Queue probe supports at most eight queues; refusing partial coverage')
    deadline = monotonic() + 4
    with broker_connection(app) as connection:
        connection.ensure_connection(max_retries=0)
        with connection.channel() as channel:
            depths = {}
            for name in queues:
                if monotonic() >= deadline:
                    raise TimeoutError('Queue probe time budget exceeded')
                try:
                    depths[name] = channel.queue_declare(queue=name, passive=True).message_count
                except ChannelError as exc:
                    # Redis drops empty list keys; a missing queue key is normal at zero depth.
                    if connection.transport.driver_type != 'redis' or exc.reply_code != 404:
                        raise
                    depths[name] = 0
            return depths


class WorkerStateCollector:
    def collect(self):
        from celery_app.celery import app

        probe_ok, workers = 1, 0
        try:
            workers = worker_count(app)
        except Exception:
            probe_ok = 0
            logger.warning('Worker metrics ping failed')
        yield GaugeMetricFamily('incite_celery_probe_success', 'Broker ping completed', value=probe_ok)
        yield GaugeMetricFamily('incite_celery_workers_responding', 'Workers responding to broker ping', value=workers)
        queue_probe, depth = 1, {}
        try:
            depth = queue_depths(app)
        except Exception:
            queue_probe = 0
        yield GaugeMetricFamily('incite_celery_queue_probe_success', 'Ready queue depth probe succeeded', value=queue_probe)
        gauge = GaugeMetricFamily('incite_celery_ready_messages', 'Queued messages only, excludes active/reserved work', labels=['queue'])
        for name, count in depth.items():
            gauge.add_metric([name], count)
        if depth:
            yield gauge
        available = 1
        try:
            values = cache.get_many(['monitoring:retention:last_success', 'monitoring:retention:last_failure',
                                     'monitoring:retention:last_audit'])
        except Exception:
            values, available = {}, 0
        yield GaugeMetricFamily('incite_retention_state_available', 'Retention cache state readable', value=available)
        yield GaugeMetricFamily('incite_retention_success_known', 'Last cleanup success is present in cache',
                                value=int('monitoring:retention:last_success' in values))
        for name in ('success', 'failure', 'audit'):
            yield GaugeMetricFamily('incite_retention_last_' + name + '_timestamp_seconds',
                                    'Last observed retention ' + name,
                                    value=values.get('monitoring:retention:last_' + name, 0))
        yield GaugeMetricFamily('incite_retention_deletion_enabled', 'Deletion enabled on exporter environment',
                                value=int(settings.ANALYTICS_RETENTION_DELETE_ENABLED))


class MetricsServer(HTTPServer):
    def get_request(self):
        request, address = super().get_request()
        request.settimeout(5)
        return request, address


def make_handler(registry, token_file):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/-/healthy':
                self.send_response(200)
                self.end_headers()
                return
            if self.path != '/metrics':
                self.send_error(404)
                return
            if not scrape_authorized(self.headers.get('Authorization'), token_file):
                self.send_error(403)
                return
            try:
                content = generate_latest(registry)
            except Exception:
                logger.exception('Worker metrics collection failed')
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header('Content-Type', CONTENT_TYPE_LATEST)
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format, *args):
            return
    return Handler


class Command(BaseCommand):
    help = 'Serve worker multiprocess metrics internally; requires explicit observability activation.'

    def add_arguments(self, parser):
        parser.add_argument('--directory', default='/var/run/incite-metrics/worker')
        parser.add_argument('--port', type=int, default=9808)
        parser.add_argument('--bind', default='127.0.0.1')

    def handle(self, *args, **options):
        if not settings.ENABLE_PROMETHEUS_METRICS:
            raise CommandError('Monitoring is disabled.')
        registry = metrics_registry(options['directory'])
        # auto_describe=False (CollectorRegistry default) avoids a probe during registration.
        registry.register(WorkerStateCollector())
        server = MetricsServer((options['bind'], options['port']), make_handler(registry, settings.PROMETHEUS_SCRAPE_TOKEN_FILE))
        server.timeout = 5
        try:
            server.serve_forever()
        finally:
            server.server_close()
