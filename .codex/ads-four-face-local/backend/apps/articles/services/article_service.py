"""Article service helpers extracted from legacy services module.
"""
import hashlib
import logging
from django.utils import timezone
from django.core.cache import cache

logger = logging.getLogger(__name__)

# Cache key patterns
FEED_CACHE_KEY = 'feed:{language}:{category}:page:{cursor}'
ARTICLE_DETAIL_CACHE_KEY = 'article:detail:{slug}'
ARTICLE_VIEW_COUNTER_KEY = 'incite:article:{article_id}:views'
FEED_CACHE_TTL = 60 * 5
ARTICLE_DETAIL_CACHE_TTL = 60 * 15


class ArticleService:

    @staticmethod
    def increment_view_count(article_id: str) -> int:
        key = ARTICLE_VIEW_COUNTER_KEY.format(article_id=article_id)
        try:
            return cache.incr(key)
        except ValueError:
            cache.set(key, 1, timeout=None)
            return 1

    @staticmethod
    def invalidate_article_cache(slug: str):
        cache.delete(ARTICLE_DETAIL_CACHE_KEY.format(slug=slug))

    @staticmethod
    def invalidate_feed_cache(language: str = None):
        try:
            from .. import feed_cache
            feed_cache.invalidate_all()
        except Exception:
            try:
                cache.delete_pattern(f'incite:feed:{language}:*')
            except Exception:
                try:
                    cache.delete_pattern('incite:feed:*')
                except Exception:
                    pass

    @staticmethod
    def publish_article(article):
        from ..models import Article
        article.status = Article.StatusChoice.PUBLISHED
        article.published_at = timezone.now()
        article.scheduled_at = None
        article.save(update_fields=['status', 'published_at', 'scheduled_at', 'updated_at'])
        logger.info('Article published: %s', article.slug)
        try:
            from .. import feed_cache
            if getattr(article, 'state', None) or getattr(article, 'district', None):
                feed_cache.invalidate_for_article(article)
            else:
                feed_cache.invalidate_all()
        except Exception:
            pass

    @staticmethod
    def build_url_hash(url: str) -> str:
        try:
            from ..utils import normalize_url
            normalized = normalize_url(url or '')
        except Exception:
            normalized = (url or '').strip()
        return hashlib.sha256(normalized.encode('utf-8')).hexdigest()
