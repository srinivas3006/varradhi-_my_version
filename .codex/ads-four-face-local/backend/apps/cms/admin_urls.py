from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import CMSPageAdminViewSet

router = DefaultRouter()
router.register('', CMSPageAdminViewSet, basename='admin-cms-page')

urlpatterns = [
    path('', include(router.urls)),
]
