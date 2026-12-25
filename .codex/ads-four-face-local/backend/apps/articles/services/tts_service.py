"""Text-to-Speech service for articles and blogs.

Provides a simple gTTS-based generator with caching via `TTSCache` model.
"""
from __future__ import annotations

from __future__ import annotations

import hashlib
import io
import logging
import time

from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.utils import timezone

from gtts import gTTS

from apps.articles.models import TTSCache

logger = logging.getLogger(__name__)


class TTSGenerationError(RuntimeError):
    """Raised when TTS generation fails."""


def _compute_hash(content: str) -> str:
    return hashlib.md5(content.encode('utf-8'), usedforsecurity=False).hexdigest()


def generate_tts_sync(content: str, lang: str = 'en', object_type: str = '', object_id=None, max_wait: int = 10) -> TTSCache:
    """Synchronously generate TTS, using caching and a distributed lock to avoid duplicate work.

    - If a cached `TTSCache` exists, returns it (cache hit).
    - Uses a Redis-backed lock (`django.core.cache`) keyed by content hash to prevent concurrent generation.
    - Creates a DB record early to mark progress and updates it with the saved file.
    - On failure, removes any incomplete DB record and releases the lock.
    """
    if not content:
        raise ValueError('Content is required to generate TTS')

    content_hash = _compute_hash(content)

    # Fast path: return existing with file
    existing = TTSCache.objects.filter(content_hash=content_hash).first()
    if existing and existing.file and existing.status == 'success':
        logger.debug('TTS cache hit: %s', content_hash)
        try:
            # increment metric
            cache.incr('tts:stats:cache_hits')
        except Exception:
            try:
                cache.set('tts:stats:cache_hits', 1)
            except Exception:
                pass
        return existing

    lock_key = f'tts_lock:{content_hash}'
    have_lock = cache.add(lock_key, '1', timeout=300)  # 5 minutes lock

    if not have_lock:
        # Another worker is generating; wait for it to finish up to max_wait seconds
        logger.debug('Waiting for existing TTS generation for %s', content_hash)
        waited = 0
        interval = 0.5
        while waited < max_wait:
            time.sleep(interval)
            waited += interval
            existing = TTSCache.objects.filter(content_hash=content_hash).first()
            if existing and existing.file:
                logger.debug('TTS became available after wait: %s', content_hash)
                return existing
        # Timeout waiting
        logger.warning('Timeout waiting for concurrent TTS generation for %s', content_hash)
        raise TTSGenerationError('Timeout waiting for TTS generation')

    # We hold the lock — perform generation
    try:
        # Create a placeholder record to indicate generation in progress
        try:
            with transaction.atomic():
                obj = TTSCache.objects.create(
                    content_hash=content_hash,
                    content_type=object_type or '',
                    object_id=object_id,
                )
                obj.status = 'pending'
                obj.attempts = 0
                obj.save(update_fields=['status', 'attempts'])
        except IntegrityError:
            # Another process created the record concurrently
            obj = TTSCache.objects.filter(content_hash=content_hash).first()

        # If file already present (race), return it
        if obj and obj.file:
            logger.debug('TTS cache present after create race: %s', content_hash)
            return obj

        # Generate audio using gTTS
        try:
            tts = gTTS(text=content, lang=lang)
            fp = io.BytesIO()
            tts.write_to_fp(fp)
            fp.seek(0)

            filename = f'tts/{timezone.now().strftime("%Y/%m/%d")}/{content_hash}.mp3'
            saved_name = default_storage.save(filename, ContentFile(fp.read()))

            # Update record
            obj.file = saved_name
            obj.status = 'success'
            obj.attempts = (obj.attempts or 0) + 1
            obj.failure_reason = ''
            obj.save(update_fields=['file', 'status', 'attempts', 'failure_reason'])

            # If using S3, try to ensure cache-control header is set for CDN
            try:
                from django.conf import settings
                if getattr(settings, 'AWS_S3_BUCKET_NAME', None) or getattr(settings, 'AWS_STORAGE_BUCKET_NAME', None):
                    try:
                        import boto3
                        s3 = boto3.client('s3')
                        bucket = getattr(settings, 'AWS_STORAGE_BUCKET_NAME', '') or getattr(settings, 'AWS_S3_BUCKET_NAME', '')
                        key = saved_name
                        # Copy object onto itself to update metadata (CacheControl)
                        s3.copy_object(Bucket=bucket, CopySource={'Bucket': bucket, 'Key': key}, Key=key, CacheControl='max-age=86400', MetadataDirective='REPLACE')
                    except Exception:
                        logger.exception('Failed to set S3 cache control for %s', saved_name)
            except Exception:
                pass

            # increment metric
            try:
                cache.incr('tts:stats:generated')
            except Exception:
                try:
                    cache.set('tts:stats:generated', 1)
                except Exception:
                    pass

            logger.info('TTS generated and saved: %s -> %s', content_hash, saved_name)
            return obj

        except Exception as e:
            logger.exception('gTTS generation failed for hash %s: %s', content_hash, e)
            # mark placeholder record as failed and store reason
            try:
                obj.attempts = (obj.attempts or 0) + 1
                obj.status = 'failed'
                obj.failure_reason = str(e)
                obj.save(update_fields=['attempts', 'status', 'failure_reason'])
            except Exception:
                logger.exception('Failed updating TTSCache failure for %s', content_hash)

            # increment failure metric
            try:
                cache.incr('tts:stats:failures')
            except Exception:
                try:
                    cache.set('tts:stats:failures', 1)
                except Exception:
                    pass

            raise TTSGenerationError('gTTS generation failed') from e

    finally:
        # Release lock
        try:
            cache.delete(lock_key)
        except Exception:
            logger.exception('Failed deleting tts lock %s', lock_key)


def get_tts_by_hash(content_hash: str) -> TTSCache | None:
    """Return TTSCache by content_hash if exists and has file."""
    obj = TTSCache.objects.filter(content_hash=content_hash).first()
    if obj and obj.file:
        return obj
    return None
