from __future__ import annotations


class RecommendationService:
    """Thin orchestration facade around existing selectors and recommendation logic."""

    def feed_queryset(self, *args, **kwargs):
        from apps.articles.selectors import get_feed_queryset

        return get_feed_queryset(*args, **kwargs)

    def recommendations_for_user(self, *args, **kwargs):
        from apps.articles.services.recommendation import get_recommendations_for_user

        return get_recommendations_for_user(*args, **kwargs)