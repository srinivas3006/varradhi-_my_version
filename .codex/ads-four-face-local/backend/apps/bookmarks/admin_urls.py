from django.urls import path

from apps.bookmarks.admin_views import BookmarkAdminDetailView, BookmarkAdminListView


urlpatterns = [
    path('', BookmarkAdminListView.as_view(), name='admin-bookmark-list'),
    path('<uuid:bookmark_id>/', BookmarkAdminDetailView.as_view(), name='admin-bookmark-detail'),
]
