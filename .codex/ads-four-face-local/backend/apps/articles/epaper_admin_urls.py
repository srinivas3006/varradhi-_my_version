from django.urls import path

from apps.articles.epaper_admin_views import (
    EPaperAdminActivateView,
    EPaperAdminDeactivateView,
    EPaperAdminDetailView,
    EPaperAdminListCreateView,
)


urlpatterns = [
    path('', EPaperAdminListCreateView.as_view(), name='admin-epaper-list-create'),
    path('<uuid:epaper_id>/', EPaperAdminDetailView.as_view(), name='admin-epaper-detail'),
    path('<uuid:epaper_id>/activate/', EPaperAdminActivateView.as_view(), name='admin-epaper-activate'),
    path('<uuid:epaper_id>/deactivate/', EPaperAdminDeactivateView.as_view(), name='admin-epaper-deactivate'),
]
