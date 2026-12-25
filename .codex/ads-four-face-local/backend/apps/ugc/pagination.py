from rest_framework.pagination import CursorPagination


class UGCFeedCursorPagination(CursorPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 50
    cursor_query_param = 'cursor'
    ordering = ('-public_published_at', '-created_at', '-id')


class UGCModerationQueueCursorPagination(CursorPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100
    cursor_query_param = 'cursor'
    ordering = ('-created_at', '-id')


class OTPDeliveryCursorPagination(CursorPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100
    cursor_query_param = 'cursor'
    ordering = ('-created_at', '-id')
