from django.urls import path

from apps.posters.views import (
    PosterAdminDetailView,
    PosterAdminListCreateView,
    PosterImageAdminCreateView,
    PosterImageAdminDetailView,
    PosterListView,
    PosterDetailView,
    PosterCategoryListView,
)


urlpatterns = [
    path('categories/', PosterCategoryListView.as_view(), name='poster-category-list'),
    path('<uuid:poster_id>/', PosterDetailView.as_view(), name='poster-detail'),
    path('', PosterListView.as_view(), name='poster-list'),
    path('admin/', PosterAdminListCreateView.as_view(), name='poster-admin-list-create'),
    path('admin/<uuid:poster_id>/', PosterAdminDetailView.as_view(), name='poster-admin-detail'),
    path('admin/<uuid:poster_id>/images/', PosterImageAdminCreateView.as_view(), name='poster-admin-image-create'),
    path('admin/<uuid:poster_id>/images/<uuid:image_id>/', PosterImageAdminDetailView.as_view(), name='poster-admin-image-detail'),
]
