from rest_framework.pagination import CursorPagination


class VideoCursorPagination(CursorPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 50
    cursor_query_param = 'cursor'
    ordering = '-video_priority'


class ShortsCursorPagination(CursorPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 50
    cursor_query_param = 'cursor'
    ordering = ('-published_at', '-video_priority', '-id')
