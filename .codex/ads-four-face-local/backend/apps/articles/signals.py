from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from .models import NewsVideo
from . import video_feed_cache
from apps.core.utils.logging import structured_log
from .services import ArticleService


@receiver(post_save, sender=NewsVideo)
def newsvideo_saved(sender, instance: NewsVideo, created, **kwargs):
    try:
        structured_log('info', 'newsvideo_saved', video_id=getattr(instance, 'youtube_video_id', None), created=bool(created))
    except Exception:
        pass
    # Invalidate both feeds conservatively — small window due to short TTL
    try:
        video_feed_cache.invalidate_video_feed()
        video_feed_cache.invalidate_shorts_feed()
        structured_log('info', 'feed_cache_invalidated_on_save', video_id=getattr(instance, 'youtube_video_id', None))
    except Exception:
        structured_log('warning', 'feed_cache_invalidate_error')

    # Emit metric for shorts detection
    try:
        if getattr(instance, 'is_short', False):
            try:
                from apps.core.metrics import SHORTS_DETECTED_TOTAL
                SHORTS_DETECTED_TOTAL.inc()
            except Exception:
                pass
            structured_log('info', 'shorts_detected', video_id=getattr(instance, 'youtube_video_id', None), duration_seconds=getattr(instance, 'duration_seconds', 0))
    except Exception:
        pass


@receiver(post_delete, sender=NewsVideo)
def newsvideo_deleted(sender, instance: NewsVideo, **kwargs):
    try:
        structured_log('info', 'newsvideo_deleted', video_id=getattr(instance, 'youtube_video_id', None))
    except Exception:
        pass
    try:
        video_feed_cache.invalidate_video_feed()
        video_feed_cache.invalidate_shorts_feed()
        structured_log('info', 'feed_cache_invalidated_on_delete', video_id=getattr(instance, 'youtube_video_id', None))
    except Exception:
        structured_log('warning', 'feed_cache_invalidate_error')
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from apps.core.utils.logging import structured_log
from apps.articles.models import Article


@receiver(post_save, sender=Article)
def article_post_save(sender, instance: Article, created, **kwargs):
    """Invalidate feed caches when an article is published, deleted, or priority_score changed."""
    try:
        from . import feed_cache
    except Exception:
        return

    # If created and published, invalidate relevant caches
    try:
        # Invalidate when status changed to published or priority_score/state/district changed
        # We don't have previous instance here in simple receiver; always invalidate affected regions conservatively
        feed_cache.invalidate_for_article(instance)
        try:
            feed_cache.invalidate_article_keys(instance)
        except Exception:
            pass
        try:
            # Also invalidate article detail cache (slug-based)
            slug = getattr(instance, 'slug', None)
            if slug:
                ArticleService.invalidate_article_cache(slug)
        except Exception:
            pass
        try:
            from apps.search.services import SearchService
            SearchService.invalidate_article_cache()
        except Exception:
            pass
        structured_log('info', 'cache_invalidate_event', reason='post_save', article_id=str(instance.id), state=instance.state, district=instance.district)
    except Exception:
        pass


@receiver(post_delete, sender=Article)
def article_post_delete(sender, instance: Article, **kwargs):
    try:
        from . import feed_cache
        feed_cache.invalidate_for_article(instance)
        try:
            feed_cache.invalidate_article_keys(instance)
        except Exception:
            pass
        try:
            from apps.search.services import SearchService
            SearchService.invalidate_article_cache()
        except Exception:
            pass
        structured_log('info', 'cache_invalidate_event', reason='post_delete', article_id=str(instance.id), state=instance.state, district=instance.district)
    except Exception:
        pass


# Internal state to track whether we disabled signals so reconnect is safe and idempotent
_signal_state = {
    'article_post_save': False,
    'article_post_delete': False,
}


def disable_article_signals():
    """Disconnect Article post_save/post_delete receivers in a safe, idempotent way.

    Records which receivers were disconnected so `enable_article_signals` only
    reconnects those that this module disabled.
    """
    try:
        from django.db.models.signals import post_save as _post_save, post_delete as _post_delete
        from .models import Article as _Article
        # Attempt to disconnect; disconnect() returns True if a receiver was removed
        try:
            removed_save = _post_save.disconnect(receiver=article_post_save, sender=_Article)
        except Exception:
            removed_save = False
        try:
            removed_delete = _post_delete.disconnect(receiver=article_post_delete, sender=_Article)
        except Exception:
            removed_delete = False
        _signal_state['article_post_save'] = bool(removed_save) or bool(_signal_state.get('article_post_save'))
        _signal_state['article_post_delete'] = bool(removed_delete) or bool(_signal_state.get('article_post_delete'))
        try:
            structured_log('info', 'RSS_SIGNAL_DISCONNECT', removed_save=bool(removed_save), removed_delete=bool(removed_delete))
        except Exception:
            pass
    except Exception:
        pass


def enable_article_signals():
    """Reconnect Article signals only if they were previously disconnected by `disable_article_signals`.

    This avoids duplicate receivers and guarantees reconnect happens exactly once for
    receivers we disabled.
    """
    try:
        from django.db.models.signals import post_save as _post_save, post_delete as _post_delete
        from .models import Article as _Article
        # Only reconnect signals we removed earlier
        try:
            if _signal_state.get('article_post_save'):
                _post_save.connect(article_post_save, sender=_Article)
                _signal_state['article_post_save'] = False
        except Exception:
            pass
        try:
            if _signal_state.get('article_post_delete'):
                _post_delete.connect(article_post_delete, sender=_Article)
                _signal_state['article_post_delete'] = False
        except Exception:
            pass
        try:
            structured_log('info', 'RSS_SIGNAL_RECONNECT')
        except Exception:
            pass
    except Exception:
        pass
