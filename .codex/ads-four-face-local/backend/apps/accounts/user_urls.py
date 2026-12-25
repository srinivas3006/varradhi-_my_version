from django.urls import path

from .views import UserPreferenceUpdateView

urlpatterns = [
    path('me/preferences/', UserPreferenceUpdateView.as_view(), name='user-preferences-update'),
]
