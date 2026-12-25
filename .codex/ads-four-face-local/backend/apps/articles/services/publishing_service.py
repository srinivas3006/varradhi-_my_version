from __future__ import annotations

import logging
import os
import re
import time
import requests

from celery.exceptions import MaxRetriesExceededError
from django.conf import settings
from django.db import DatabaseError, IntegrityError
from django.utils import timezone
from django.utils.html import strip_tags
from requests.exceptions import RequestException

from apps.core.utils.logging import structured_log
from apps.articles.normalization import normalize_newsapi_item as _normalize_newsapi_item
from apps.articles.normalization import normalize_gnews_item as _normalize_gnews_item
from apps.articles.persistence.article_persistence import persist_articles as _persist_normalized_items

logger = logging.getLogger(__name__)

class PublishingService:
    def run(self, task_self):
        """
        Runs every minute via Celery Beat.
        Publishes scheduled articles and blogs where scheduled_at <= now.
        """
        from apps.articles.selectors import get_articles_due_for_publishing
        from apps.articles.services import ArticleService
        from apps.articles.models import Blog

        articles = list(get_articles_due_for_publishing())
        published_articles = 0
        published_blogs = 0

        for article in articles:
            try:
                ArticleService.publish_article(article)
                published_articles += 1
            except Exception as exc:
                logger.exception('Failed to publish scheduled article %s: %s', article.id, exc)

        due_blogs = Blog.objects.filter(
            is_published=False,
            scheduled_at__isnull=False,
            scheduled_at__lte=timezone.now(),
            deleted_at__isnull=True,
        )
        for blog in due_blogs:
            try:
                blog.is_published = True
                blog.published_at = timezone.now()
                blog.save(update_fields=['is_published', 'published_at', 'updated_at'])
                published_blogs += 1
            except Exception as exc:
                logger.exception('Failed to publish scheduled blog %s: %s', blog.id, exc)

        if published_articles or published_blogs:
            logger.info(
                'Published scheduled content. articles=%d blogs=%d',
                published_articles,
                published_blogs,
            )
