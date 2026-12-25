"""
Celery application factory.
Autodiscovers tasks from all LOCAL_APPS.
"""
import os
from pathlib import Path

from celery import Celery

from config.env_loader import load_env_before_settings


def load_local_env():
    """Load .env before selecting Django settings for Celery workers."""
    load_env_before_settings(Path(__file__).resolve().parent.parent)


load_local_env()

os.environ.setdefault(
    'DJANGO_SETTINGS_MODULE',
    os.getenv('DJANGO_SETTINGS_MODULE', 'config.settings.dev'),
)

app = Celery('incite')

# All Celery config comes from Django settings, prefixed with CELERY_.
app.config_from_object('django.conf:settings', namespace='CELERY')

app.conf.broker_connection_retry_on_startup = True
app.conf.task_default_retry_delay = getattr(app.conf, 'task_default_retry_delay', 60) or 60
app.conf.task_soft_time_limit = getattr(app.conf, 'task_soft_time_limit', 240) or 240
app.conf.task_time_limit = getattr(app.conf, 'task_time_limit', 300) or 300

# Autodiscover tasks.py in every installed app.
app.autodiscover_tasks()


# Metrics / instrumentation hooks.
try:
    from celery import signals
    import time

    from apps.core.metrics import CELERY_TASK_DURATION, CELERY_TASK_FAILURES
    from apps.core.utils.logging import structured_log

    @signals.task_prerun.connect
    def _task_prerun_handler(task_id=None, task=None, **kwargs):
        if task is not None:
            task.request._metrics_start_time = time.monotonic()

    @signals.task_postrun.connect
    def _task_postrun_handler(task_id=None, task=None, **kwargs):
        start = getattr(task.request, '_metrics_start_time', None) if task is not None else None
        if start is not None:
            del task.request._metrics_start_time
            duration = time.monotonic() - start
            try:
                CELERY_TASK_DURATION.labels(task.name).observe(duration)
            except Exception:
                pass

    @signals.task_failure.connect
    def _task_failure_handler(task_id=None, exception=None, task=None, sender=None, **kwargs):
        task = task or sender
        try:
            CELERY_TASK_FAILURES.labels(task.name).inc()
        except Exception:
            pass
        try:
            structured_log(
                'error',
                'celery_task_failure_signal',
                task=getattr(task, 'name', ''),
                task_id=task_id,
                error=str(exception),
                exception_class=exception.__class__.__name__ if exception else '',
            )
        except Exception:
            pass
except Exception:
    # If instrumentation packages are unavailable, continue gracefully.
    pass


@signals.worker_process_shutdown.connect
def _metrics_process_shutdown(pid=None, **kwargs):
    if pid and os.environ.get('PROMETHEUS_MULTIPROC_DIR'):
        from prometheus_client import multiprocess
        multiprocess.mark_process_dead(pid)
