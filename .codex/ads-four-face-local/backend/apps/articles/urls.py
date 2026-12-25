from django.urls import path
from .views import (
    FeedView, FeaturedArticlesView, ArticleDetailView, ArticleReactionAPIView,
    ArticleReportAPIView,
    ArticleCommentDetailAPIView, ArticleCommentListCreateAPIView, ArticleCommentReportAPIView,
    ArticleCreateView, BlogListView, EditorialQueueView, LiveNewsListView, EPaperListView, VideoFeedView, ShortsFeedView,
)
from .views import TTSAPIView, TTSStatusAPIView
from .views_stats import TTSStatsAPIView
from .views import RecommendationsAPIView
from .views import (
    RecommendationImpressionAPIView, RecommendationClickAPIView,
    RecommendationDwellAPIView, RecommendationMetricsAPIView,
)

urlpatterns = [
    # ── Feed ──────────────────────────────────────────────────────────────────
    path('feed/',           FeedView.as_view(),              name='article-feed'),
    path('featured/',       FeaturedArticlesView.as_view(),  name='article-featured'),
    path('recommendations/', RecommendationsAPIView.as_view(), name='article-recommendations'),
    path('recommendation/impression/', RecommendationImpressionAPIView.as_view(), name='recommendation-impression'),
    path('recommendation/click/', RecommendationClickAPIView.as_view(), name='recommendation-click'),
    path('recommendation/dwell/', RecommendationDwellAPIView.as_view(), name='recommendation-dwell'),
    path('recommendation-metrics/', RecommendationMetricsAPIView.as_view(), name='recommendation-metrics'),
    path('<uuid:article_id>/reaction/', ArticleReactionAPIView.as_view(), name='article-reaction'),
    path('<uuid:article_id>/report/', ArticleReportAPIView.as_view(), name='article-report'),
    path('<uuid:article_id>/comments/', ArticleCommentListCreateAPIView.as_view(), name='article-comments'),
    path('comments/<uuid:comment_id>/', ArticleCommentDetailAPIView.as_view(), name='article-comment-detail'),
    path('comments/<uuid:comment_id>/report/', ArticleCommentReportAPIView.as_view(), name='article-comment-report'),

    # ── Content Types ─────────────────────────────────────────────────────────
    path('blogs/',          BlogListView.as_view(),          name='blog-list'),
    path('live/',           LiveNewsListView.as_view(),       name='live-news-list'),
    path('video-feed/',     VideoFeedView.as_view(),          name='video-feed'),
    path('shorts-feed/',    ShortsFeedView.as_view(),         name='shorts-feed'),
    path('epapers/',        EPaperListView.as_view(),         name='epaper-list'),
    path('tts/',             TTSAPIView.as_view(),            name='tts'),
    path('tts/status/<str:task_id>/', TTSStatusAPIView.as_view(), name='tts-status'),
    path('tts/stats/',          TTSStatsAPIView.as_view(),     name='tts-stats'),
    path('editorial/queue/', EditorialQueueView.as_view(), name='article-editorial-queue'),

    # ── Article CRUD ──────────────────────────────────────────────────────────
    path('',                ArticleCreateView.as_view(),     name='article-create'),
    path('<slug:slug>/',    ArticleDetailView.as_view(),     name='article-detail'),
]
