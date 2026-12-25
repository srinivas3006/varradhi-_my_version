from django.urls import path

from apps.categories.views import CategoryAdminDetailView, CategoryAdminListCreateView


urlpatterns = [
    path('', CategoryAdminListCreateView.as_view(), name='admin-category-list-create'),
    path('<slug:slug>/', CategoryAdminDetailView.as_view(), name='admin-category-detail'),
]
