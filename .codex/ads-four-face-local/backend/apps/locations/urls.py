from django.urls import path

from apps.locations.views import DistrictListView, LocationNearestView, LocationSearchView, StateListView, SubdistrictListView, VillageListView


urlpatterns = [
    path('states/', StateListView.as_view(), name='location-state-list'),
    path('districts/', DistrictListView.as_view(), name='location-district-list'),
    path('subdistricts/', SubdistrictListView.as_view(), name='location-subdistrict-list'),
    path('villages/', VillageListView.as_view(), name='location-village-list'),
    path('search/', LocationSearchView.as_view(), name='location-search'),
    path('nearest/', LocationNearestView.as_view(), name='location-nearest'),
]
