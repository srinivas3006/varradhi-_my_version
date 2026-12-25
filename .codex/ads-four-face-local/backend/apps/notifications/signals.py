"""Observe public transitions, never individual gallery uploads."""
from django.db.models.signals import pre_save, post_save
from django.dispatch import receiver
from django.conf import settings

from .publication import PublicationNotificationService as Publications


def content_kind(sender):
    return {'articles.article': 'article', 'posters.poster': 'poster', 'quotes.quote': 'quote', 'ugc.usernewssubmission': 'ugc'}.get(sender._meta.label_lower)


def media_parent(sender, instance):
    label = sender._meta.label_lower
    if label == 'posters.posterimage':
        return 'poster', instance.poster
    if label == 'ugc.usernewssubmissionmedia':
        return 'ugc', instance.submission
    return None, None


@receiver(pre_save, dispatch_uid='notification_publication_before')
def publication_before(sender, instance, raw=False, **kwargs):
    kind = content_kind(sender)
    if not kind or raw or not getattr(settings, 'AUTOMATIC_PUBLICATION_NOTIFICATIONS', True):
        return
    previous = sender.objects.filter(pk=instance.pk).first() if instance.pk else None
    instance._notification_was_public = Publications.visible(kind, previous)
    instance._notification_previous_status = getattr(previous, 'status', None)


@receiver(post_save, dispatch_uid='notification_publication_after')
def publication_after(sender, instance, created, raw=False, **kwargs):
    direct_content = True
    kind = content_kind(sender)
    if raw:
        return
    if not kind:
        direct_content = False
        kind, instance = media_parent(sender, instance)
    if not kind or getattr(instance, '_notification_was_public', False):
        return
    if direct_content and kind in {'poster', 'quote'} and created:
        return
    if kind == 'article' and getattr(instance, '_notification_previous_status', None) == 'archived':
        return
    Publications.record(kind, instance)
