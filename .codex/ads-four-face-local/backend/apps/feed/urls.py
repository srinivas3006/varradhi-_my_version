from django.urls import path

from apps.feed.views import HomeFeedView, MostViewedContentView, TopStoriesView, UnifiedFeedView


urlpatterns = [
    path('home/', HomeFeedView.as_view(), name='home-feed'),
    path('most-viewed/', MostViewedContentView.as_view(), name='most-viewed-content'),
    path('top-stories/', TopStoriesView.as_view(), name='top-stories'),
    path('', UnifiedFeedView.as_view(), name='unified-feed'),
]
