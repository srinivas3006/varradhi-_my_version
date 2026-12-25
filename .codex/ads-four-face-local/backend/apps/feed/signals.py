from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.db import transaction

from apps.articles.models import Article, LiveNews
from apps.feed.cache import invalidate_unified_feed
from apps.ugc.models import UserNewsSubmission


@receiver(post_save, sender=Article)
@receiver(post_delete, sender=Article)
@receiver(post_save, sender=LiveNews)
@receiver(post_delete, sender=LiveNews)
@receiver(post_save, sender=UserNewsSubmission)
@receiver(post_delete, sender=UserNewsSubmission)
def invalidate_unified_feed_cache(sender, instance, **kwargs):
    invalidate_unified_feed()


@receiver(post_save, sender=Article)
@receiver(post_delete, sender=Article)
@receiver(post_save, sender=UserNewsSubmission)
@receiver(post_delete, sender=UserNewsSubmission)
def invalidate_top_stories_cache(sender, instance, **kwargs):
    from apps.feed.top_stories_cache import invalidate_top_stories

    transaction.on_commit(invalidate_top_stories)
