from __future__ import annotations

import base64

from rest_framework.response import Response
from rest_framework.utils.urls import remove_query_param, replace_query_param

from apps.core.utils.logging import structured_log


class UnifiedFeedCursorPagination:
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 50
    cursor_query_param = 'cursor'

    def paginate_queryset(self, items: list, request, view=None):
        self.request = request
        self.total = len(items)
        self.page_size_value = self._page_size(request)
        self.offset = self._decode_cursor(request.query_params.get(self.cursor_query_param))
        self.page = items[self.offset:self.offset + self.page_size_value]
        structured_log(
            'info',
            'unified_feed_paginated',
            total=self.total,
            page_size=self.page_size_value,
            offset=self.offset,
            returned=len(self.page),
        )
        return self.page

    def get_paginated_response(self, data):
        return Response({
            'results': data,
            'count': self.total,
            'next': self.get_next_link(),
            'previous': self.get_previous_link(),
        })

    def get_schema_operation_parameters(self, view):
        return [
            {
                'name': self.cursor_query_param,
                'required': False,
                'in': 'query',
                'description': 'Cursor token for pagination.',
                'schema': {'type': 'string'},
            },
            {
                'name': self.page_size_query_param,
                'required': False,
                'in': 'query',
                'description': f'Number of results to return per page. Maximum {self.max_page_size}.',
                'schema': {'type': 'integer'},
            },
        ]

    def get_paginated_response_schema(self, schema):
        return {
            'type': 'object',
            'properties': {
                'results': schema,
                'count': {'type': 'integer'},
                'next': {'type': 'string', 'nullable': True},
                'previous': {'type': 'string', 'nullable': True},
            },
        }

    def get_next_link(self):
        next_offset = self.offset + self.page_size_value
        if next_offset >= self.total:
            return None
        return replace_query_param(self.request.build_absolute_uri(), self.cursor_query_param, self._encode_cursor(next_offset))

    def get_previous_link(self):
        if self.offset <= 0:
            return None
        previous_offset = max(0, self.offset - self.page_size_value)
        url = self.request.build_absolute_uri()
        if previous_offset == 0:
            return remove_query_param(url, self.cursor_query_param)
        return replace_query_param(url, self.cursor_query_param, self._encode_cursor(previous_offset))

    def _page_size(self, request) -> int:
        raw = request.query_params.get(self.page_size_query_param)
        try:
            value = int(raw) if raw else self.page_size
        except (TypeError, ValueError):
            value = self.page_size
        return max(1, min(value, self.max_page_size))

    @staticmethod
    def _encode_cursor(offset: int) -> str:
        return base64.urlsafe_b64encode(f'o:{offset}'.encode('ascii')).decode('ascii')

    @staticmethod
    def _decode_cursor(cursor: str | None) -> int:
        if not cursor:
            return 0
        try:
            decoded = base64.urlsafe_b64decode(cursor.encode('ascii')).decode('ascii')
            prefix, value = decoded.split(':', 1)
            if prefix != 'o':
                return 0
            return max(0, int(value))
        except Exception:
            return 0
