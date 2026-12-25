"""
Cursor-based pagination for all list APIs.
Why cursor over page-number: stable under high insert rates (news feeds),
no expensive COUNT(*) query, prevents duplicate/missing items on page flip.
"""
from rest_framework.pagination import CursorPagination as _CursorPagination
from rest_framework.response import Response


class CursorPagination(_CursorPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100
    ordering = '-created_at'        # Default sort — newest first

    def get_paginated_response(self, data):
        return Response({
            'results': data,
            'count': self.page_size,
            'next': self.get_next_link(),
            'previous': self.get_previous_link(),
        })

    def get_paginated_response_schema(self, schema):
        return {
            'type': 'object',
            'properties': {
                'results': schema,
                'next': {'type': 'string', 'nullable': True},
                'previous': {'type': 'string', 'nullable': True},
            },
        }