from django.urls import path

from .views import CMSPagePublicDetailView

urlpatterns = [
    path('<slug:slug>/', CMSPagePublicDetailView.as_view(), name='cms-page-detail'),
]
