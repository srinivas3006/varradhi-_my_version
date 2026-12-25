"""Best-effort metadata extraction for admin-uploaded news videos."""
from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile

from apps.core.utils.logging import structured_log

logger = logging.getLogger(__name__)


class VideoProcessingUnavailable(RuntimeError):
    pass


class NewsVideoProcessingService:
    """Extract duration and poster thumbnail from uploaded NewsVideo files.

    The service intentionally degrades gracefully. A missing ffmpeg/ffprobe
    binary must not break admin uploads; it only leaves metadata unchanged.
    """

    @staticmethod
    def enabled() -> bool:
        return bool(getattr(settings, 'ENABLE_VIDEO_PROCESSING', True))

    @staticmethod
    def _binary(name: str, default: str) -> str:
        return str(getattr(settings, name, default) or default)

    @staticmethod
    def _timeout() -> int:
        return int(getattr(settings, 'VIDEO_PROCESSING_TIMEOUT_SECONDS', 30) or 30)

    @staticmethod
    def _capture_second() -> float:
        return float(getattr(settings, 'VIDEO_THUMBNAIL_CAPTURE_SECONDS', 1.0) or 1.0)

    @classmethod
    def process_news_video(cls, video, *, force_thumbnail: bool = False) -> dict:
        if not cls.enabled():
            return {'processed': False, 'reason': 'disabled'}
        if not getattr(video, 'video_file', None):
            return {'processed': False, 'reason': 'no_video_file'}

        suffix = Path(getattr(video.video_file, 'name', '') or '').suffix or '.mp4'
        with tempfile.TemporaryDirectory(prefix='news-video-') as tmpdir:
            input_path = Path(tmpdir) / f'input{suffix}'
            thumbnail_path = Path(tmpdir) / 'thumbnail.jpg'
            cls._copy_storage_file(video.video_file, input_path)

            try:
                duration_seconds = cls._probe_duration(input_path)
            except VideoProcessingUnavailable as exc:
                structured_log('warning', 'news_video_duration_probe_unavailable', video_id=str(video.id), error=str(exc))
                duration_seconds = 0
            should_generate_thumbnail = force_thumbnail or not (video.thumbnail_file or video.thumbnail_url)
            thumbnail_bytes = b''
            if should_generate_thumbnail:
                try:
                    thumbnail_bytes = cls._extract_thumbnail(input_path, thumbnail_path)
                except VideoProcessingUnavailable as exc:
                    structured_log('warning', 'news_video_thumbnail_extract_unavailable', video_id=str(video.id), error=str(exc))
                    thumbnail_bytes = b''

        update_fields = []
        if duration_seconds and int(video.duration_seconds or 0) != duration_seconds:
            video.duration_seconds = duration_seconds
            update_fields.append('duration_seconds')

        thumbnail_saved = False
        if thumbnail_bytes:
            thumbnail_name = f'news_videos/thumbnails/{video.id}.jpg'
            video.thumbnail_file.save(thumbnail_name, ContentFile(thumbnail_bytes), save=False)
            update_fields.append('thumbnail_file')
            try:
                video.thumbnail_url = video.thumbnail_file.url
            except Exception:
                video.thumbnail_url = ''
            if video.thumbnail_url:
                update_fields.append('thumbnail_url')
            thumbnail_saved = True

        if update_fields:
            update_fields.append('updated_at')
            video.save(update_fields=list(dict.fromkeys(update_fields)))

        result = {
            'processed': bool(update_fields),
            'duration_seconds': duration_seconds,
            'thumbnail_generated': thumbnail_saved,
        }
        structured_log('info', 'news_video_processed', video_id=str(video.id), **result)
        return result

    @staticmethod
    def _copy_storage_file(field_file, input_path: Path) -> None:
        field_file.open('rb')
        try:
            with input_path.open('wb') as destination:
                for chunk in field_file.chunks():
                    destination.write(chunk)
        finally:
            try:
                field_file.close()
            except Exception:
                pass

    @classmethod
    def _probe_duration(cls, input_path: Path) -> int:
        command = [
            cls._binary('VIDEO_PROCESSING_FFPROBE_BINARY', 'ffprobe'),
            '-v', 'error',
            '-show_entries', 'format=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1',
            str(input_path),
        ]
        try:
            completed = subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=cls._timeout(),
            )
            return max(0, int(float((completed.stdout or '0').strip() or 0)))
        except FileNotFoundError as exc:
            raise VideoProcessingUnavailable('ffprobe binary is not installed.') from exc
        except Exception:
            logger.exception('news_video_duration_probe_failed')
            return 0

    @classmethod
    def _extract_thumbnail(cls, input_path: Path, thumbnail_path: Path) -> bytes:
        command = [
            cls._binary('VIDEO_PROCESSING_FFMPEG_BINARY', 'ffmpeg'),
            '-y',
            '-ss', str(cls._capture_second()),
            '-i', str(input_path),
            '-frames:v', '1',
            '-q:v', '2',
            str(thumbnail_path),
        ]
        try:
            subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=cls._timeout(),
            )
            return thumbnail_path.read_bytes() if thumbnail_path.exists() else b''
        except FileNotFoundError as exc:
            raise VideoProcessingUnavailable('ffmpeg binary is not installed.') from exc
        except Exception:
            logger.exception('news_video_thumbnail_extract_failed')
            return b''
