from django.db import transaction
from django.utils import timezone

from apps.articles.models import Article, ArticleWorkflowLog
from apps.articles.services.article_service import ArticleService
from apps.articles.validators.workflow_validator import validate_transition
from apps.core.utils.logging import structured_log


class EditorialService:
    @staticmethod
    def submit_for_review(article: Article, actor=None, notes: str = '') -> Article:
        return EditorialService._transition(
            article,
            Article.StatusChoice.IN_REVIEW,
            ArticleWorkflowLog.Action.SUBMIT_FOR_REVIEW,
            actor,
            notes,
        )

    @staticmethod
    def approve(article: Article, actor=None, notes: str = '') -> Article:
        return EditorialService._transition(
            article,
            Article.StatusChoice.APPROVED,
            ArticleWorkflowLog.Action.APPROVE,
            actor,
            notes,
        )

    @staticmethod
    def reject(article: Article, actor=None, notes: str = '') -> Article:
        return EditorialService._transition(
            article,
            Article.StatusChoice.REJECTED,
            ArticleWorkflowLog.Action.REJECT,
            actor,
            notes,
        )

    @staticmethod
    def publish(article: Article, actor=None, notes: str = '') -> Article:
        return EditorialService._transition(
            article,
            Article.StatusChoice.PUBLISHED,
            ArticleWorkflowLog.Action.PUBLISH,
            actor,
            notes,
            published_at=timezone.now(),
            scheduled_at=None,
            invalidate_feed=True,
        )

    @staticmethod
    def archive(article: Article, actor=None, notes: str = '') -> Article:
        return EditorialService._transition(
            article,
            Article.StatusChoice.ARCHIVED,
            ArticleWorkflowLog.Action.ARCHIVE,
            actor,
            notes,
            invalidate_feed=True,
        )

    @staticmethod
    @transaction.atomic
    def _transition(
        article: Article,
        new_status: str,
        action: str,
        actor=None,
        notes: str = '',
        published_at=None,
        scheduled_at='__unchanged__',
        invalidate_feed: bool = False,
    ) -> Article:
        old_status = article.status
        validate_transition(old_status, new_status)
        article.status = new_status
        update_fields = ['status', 'updated_at']
        if published_at is not None:
            article.published_at = published_at
            update_fields.append('published_at')
        if scheduled_at != '__unchanged__':
            article.scheduled_at = scheduled_at
            update_fields.append('scheduled_at')
        article.save(update_fields=update_fields)
        ArticleWorkflowLog.objects.create(
            article=article,
            actor=actor if getattr(actor, 'is_authenticated', True) else None,
            action=action,
            old_status=old_status,
            new_status=new_status,
            notes=notes,
        )
        structured_log(
            'info',
            'article_editorial_transition',
            article_id=str(article.id),
            action=action,
            old_status=old_status,
            new_status=new_status,
            actor_id=str(getattr(actor, 'id', '') or ''),
        )
        if invalidate_feed:
            ArticleService.invalidate_feed_cache(article.language)
        return article
