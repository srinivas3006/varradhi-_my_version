from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache
from django.db import OperationalError, transaction
from django.db.models import F
from rest_framework.exceptions import NotFound, ValidationError

from apps.analytics.models import AnalyticsEvent
from apps.analytics.services import AnalyticsEventService
from apps.articles.models import Article, ArticleReaction


@dataclass(frozen=True)
class ReactionActor:
    user: object | None = None
    guest_actor_hash: str = ''

    @property
    def is_guest(self) -> bool:
        return not self.user and bool(self.guest_actor_hash)


class ArticleReactionService:
    @staticmethod
    def actor_from_request(request) -> ReactionActor:
        user = getattr(request, 'user', None)
        if user and getattr(user, 'is_authenticated', False):
            return ReactionActor(user=user, guest_actor_hash='')
        device_id = (request.headers.get('X-Device-ID') or '').strip()
        if not device_id:
            raise ValidationError({'device_id': 'X-Device-ID is required for guest reactions.'})
        return ReactionActor(guest_actor_hash=ArticleReactionService.hash_guest_actor(device_id))

    @staticmethod
    def hash_guest_actor(device_id: str) -> str:
        normalized = str(device_id or '').strip().lower()
        if not normalized:
            raise ValidationError({'device_id': 'X-Device-ID is required for guest reactions.'})
        secret = getattr(settings, 'VARADHI_ACTOR_HASH_SECRET', '') or getattr(settings, 'SECRET_KEY', '')
        return hmac.new(secret.encode('utf-8'), normalized.encode('utf-8'), hashlib.sha256).hexdigest()

    @staticmethod
    def get_published_article(article_id: str) -> Article:
        try:
            return Article.objects.select_for_update().get(
                id=article_id,
                status=Article.StatusChoice.PUBLISHED,
                deleted_at__isnull=True,
                published_at__isnull=False,
            )
        except Article.DoesNotExist:
            raise NotFound('Article not found.')

    @classmethod
    def set_reaction(cls, *, article_id: str, actor: ReactionActor, reaction_type: str, request=None) -> dict:
        return cls._with_database_retry(
            lambda: cls._set_reaction_once(article_id=article_id, actor=actor, reaction_type=reaction_type, request=request)
        )

    @classmethod
    def _set_reaction_once(cls, *, article_id: str, actor: ReactionActor, reaction_type: str, request=None) -> dict:
        if reaction_type not in ArticleReaction.ReactionType.values:
            raise ValidationError({'reaction_type': 'reaction_type must be like or dislike.'})
        with transaction.atomic():
            article = cls.get_published_article(article_id)
            reaction = cls._locked_reaction(article=article, actor=actor)
            previous = reaction.reaction_type if reaction else None
            changed = previous != reaction_type
            if not reaction:
                reaction = ArticleReaction.objects.create(
                    article=article,
                    user=actor.user,
                    guest_actor_hash=actor.guest_actor_hash,
                    reaction_type=reaction_type,
                )
                cls._increment(article.id, reaction_type, 1)
            elif changed:
                reaction.reaction_type = reaction_type
                reaction.save(update_fields=['reaction_type', 'updated_at'])
                cls._increment(article.id, previous, -1)
                cls._increment(article.id, reaction_type, 1)
            article = Article.objects.get(id=article.id)
            if changed:
                transaction.on_commit(lambda: cache.delete(f'article:detail:{article.slug}'))
                transaction.on_commit(lambda: cls._emit_analytics(
                    article=article,
                    actor=actor,
                    reaction=reaction_type,
                    previous_reaction=previous,
                    request=request,
                ))
            return cls._payload(article=article, reaction_type=reaction_type)

    @classmethod
    def remove_reaction(cls, *, article_id: str, actor: ReactionActor, request=None) -> dict:
        return cls._with_database_retry(
            lambda: cls._remove_reaction_once(article_id=article_id, actor=actor, request=request)
        )

    @classmethod
    def remove_reaction_by_id(cls, *, reaction_id: str) -> ArticleReaction:
        return cls._with_database_retry(
            lambda: cls._remove_reaction_by_id_once(reaction_id=reaction_id)
        )

    @classmethod
    def _remove_reaction_by_id_once(cls, *, reaction_id: str) -> ArticleReaction:
        with transaction.atomic():
            reaction = (
                ArticleReaction.objects
                .select_for_update()
                .select_related('article')
                .filter(id=reaction_id)
                .first()
            )
            if not reaction:
                raise NotFound('Reaction not found.')
            deleted = reaction
            article = reaction.article
            previous = reaction.reaction_type
            reaction.delete()
            cls._increment(article.id, previous, -1)
            transaction.on_commit(lambda: cache.delete(f'article:detail:{article.slug}'))
            return deleted

    @classmethod
    def _remove_reaction_once(cls, *, article_id: str, actor: ReactionActor, request=None) -> dict:
        with transaction.atomic():
            article = cls.get_published_article(article_id)
            reaction = cls._locked_reaction(article=article, actor=actor)
            previous = reaction.reaction_type if reaction else None
            if reaction:
                reaction.delete()
                cls._increment(article.id, previous, -1)
            article = Article.objects.get(id=article.id)
            if previous:
                transaction.on_commit(lambda: cache.delete(f'article:detail:{article.slug}'))
                transaction.on_commit(lambda: cls._emit_analytics(
                    article=article,
                    actor=actor,
                    reaction=None,
                    previous_reaction=previous,
                    request=request,
                ))
            return cls._payload(article=article, reaction_type=None)


    @staticmethod
    def _with_database_retry(operation, *, attempts: int = 8) -> dict:
        last_error = None
        for attempt in range(max(1, attempts)):
            try:
                return operation()
            except OperationalError as exc:
                last_error = exc
                message = str(exc).lower()
                retryable = any(token in message for token in ('locked', 'deadlock', 'could not serialize'))
                if not retryable or attempt >= attempts - 1:
                    raise
                time.sleep(0.1 * (attempt + 1))
        raise last_error

    @staticmethod
    def _locked_reaction(*, article: Article, actor: ReactionActor) -> ArticleReaction | None:
        qs = ArticleReaction.objects.select_for_update().filter(article=article)
        if actor.user:
            qs = qs.filter(user=actor.user)
        else:
            qs = qs.filter(guest_actor_hash=actor.guest_actor_hash)
        return qs.first()

    @staticmethod
    def _increment(article_id, reaction_type: str | None, delta: int) -> None:
        if reaction_type == ArticleReaction.ReactionType.LIKE:
            field = 'like_count'
        elif reaction_type == ArticleReaction.ReactionType.DISLIKE:
            field = 'dislike_count'
        else:
            return
        if delta < 0:
            Article.objects.filter(id=article_id, **{f'{field}__gt': 0}).update(**{field: F(field) + delta})
        else:
            Article.objects.filter(id=article_id).update(**{field: F(field) + delta})

    @staticmethod
    def _payload(*, article: Article, reaction_type: str | None) -> dict:
        return {
            'article_id': str(article.id),
            'reaction_type': reaction_type,
            'my_reaction': reaction_type,
            'like_count': int(article.like_count or 0),
            'dislike_count': int(article.dislike_count or 0),
        }

    @staticmethod
    def _emit_analytics(*, article: Article, actor: ReactionActor, reaction: str | None, previous_reaction: str | None, request=None) -> None:
        data = {
            'event_type': AnalyticsEvent.EventType.REACTION,
            'article_id': str(article.id),
            'language': article.language,
            'metadata': {
                'previous_reaction': previous_reaction,
                'reaction': reaction,
            },
        }
        if actor.user:
            AnalyticsEventService.enqueue_event(data=data, user=actor.user)
        else:
            data['guest_id'] = actor.guest_actor_hash
            data['session_id'] = actor.guest_actor_hash
            AnalyticsEventService.enqueue_event(data=data, user=None)
