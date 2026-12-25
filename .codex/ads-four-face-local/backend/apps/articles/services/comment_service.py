from __future__ import annotations

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.analytics.models import AnalyticsEvent
from apps.analytics.services import AnalyticsEventService
from apps.articles.models import Article, ArticleComment, ArticleCommentModerationLog, ArticleCommentReport


class ArticleCommentService:
    MAX_CONTENT_LENGTH = 1000
    AUTHOR_VISIBLE_STATUSES = {ArticleComment.Status.PENDING, ArticleComment.Status.HELD}
    EDITABLE_STATUSES = {ArticleComment.Status.PENDING, ArticleComment.Status.HELD, ArticleComment.Status.PUBLISHED}
    PUBLIC_STATUS = ArticleComment.Status.PUBLISHED

    ALLOWED_TRANSITIONS = {
        ArticleComment.Status.PENDING: {
            ArticleComment.Status.PUBLISHED,
            ArticleComment.Status.HELD,
            ArticleComment.Status.REJECTED,
            ArticleComment.Status.DELETED,
        },
        ArticleComment.Status.HELD: {
            ArticleComment.Status.PUBLISHED,
            ArticleComment.Status.REJECTED,
            ArticleComment.Status.DELETED,
        },
        ArticleComment.Status.PUBLISHED: {
            ArticleComment.Status.HIDDEN,
            ArticleComment.Status.DELETED,
            ArticleComment.Status.PENDING,
        },
        ArticleComment.Status.HIDDEN: {ArticleComment.Status.PUBLISHED},
        ArticleComment.Status.REJECTED: set(),
        ArticleComment.Status.DELETED: set(),
    }

    @classmethod
    def normalize_content(cls, content: str) -> str:
        text = str(content or '').strip()
        if not text:
            raise ValidationError({'content': 'Comment cannot be empty.'})
        if len(text) > cls.MAX_CONTENT_LENGTH:
            raise ValidationError({'content': f'Comment must be {cls.MAX_CONTENT_LENGTH} characters or shorter.'})
        return text

    @staticmethod
    def get_public_article(article_id: str) -> Article:
        try:
            return Article.objects.select_for_update().get(
                id=article_id,
                status=Article.StatusChoice.PUBLISHED,
                deleted_at__isnull=True,
                published_at__isnull=False,
            )
        except Article.DoesNotExist as exc:
            raise NotFound('Article not found.') from exc

    @classmethod
    def create_comment(cls, *, article_id: str, author, content: str, parent_id: str | None = None, request=None) -> ArticleComment:
        if not author or not getattr(author, 'is_authenticated', False):
            raise PermissionDenied('Authentication required.')
        normalized = cls.normalize_content(content)
        with transaction.atomic():
            article = cls.get_public_article(article_id)
            parent = cls._resolve_parent(article=article, parent_id=parent_id)
            comment = ArticleComment.objects.create(
                article=article,
                author=author,
                parent=parent,
                content=normalized,
                status=ArticleComment.Status.PENDING,
            )
            cls._log_transition(
                comment=comment,
                from_status='',
                to_status=comment.status,
                actor=author,
                source=ArticleCommentModerationLog.Source.USER,
                reason='created',
            )
            transaction.on_commit(lambda: cls._emit_analytics(
                event_type=AnalyticsEvent.EventType.COMMENT_REPLY_CREATED if parent else AnalyticsEvent.EventType.COMMENT_CREATED,
                comment=comment,
                actor=author,
                request=request,
            ))
            return comment

    @staticmethod
    def _resolve_parent(*, article: Article, parent_id: str | None) -> ArticleComment | None:
        if not parent_id:
            return None
        try:
            parent = ArticleComment.objects.select_for_update().get(id=parent_id, article=article)
        except ArticleComment.DoesNotExist as exc:
            raise ValidationError({'parent_id': 'Parent comment not found for this article.'}) from exc
        if parent.parent_id:
            raise ValidationError({'parent_id': 'Reply-to-reply is not supported.'})
        if parent.status != ArticleComment.Status.PUBLISHED or parent.deleted_at is not None:
            raise ValidationError({'parent_id': 'Parent comment is not eligible for replies.'})
        return parent

    @classmethod
    def edit_comment(cls, *, comment_id: str, actor, content: str, request=None) -> ArticleComment:
        if not actor or not getattr(actor, 'is_authenticated', False):
            raise PermissionDenied('Authentication required.')
        normalized = cls.normalize_content(content)
        with transaction.atomic():
            comment = cls._locked_comment(comment_id)
            if comment.author_id != actor.id:
                raise PermissionDenied('You can edit only your own comment.')
            if comment.status not in cls.EDITABLE_STATUSES:
                raise ValidationError({'status': 'This comment cannot be edited.'})
            old_status = comment.status
            comment.content = normalized
            comment.edited_at = timezone.now()
            update_fields = ['content', 'edited_at', 'updated_at']
            new_status = old_status
            if old_status == ArticleComment.Status.PUBLISHED:
                new_status = ArticleComment.Status.PENDING
                comment.status = new_status
                update_fields.append('status')
                cls._adjust_article_comment_count(comment.article_id, -1)
            comment.save(update_fields=update_fields)
            if new_status != old_status:
                cls._log_transition(
                    comment=comment,
                    from_status=old_status,
                    to_status=new_status,
                    actor=actor,
                    source=ArticleCommentModerationLog.Source.AUTHOR_EDIT,
                    reason='edited',
                )
                transaction.on_commit(lambda: cls._invalidate_article_caches(comment.article))
            return comment

    @classmethod
    def delete_comment(cls, *, comment_id: str, actor, reason: str = '', request=None) -> ArticleComment:
        if not actor or not getattr(actor, 'is_authenticated', False):
            raise PermissionDenied('Authentication required.')
        with transaction.atomic():
            comment = cls._locked_comment(comment_id)
            if not (comment.author_id == actor.id or getattr(actor, 'is_admin', False) or getattr(actor, 'is_staff', False)):
                raise PermissionDenied('You can delete only your own comment.')
            if comment.status == ArticleComment.Status.DELETED:
                return comment
            return cls._transition_locked(
                comment=comment,
                new_status=ArticleComment.Status.DELETED,
                actor=actor,
                source=ArticleCommentModerationLog.Source.MODERATOR if getattr(actor, 'is_admin', False) or getattr(actor, 'is_staff', False) else ArticleCommentModerationLog.Source.USER,
                reason=reason or 'deleted',
                delete=True,
                request=request,
            )

    @classmethod
    def moderate(cls, *, comment_id: str, new_status: str, actor, reason: str = '', request=None) -> ArticleComment:
        if not actor or not getattr(actor, 'is_authenticated', False) or not getattr(actor, 'is_admin', False):
            raise PermissionDenied('Admin permission required.')
        if new_status not in ArticleComment.Status.values:
            raise ValidationError({'status': 'Invalid comment status.'})
        with transaction.atomic():
            comment = cls._locked_comment(comment_id)
            return cls._transition_locked(
                comment=comment,
                new_status=new_status,
                actor=actor,
                source=ArticleCommentModerationLog.Source.MODERATOR,
                reason=reason,
                request=request,
            )

    @classmethod
    def report_comment(cls, *, comment_id: str, reporter, reason: str, notes: str = '', request=None) -> tuple[ArticleCommentReport, bool]:
        if not reporter or not getattr(reporter, 'is_authenticated', False):
            raise PermissionDenied('Authentication required.')
        reason = str(reason or '').strip()
        if reason not in ArticleCommentReport.Reason.values:
            raise ValidationError({'reason': 'Invalid report reason.'})
        notes = str(notes or '').strip()
        if len(notes) > 1000:
            raise ValidationError({'notes': 'Notes must be 1000 characters or shorter.'})
        try:
            comment = ArticleComment.objects.select_related('article', 'author').get(
                id=comment_id,
                article__status=Article.StatusChoice.PUBLISHED,
                article__deleted_at__isnull=True,
                article__published_at__isnull=False,
                status=ArticleComment.Status.PUBLISHED,
                deleted_at__isnull=True,
            )
        except ArticleComment.DoesNotExist as exc:
            raise NotFound('Comment not found.') from exc
        if comment.author_id == reporter.id:
            raise ValidationError({'comment': 'You cannot report your own comment.'})

        try:
            with transaction.atomic():
                report, created = ArticleCommentReport.objects.get_or_create(
                    comment=comment,
                    reporter=reporter,
                    defaults={'reason': reason, 'notes': notes},
                )
                if not created and report.status == ArticleCommentReport.Status.PENDING:
                    report.reason = reason
                    report.notes = notes
                    report.save(update_fields=['reason', 'notes', 'updated_at'])
                if created:
                    transaction.on_commit(lambda: cls._emit_analytics(
                        event_type=AnalyticsEvent.EventType.COMMENT_REPORTED,
                        comment=comment,
                        actor=reporter,
                        request=request,
                    ))
                return report, created
        except IntegrityError:
            return ArticleCommentReport.objects.get(comment=comment, reporter=reporter), False

    @classmethod
    def _locked_comment(cls, comment_id: str) -> ArticleComment:
        try:
            return (
                ArticleComment.objects
                .select_for_update()
                .select_related('article', 'author')
                .get(
                    id=comment_id,
                    article__status=Article.StatusChoice.PUBLISHED,
                    article__deleted_at__isnull=True,
                    article__published_at__isnull=False,
                )
            )
        except ArticleComment.DoesNotExist as exc:
            raise NotFound('Comment not found.') from exc

    @classmethod
    def _transition_locked(
        cls,
        *,
        comment: ArticleComment,
        new_status: str,
        actor,
        source: str,
        reason: str = '',
        delete: bool = False,
        request=None,
    ) -> ArticleComment:
        old_status = comment.status
        if old_status == new_status and not delete:
            return comment
        if new_status not in cls.ALLOWED_TRANSITIONS.get(old_status, set()):
            raise ValidationError({'status': f'Invalid comment transition: {old_status} -> {new_status}.'})

        public_delta = cls._public_count_delta(old_status, new_status)
        if public_delta:
            cls._adjust_article_comment_count(comment.article_id, public_delta)

        comment.status = new_status
        comment.moderation_reason = reason if source == ArticleCommentModerationLog.Source.MODERATOR else comment.moderation_reason
        update_fields = ['status', 'moderation_reason', 'updated_at']
        if source == ArticleCommentModerationLog.Source.MODERATOR:
            comment.reviewed_by = actor
            comment.reviewed_at = timezone.now()
            update_fields.extend(['reviewed_by', 'reviewed_at'])
        if delete:
            comment.deleted_at = timezone.now()
            comment.deleted_by = actor
            comment.delete_reason = reason
            update_fields.extend(['deleted_at', 'deleted_by', 'delete_reason'])
        comment.save(update_fields=update_fields)

        cls._log_transition(
            comment=comment,
            from_status=old_status,
            to_status=new_status,
            actor=actor,
            source=source,
            reason=reason,
        )
        transaction.on_commit(lambda: cls._invalidate_article_caches(comment.article))
        event_type = cls._event_type_for_transition(old_status, new_status)
        if event_type:
            transaction.on_commit(lambda: cls._emit_analytics(
                event_type=event_type,
                comment=comment,
                actor=actor,
                request=request,
            ))
        return comment

    @staticmethod
    def _public_count_delta(old_status: str, new_status: str) -> int:
        was_public = old_status == ArticleComment.Status.PUBLISHED
        is_public = new_status == ArticleComment.Status.PUBLISHED
        if was_public == is_public:
            return 0
        return 1 if is_public else -1

    @staticmethod
    def _adjust_article_comment_count(article_id, delta: int) -> None:
        if delta < 0:
            Article.objects.filter(id=article_id, comment_count__gt=0).update(comment_count=F('comment_count') + delta)
        elif delta > 0:
            Article.objects.filter(id=article_id).update(comment_count=F('comment_count') + delta)

    @staticmethod
    def _log_transition(*, comment: ArticleComment, from_status: str, to_status: str, actor=None, source: str, reason: str = '', metadata: dict | None = None) -> None:
        ArticleCommentModerationLog.objects.create(
            comment=comment,
            from_status=from_status or '',
            to_status=to_status,
            actor=actor if getattr(actor, 'is_authenticated', True) else None,
            source=source,
            reason=reason or '',
            metadata=metadata or {},
        )

    @staticmethod
    def _event_type_for_transition(old_status: str, new_status: str) -> str | None:
        if new_status == ArticleComment.Status.PUBLISHED:
            return AnalyticsEvent.EventType.COMMENT_PUBLISHED
        if new_status == ArticleComment.Status.DELETED:
            return AnalyticsEvent.EventType.COMMENT_DELETED
        return None

    @staticmethod
    def _invalidate_article_caches(article: Article) -> None:
        try:
            from apps.articles import feed_cache
            feed_cache.invalidate_for_article(article)
        except Exception:
            pass
        try:
            cache.delete(f'article:detail:{article.slug}')
        except Exception:
            pass

    @staticmethod
    def _emit_analytics(*, event_type: str, comment: ArticleComment, actor=None, request=None) -> None:
        AnalyticsEventService.enqueue_event(
            data={
                'event_type': event_type,
                'article_id': str(comment.article_id),
                'language': getattr(comment.article, 'language', ''),
                'metadata': {
                    'comment_id': str(comment.id),
                    'parent_id': str(comment.parent_id) if comment.parent_id else None,
                    'status': comment.status,
                },
            },
            user=actor,
        )
