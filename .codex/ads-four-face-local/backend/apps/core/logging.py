import logging
from apps.core.middleware import get_request_context


class RequestContextFilter(logging.Filter):
    """Attach request_id and trace_id (if present) to log records."""

    def filter(self, record):
        ctx = get_request_context() or {}
        record.request_id = ctx.get('request_id')
        record.trace_id = ctx.get('trace_id')
        for field in ('user_id', 'path', 'method', 'status_code', 'duration_ms'):
            if not hasattr(record, field):
                setattr(record, field, '')
        return True
