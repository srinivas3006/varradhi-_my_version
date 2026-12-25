from __future__ import annotations

import hashlib
import logging

from celery.exceptions import MaxRetriesExceededError
from django.core.files.storage import default_storage

from apps.articles.models import TTSCache
from apps.articles.services.tts_service import generate_tts_sync
from apps.core.utils.logging import structured_log

logger = logging.getLogger(__name__)


class TTSTaskService:
    def run(self, task_self, content: str, language: str = 'en', object_type: str = '', object_id=None, force_regenerate: bool = False, request_id: str | None = None):
        """Celery task: generate TTS and return metadata.

        Retries on failure up to 3 times with exponential backoff.
        Returns a dict with `tts_id` and `file_url` on success.
        """
        try:
            # If forced regeneration requested, remove any existing successful cache
            if force_regenerate:
                try:
                    ch = hashlib.md5(content.encode('utf-8'), usedforsecurity=False).hexdigest()
                    existing = TTSCache.objects.filter(content_hash=ch, status='success').first()
                    if existing:
                        try:
                            if existing.file:
                                default_storage.delete(existing.file.name)
                        except Exception:
                            logger.exception('Failed deleting existing TTS file for force_regenerate')
                        existing.delete()
                        structured_log('info', 'tts_force_regenerate_cleanup', content_hash=ch)
                except Exception:
                    logger.exception('Error handling force_regenerate cleanup')

            # generate_tts_sync already handles cache checking and locking
            tts_obj = generate_tts_sync(content=content, lang=language, object_type=object_type, object_id=object_id)
            file_url = ''
            try:
                file_url = tts_obj.file.url
            except Exception:
                file_url = ''

            structured_log('info', 'tts_task_success', task_id=task_self.request.id, tts_id=str(tts_obj.id), content_hash=tts_obj.content_hash, user_id=getattr(task_self.request, 'user_id', None), request_id=request_id)
            try:
                # increment generated stat
                from django.core.cache import cache
                cache.incr('tts:stats:generated')
            except Exception:
                try:
                    from django.core.cache import cache
                    cache.set('tts:stats:generated', 1)
                except Exception:
                    pass

            return {'tts_id': str(tts_obj.id), 'file_url': file_url}

        except Exception as exc:
            logger.exception('TTS generation failed: %s', exc)
            try:
                raise task_self.retry(exc=exc)
            except MaxRetriesExceededError:
                structured_log('error', 'tts_task_failed', error=str(exc), request_id=request_id)
                return {'status': 'failed', 'error': str(exc)}
