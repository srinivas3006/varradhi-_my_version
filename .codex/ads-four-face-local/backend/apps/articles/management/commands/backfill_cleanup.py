from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.articles.models import Article, LiveNews
from apps.articles.services import ArticleService
from apps.articles.utils import normalize_url, parse_published_date
from apps.articles.services import fetch_youtube_video_snippet
from requests import RequestException

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Backfill and clean Article.url_hash/source_url and LiveNews metadata.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Run without writing changes')
        parser.add_argument('--limit', type=int, default=0, help='Limit number of records to process (0 = no limit)')
        parser.add_argument('--confirm', action='store_true', help='Confirm destructive operations (deletes)')

    def handle(self, *args: Any, **options: Any) -> None:
        dry_run = options['dry_run']
        limit = options['limit']
        confirm = options['confirm']

        self.stdout.write('Starting backfill/cleanup...')

        article_stats = self._backfill_articles(dry_run=dry_run, limit=limit)
        self.stdout.write(f"Articles processed: updated={article_stats['updated']} skipped={article_stats['skipped']} errors={article_stats['errors']}")

        dup_stats = self._deduplicate_articles(dry_run=dry_run, confirm=confirm)
        self.stdout.write(f"Duplicates: found={dup_stats['found']} removed={dup_stats['removed']} skipped={dup_stats['skipped']}")

        lnews_stats = self._backfill_livenews(dry_run=dry_run, limit=limit)
        self.stdout.write(f"LiveNews processed: updated={lnews_stats['updated']} errors={lnews_stats['errors']} skipped={lnews_stats['skipped']}")

        self.stdout.write('Backfill/cleanup completed.')

    def _backfill_articles(self, dry_run: bool = True, limit: int = 0) -> dict:
        qs = Article.all_objects.order_by('created_at').iterator(chunk_size=1000)
        updated = 0
        skipped = 0
        errors = 0
        to_update = []
        processed = 0
        duplicates_map = defaultdict(list)  # url_hash -> [ids]

        for art in qs:
            if limit and processed >= limit:
                break
            processed += 1
            try:
                raw_url = (art.source_url or '').strip()
                if not raw_url:
                    skipped += 1
                    continue

                normalized = normalize_url(raw_url)
                new_hash = ArticleService.build_url_hash(normalized)

                # If another record already has this hash, mark as duplicate for later handling
                existing = Article.all_objects.filter(url_hash=new_hash).exclude(id=art.id).first()
                if existing:
                    duplicates_map[new_hash].append(art.id)
                    skipped += 1
                    continue

                changed = False
                if art.source_url != normalized:
                    art.source_url = normalized
                    changed = True

                if (not art.url_hash) or art.url_hash != new_hash:
                    art.url_hash = new_hash
                    changed = True

                # Try to re-parse published_at from metadata if present
                meta = getattr(art, 'metadata', {}) or {}
                pub_candidates = [meta.get('publishedAt'), meta.get('published_at'), meta.get('published'), meta.get('original_published')]
                pub_candidate = next((p for p in pub_candidates if p), None)
                if pub_candidate:
                    parsed = parse_published_date(pub_candidate)
                    if parsed and (not art.published_at or parsed != art.published_at):
                        art.published_at = parsed
                        changed = True

                if changed:
                    if dry_run:
                        updated += 1
                    else:
                        to_update.append(art)
                        if len(to_update) >= 500:
                            Article.objects.bulk_update(to_update, ['source_url', 'url_hash', 'published_at'])
                            updated += len(to_update)
                            to_update = []
                else:
                    skipped += 1

            except Exception as exc:
                errors += 1
                logger.exception('Article backfill error id=%s url=%s: %s', getattr(art, 'id', None), getattr(art, 'source_url', None), exc)

        # flush remaining
        if to_update and not dry_run:
            Article.objects.bulk_update(to_update, ['source_url', 'url_hash', 'published_at'])
            updated += len(to_update)

        return {'updated': updated, 'skipped': skipped, 'errors': errors, 'duplicates_map': dict(duplicates_map)}

    def _deduplicate_articles(self, dry_run: bool = True, confirm: bool = False) -> dict:
        # Find url_hash values with more than one record
        from django.db.models import Count

        dup_qs = Article.all_objects.values('url_hash').annotate(c=Count('id')).filter(c__gt=1).exclude(url_hash__isnull=True)
        found = dup_qs.count()
        removed = 0
        skipped = 0
        duplicates = []

        for row in dup_qs:
            url_hash = row['url_hash']
            qs = Article.all_objects.filter(url_hash=url_hash).order_by('-published_at', '-created_at')
            keep = qs.first()
            to_remove = list(qs.exclude(id=keep.id))
            duplicates.append({'hash': url_hash, 'keep': keep.id, 'remove': [r.id for r in to_remove]})

        if not duplicates:
            return {'found': 0, 'removed': 0, 'skipped': 0}

        # If dry-run, report and exit
        if dry_run:
            logger.info('Duplicate url_hash groups found: %d', len(duplicates))
            for d in duplicates[:50]:
                logger.info('dup group: hash=%s keep=%s remove=%s', d['hash'], d['keep'], d['remove'])
            return {'found': len(duplicates), 'removed': 0, 'skipped': len(duplicates)}

        # Confirm destructive operation
        if not confirm:
            self.stdout.write(self.style.WARNING('Destructive operation: duplicates will be deleted. Re-run with --confirm to proceed.'))
            return {'found': len(duplicates), 'removed': 0, 'skipped': len(duplicates)}

        # Perform deletions in transaction
        for d in duplicates:
            try:
                with transaction.atomic():
                    keep_id = d['keep']
                    remove_ids = d['remove']
                    # Soft-delete or delete the duplicates
                    qs_remove = Article.all_objects.filter(id__in=remove_ids)
                    for obj in qs_remove:
                        obj.delete()
                        removed += 1
            except Exception as exc:
                logger.exception('Failed removing duplicates for hash=%s: %s', d['hash'], exc)

        return {'found': len(duplicates), 'removed': removed, 'skipped': 0}

    def _backfill_livenews(self, dry_run: bool = True, limit: int = 0) -> dict:
        qs = LiveNews.objects.order_by('created_at').iterator(chunk_size=1000)
        updated = 0
        errors = 0
        skipped = 0
        to_update = []
        processed = 0

        # determine API key once
        import os
        try:
            from django.conf import settings as _settings
            api_key = getattr(_settings, 'YOUTUBE_API_KEY', None) or os.environ.get('YOUTUBE_API_KEY')
        except Exception:
            api_key = os.environ.get('YOUTUBE_API_KEY')

        for ln in qs:
            if limit and processed >= limit:
                break
            processed += 1
            try:
                changed = False
                raw = (ln.youtube_url or '').strip()
                if not raw:
                    skipped += 1
                    continue

                # Extract video id if missing
                if not ln.youtube_video_id:
                    vid = LiveNews._extract_video_id(raw)
                    if vid:
                        ln.youtube_video_id = vid
                        changed = True

                # Fetch metadata when we have a video id
                if ln.youtube_video_id:
                    try:
                        item = fetch_youtube_video_snippet(ln.youtube_video_id, api_key=api_key)
                    except RequestException as exc:
                        # fetch_youtube_video_snippet raises RequestException on network errors
                        logger.exception('YouTube fetch failed for video %s: %s', ln.youtube_video_id, exc)
                        errors += 1
                        continue
                    except Exception as exc:
                        logger.exception('Unexpected YouTube fetch error for %s: %s', ln.youtube_video_id, exc)
                        errors += 1
                        continue

                    if item:
                        snippet = item.get('snippet') or {}
                        title = (snippet.get('title') or '')[:300]
                        thumbs = snippet.get('thumbnails', {})
                        thumb = thumbs.get('high') or thumbs.get('medium') or thumbs.get('default')
                        thumb_url = thumb.get('url') if thumb else ''
                        channel = snippet.get('channelTitle') or ''

                        if ln.title != title and title:
                            ln.title = title
                            changed = True
                        if ln.thumbnail_url != thumb_url and thumb_url:
                            ln.thumbnail_url = thumb_url
                            changed = True
                        if ln.channel_name != channel and channel:
                            ln.channel_name = channel
                            changed = True

                if changed:
                    if dry_run:
                        updated += 1
                    else:
                        to_update.append(ln)
                        if len(to_update) >= 200:
                            LiveNews.objects.bulk_update(to_update, ['youtube_video_id', 'title', 'thumbnail_url', 'channel_name'])
                            updated += len(to_update)
                            to_update = []
                else:
                    skipped += 1

            except Exception as exc:
                errors += 1
                logger.exception('LiveNews backfill error id=%s url=%s: %s', getattr(ln, 'id', None), getattr(ln, 'youtube_url', None), exc)

        if to_update and not dry_run:
            LiveNews.objects.bulk_update(to_update, ['youtube_video_id', 'title', 'thumbnail_url', 'channel_name'])
            updated += len(to_update)

        return {'updated': updated, 'errors': errors, 'skipped': skipped}
