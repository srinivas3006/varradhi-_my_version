from django.urls import path
from .views import CategoryAdminDetailView, CategoryAdminListCreateView, CategoryListView

urlpatterns = [
    path('',                    CategoryListView.as_view(),     name='category-list'),
    path('admin/',              CategoryAdminListCreateView.as_view(),    name='category-admin-create'),
    path('admin/<slug:slug>/',  CategoryAdminDetailView.as_view(),    name='category-admin-detail'),
]
