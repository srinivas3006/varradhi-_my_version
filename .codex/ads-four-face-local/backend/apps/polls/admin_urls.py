from django.urls import path

from apps.polls.admin_views import (
    PollAdminCloseView,
    PollAdminDetailView,
    PollAdminListView,
    PollAdminReopenView,
    PollAdminResetVotesView,
    PollAdminResultsView,
    PollVoteAdminDetailView,
    PollVoteAdminListView,
    PollRegionAdminListView,
    PollRegionAdminDetailView,
)


urlpatterns = [
    path('regions/', PollRegionAdminListView.as_view(), name='admin-poll-region-list'),
    path('regions/<uuid:pk>/', PollRegionAdminDetailView.as_view(), name='admin-poll-region-detail'),
    path('', PollAdminListView.as_view(), name='admin-poll-list'),
    path('votes/', PollVoteAdminListView.as_view(), name='admin-poll-vote-list'),
    path('votes/<uuid:vote_id>/', PollVoteAdminDetailView.as_view(), name='admin-poll-vote-detail'),
    path('<uuid:poll_id>/', PollAdminDetailView.as_view(), name='admin-poll-detail'),
    path('<uuid:poll_id>/close/', PollAdminCloseView.as_view(), name='admin-poll-close'),
    path('<uuid:poll_id>/reopen/', PollAdminReopenView.as_view(), name='admin-poll-reopen'),
    path('<uuid:poll_id>/reset-votes/', PollAdminResetVotesView.as_view(), name='admin-poll-reset-votes'),
    path('<uuid:poll_id>/results/', PollAdminResultsView.as_view(), name='admin-poll-results'),
]
