from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
import subprocess
import tempfile

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from apps.core.utils.logging import structured_log
from apps.ugc.models import UserNewsSubmission
from apps.ugc.validators.media_validator import MediaValidationResult, validate_uploaded_media

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MediaUploadResult:
    url: str
    thumbnail_url: str
    metadata: dict
    validation: MediaValidationResult


class MediaService:
    LOCAL_PROVIDERS = {'local', 'mock'}
    DEFAULT_STORAGE_PROVIDERS = {'local', 'mock', 's3'}
    SUPPORTED_PROVIDERS = DEFAULT_STORAGE_PROVIDERS | {'cloudinary'}

    def __init__(self, provider: str | None = None):
        self.provider = (provider or getattr(settings, 'MEDIA_PROVIDER', 'local')).lower()

    def validate_media(self, file_obj, media_type: str) -> MediaValidationResult:
        return validate_uploaded_media(file_obj, media_type)

    def upload_media(self, submission: UserNewsSubmission, file_obj, media_type: str) -> MediaUploadResult:
        validation = self.validate_media(file_obj, media_type)
        if not validation.valid:
            return MediaUploadResult(
                url='',
                thumbnail_url='',
                metadata={**validation.metadata, 'provider': self.provider, 'errors': validation.errors},
                validation=validation,
            )

        safe_name = Path(getattr(file_obj, 'name', 'upload')).name
        storage_path = f'ugc/{submission.id}/{safe_name}'
        if self.provider in self.DEFAULT_STORAGE_PROVIDERS:
            saved_path = default_storage.save(storage_path, file_obj)
            if not default_storage.exists(saved_path):
                raise RuntimeError('Uploaded media could not be verified in storage.')
            url = default_storage.url(saved_path)
        elif self.provider == 'cloudinary':
            saved_path, url = self._upload_cloudinary(file_obj, storage_path, media_type)
        else:
            raise NotImplementedError(f'Unsupported media provider: {self.provider}')

        return MediaUploadResult(
            url=url,
            thumbnail_url=self.generate_thumbnail(url, media_type),
            metadata={**validation.metadata, 'provider': self.provider, 'storage_path': saved_path},
            validation=validation,
        )

    def delete_media(self, storage_path: str) -> None:
        if self.provider == 'cloudinary':
            self._delete_cloudinary(storage_path)
        elif storage_path and default_storage.exists(storage_path):
            default_storage.delete(storage_path)

    def generate_thumbnail(
        self,
        media_url: str,
        media_type: str,
        *,
        storage_path: str = '',
        thumbnail_storage_path: str = '',
    ) -> str:
        if media_type == UserNewsSubmission.MediaType.IMAGE:
            return media_url
        if media_type not in {
            UserNewsSubmission.MediaType.VIDEO,
            UserNewsSubmission.MediaType.SHORT_VIDEO,
        }:
            return ''
        if not storage_path:
            return ''
        try:
            return self._generate_video_thumbnail(
                storage_path=storage_path,
                thumbnail_storage_path=thumbnail_storage_path,
            )
        except Exception as exc:
            structured_log('warning', 'ugc_video_thumbnail_generation_failed', storage_path=storage_path, error=str(exc))
            return ''

    def _generate_video_thumbnail(self, *, storage_path: str, thumbnail_storage_path: str = '') -> str:
        if not getattr(settings, 'ENABLE_VIDEO_PROCESSING', True):
            return ''
        if not default_storage.exists(storage_path):
            raise FileNotFoundError('Uploaded media file is missing.')

        suffix = Path(storage_path).suffix or '.mp4'
        thumbnail_storage_path = thumbnail_storage_path or self._thumbnail_storage_path(storage_path)
        with tempfile.TemporaryDirectory(prefix='ugc-video-') as tmpdir:
            input_path = Path(tmpdir) / f'input{suffix}'
            thumbnail_path = Path(tmpdir) / 'thumbnail.jpg'
            self._copy_storage_file(storage_path, input_path)
            self._extract_video_thumbnail(input_path, thumbnail_path)
            if not thumbnail_path.exists():
                return ''
            if default_storage.exists(thumbnail_storage_path):
                default_storage.delete(thumbnail_storage_path)
            saved_path = default_storage.save(thumbnail_storage_path, ContentFile(thumbnail_path.read_bytes()))
        return default_storage.url(saved_path)

    @staticmethod
    def _thumbnail_storage_path(storage_path: str) -> str:
        path = Path(storage_path)
        parent = path.parent
        stem = path.stem or 'video'
        return str(parent / 'thumbnails' / f'{stem}.jpg').replace('\\', '/')

    @staticmethod
    def _copy_storage_file(storage_path: str, input_path: Path) -> None:
        with default_storage.open(storage_path, 'rb') as source, input_path.open('wb') as destination:
            for chunk in iter(lambda: source.read(1024 * 1024), b''):
                if not chunk:
                    break
                destination.write(chunk)

    @staticmethod
    def _extract_video_thumbnail(input_path: Path, thumbnail_path: Path) -> None:
        command = [
            str(getattr(settings, 'VIDEO_PROCESSING_FFMPEG_BINARY', 'ffmpeg') or 'ffmpeg'),
            '-y',
            '-ss',
            str(getattr(settings, 'VIDEO_THUMBNAIL_CAPTURE_SECONDS', 1.0) or 1.0),
            '-i',
            str(input_path),
            '-frames:v',
            '1',
            '-q:v',
            '2',
            str(thumbnail_path),
        ]
        try:
            subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=int(getattr(settings, 'VIDEO_PROCESSING_TIMEOUT_SECONDS', 30) or 30),
            )
        except FileNotFoundError:
            raise RuntimeError('ffmpeg binary is not installed.')
        except Exception as exc:
            logger.exception('ugc_video_thumbnail_extract_failed')
            raise RuntimeError('Video thumbnail extraction failed.') from exc

    def readiness(self) -> dict:
        supported = self.provider in self.SUPPORTED_PROVIDERS
        configured = self._is_configured()
        implemented = self.provider in self.DEFAULT_STORAGE_PROVIDERS or (
            self.provider == 'cloudinary' and configured and self._cloudinary_available()
        )
        return {
            'provider': self.provider,
            'supported': supported,
            'implemented': implemented,
            'configured': configured,
            'package_available': self._cloudinary_available() if self.provider == 'cloudinary' else True,
            'storage_class': default_storage.__class__.__name__,
        }

    def _is_configured(self) -> bool:
        if self.provider in {'local', 'mock'}:
            return True
        if self.provider == 's3':
            return bool(getattr(settings, 'AWS_STORAGE_BUCKET_NAME', ''))
        if self.provider == 'cloudinary':
            return bool(
                getattr(settings, 'CLOUDINARY_URL', '')
                or (
                    getattr(settings, 'CLOUDINARY_CLOUD_NAME', '')
                    and getattr(settings, 'CLOUDINARY_API_KEY', '')
                    and getattr(settings, 'CLOUDINARY_API_SECRET', '')
                )
            )
        return False

    @staticmethod
    def _cloudinary_available() -> bool:
        try:
            import cloudinary  # noqa: F401
            import cloudinary.uploader  # noqa: F401
            return True
        except ImportError:
            return False

    def _upload_cloudinary(self, file_obj, storage_path: str, media_type: str) -> tuple[str, str]:
        try:
            import cloudinary
            import cloudinary.uploader
        except ImportError as exc:
            raise NotImplementedError('Cloudinary package is not installed.') from exc

        if not self._is_configured():
            raise NotImplementedError('Cloudinary media provider is not configured.')

        if getattr(settings, 'CLOUDINARY_URL', ''):
            cloudinary.config(cloudinary_url=settings.CLOUDINARY_URL)
        else:
            cloudinary.config(
                cloud_name=settings.CLOUDINARY_CLOUD_NAME,
                api_key=settings.CLOUDINARY_API_KEY,
                api_secret=settings.CLOUDINARY_API_SECRET,
            )
        resource_type = 'video' if media_type in {
            UserNewsSubmission.MediaType.VIDEO,
            UserNewsSubmission.MediaType.SHORT_VIDEO,
        } else 'image'
        result = cloudinary.uploader.upload(
            file_obj,
            public_id=storage_path.rsplit('.', 1)[0],
            resource_type=resource_type,
            overwrite=False,
        )
        public_id = result.get('public_id') or storage_path
        url = result.get('secure_url') or result.get('url') or ''
        return public_id, url

    def _delete_cloudinary(self, public_id: str) -> None:
        if not public_id:
            return
        try:
            import cloudinary.uploader
        except ImportError:
            return
        cloudinary.uploader.destroy(public_id, invalidate=True)
