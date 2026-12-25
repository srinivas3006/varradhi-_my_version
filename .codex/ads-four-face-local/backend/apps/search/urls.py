from django.urls import path
from .views import SearchView, TrendingSearchView, ZeroResultSearchView

urlpatterns = [
    path('',                SearchView.as_view(),           name='search'),
    path('trending/',       TrendingSearchView.as_view(),   name='search-trending'),
    path('zero-results/',   ZeroResultSearchView.as_view(), name='search-zero-results'),
]