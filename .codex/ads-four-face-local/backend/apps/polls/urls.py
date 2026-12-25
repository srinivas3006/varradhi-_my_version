from django.urls import path
from .views import PollListView, PollDetailView, PollVoteView, PollAdminCreateView

urlpatterns = [
    path('',                        PollListView.as_view(),         name='poll-list'),
    path('admin/',                  PollAdminCreateView.as_view(),  name='poll-admin-create'),
    path('<uuid:poll_id>/',         PollDetailView.as_view(),       name='poll-detail'),
    path('<uuid:poll_id>/vote/',    PollVoteView.as_view(),         name='poll-vote'),
]