"""Package initializer for articles services.

This file ensures the `apps.articles.services` package is visible to static
analyzers (Pylance) and makes common symbols available for simpler imports.
"""
from .tts_service import generate_tts_sync, get_tts_by_hash, _compute_hash  # re-export common helpers
from .recommendation import get_recommendations_for_user
from .article_service import ArticleService
from .youtube import fetch_youtube_video_snippet, search_latest_video_for_channel, resolve_youtube_live_status

__all__ = [
    'generate_tts_sync', 'get_tts_by_hash', '_compute_hash',
    'get_recommendations_for_user',
    'ArticleService', 'fetch_youtube_video_snippet', 'search_latest_video_for_channel', 'resolve_youtube_live_status',
]
# Note: we maintain a single implementation under the `services` package
# (article_service.py, youtube.py). This avoids ambiguous sibling `services.py` modules.
