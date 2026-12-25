from django.urls import path
from .views import BookmarkListCreateView, BookmarkDeleteView, BookmarkToggleView

urlpatterns = [
    path('',                            BookmarkListCreateView.as_view(),   name='bookmark-list-create'),
    path('toggle/',                     BookmarkToggleView.as_view(),        name='bookmark-toggle'),
    path('<uuid:bookmark_id>/',         BookmarkDeleteView.as_view(),        name='bookmark-delete'),
]