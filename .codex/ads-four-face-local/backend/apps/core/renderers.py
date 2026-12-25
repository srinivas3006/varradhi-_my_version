"""
Unified JSON response envelope.
Every API response follows: { "data": {}, "meta": {}, "errors": null }
This is the ONLY place response shape is defined — enforced globally.
"""
import logging
from rest_framework.renderers import JSONRenderer

logger = logging.getLogger(__name__)


class UnifiedJSONRenderer(JSONRenderer):
    """
    Wraps every DRF response in a consistent envelope.
    Success: {"data": <payload>, "meta": {}, "errors": null}
    Error:   {"data": null, "errors": {"code": ..., "message": ..., "details": ...}, "meta": {}}
    """
    charset = 'utf-8'

    def render(self, data, accepted_media_type=None, renderer_context=None):
        response = renderer_context.get('response') if renderer_context else None
        status_code = response.status_code if response else 200

        # Error responses (4xx, 5xx)
        if status_code >= 400:
            payload = {
                'data': None,
                'meta': {},
                'errors': {
                    'code': status_code,
                    'message': self._extract_message(data),
                    'details': data if isinstance(data, dict) else {},
                },
            }
        else:
            # Success — data may already include pagination meta from the view
            meta = {}
            is_paginated = (
                isinstance(data, dict)
                and 'results' in data
                and any(key in data for key in ('count', 'next', 'previous'))
            )
            if is_paginated:
                # Paginated response — lift pagination keys into meta
                meta = {
                    'count': data.get('count'),
                    'next': data.get('next'),
                    'previous': data.get('previous'),
                }
                data = data.get('results', [])

            payload = {
                'data': data,
                'meta': meta,
                'errors': None,
            }

        return super().render(payload, accepted_media_type, renderer_context)

    def _extract_message(self, data):
        if isinstance(data, dict):
            for key in ('detail', 'message', 'non_field_errors'):
                if key in data:
                    val = data[key]
                    if isinstance(val, list):
                        return str(val[0])
                    return str(val)
        return 'An error occurred.'
