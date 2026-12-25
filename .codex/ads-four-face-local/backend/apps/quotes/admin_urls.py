from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import QuoteAdminViewSet

router = DefaultRouter()
router.register('', QuoteAdminViewSet, basename='admin-quote')

urlpatterns = [
    path('', include(router.urls)),
]
