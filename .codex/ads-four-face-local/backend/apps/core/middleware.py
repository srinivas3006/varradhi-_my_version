import uuid
import threading
import time
from django.utils.deprecation import MiddlewareMixin
from django.conf import settings
from opentelemetry.trace import get_current_span

from apps.core.utils.logging import structured_log

_local = threading.local()


def get_request_context():
    return getattr(_local, 'context', {})


class RequestTracingMiddleware(MiddlewareMixin):
    """
    Adds `X-Request-ID` and extracts `trace_id` from OpenTelemetry span.
    Stores values in thread-local storage so logging filter can include them.
    """

    def process_request(self, request):
        request_id = request.META.get('HTTP_X_REQUEST_ID') or str(uuid.uuid4())
        # attach to request for downstream use
        request.request_id = request_id
        request._observability_started_at = time.monotonic()
        request.META['HTTP_X_REQUEST_ID'] = request_id

        # get trace id from OpenTelemetry span if available
        span = get_current_span()
        trace_id = None
        try:
            if span and span.get_span_context():
                trace_id = format(span.get_span_context().trace_id, '032x')
        except Exception:
            trace_id = None

        ctx = {'request_id': request_id, 'trace_id': trace_id}
        _local.context = ctx

    def process_response(self, request, response):
        # propagate header for downstream clients/load balancers
        request_id = getattr(request, 'request_id', None)
        if request_id:
            response['X-Request-ID'] = request_id
        started = getattr(request, '_observability_started_at', None)
        duration_ms = None
        if started is not None:
            duration_ms = round((time.monotonic() - started) * 1000, 2)
        user = getattr(request, 'user', None)
        user_id = ''
        try:
            if user and user.is_authenticated:
                user_id = str(getattr(user, 'id', '') or '')
        except Exception:
            user_id = ''
        status_code = getattr(response, 'status_code', None)
        log_data = {
            'request_id': request_id or '',
            'user_id': user_id,
            'path': getattr(request, 'path', ''),
            'method': getattr(request, 'method', ''),
            'status_code': status_code,
            'duration_ms': duration_ms,
        }
        structured_log('info', 'request_completed', **log_data)
        slow_ms = int(getattr(settings, 'SLOW_REQUEST_LOG_MS', 1000))
        if duration_ms is not None and duration_ms >= slow_ms:
            structured_log('warning', 'slow_request', **log_data)
        return response

    def process_exception(self, request, exception):
        structured_log(
            'error',
            'uncaught_request_exception',
            path=getattr(request, 'path', ''),
            method=getattr(request, 'method', ''),
            request_id=getattr(request, 'request_id', ''),
            error=str(exception),
            exception_class=exception.__class__.__name__,
        )
        return None
