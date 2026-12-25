from urllib.parse import urlparse
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError


def validate_media_url(value: str) -> None:
    parsed = urlparse(value)
    if parsed.scheme not in {'http', 'https'} or not parsed.netloc:
        raise ValidationError('Enter a valid media URL.')


@dataclass(frozen=True)
class MediaValidationResult:
    valid: bool
    status: str
    errors: list[str]
    metadata: dict


def validate_uploaded_media(file_obj, media_type: str) -> MediaValidationResult:
    content_type = getattr(file_obj, 'content_type', '') or ''
    size = int(getattr(file_obj, 'size', 0) or 0)
    name = getattr(file_obj, 'name', '') or ''
    extension = Path(name).suffix.lower()
    allowed_types = set(getattr(settings, 'ALLOWED_TYPES', []))
    errors = []

    if allowed_types and content_type not in allowed_types:
        errors.append('Invalid MIME type.')

    if media_type == 'IMAGE':
        max_bytes = int(getattr(settings, 'MAX_IMAGE_MB', 5)) * 1024 * 1024
        if extension not in {'.jpg', '.jpeg', '.png', '.webp'}:
            errors.append('Invalid image extension.')
        if not _valid_image_signature(file_obj):
            errors.append('Invalid file signature.')
    else:
        max_bytes = int(getattr(settings, 'MAX_VIDEO_MB', 50)) * 1024 * 1024
        if extension not in {'.mp4', '.mov', '.webm'}:
            errors.append('Invalid video extension.')
        if not _valid_video_signature(file_obj, extension, content_type):
            errors.append('Invalid file signature.')

    if size > max_bytes:
        errors.append('File too large.')

    metadata = {
        'filename': name,
        'content_type': content_type,
        'size': size,
        'extension': extension,
        'duration_checked': False,
        'dimensions_checked': False,
    }
    return MediaValidationResult(
        valid=not errors,
        status='VALID' if not errors else 'INVALID',
        errors=errors,
        metadata=metadata,
    )


def _reset_file_pointer(file_obj, position: int = 0) -> None:
    try:
        file_obj.seek(position)
    except Exception:
        pass


def _valid_image_signature(file_obj) -> bool:
    try:
        position = file_obj.tell()
    except Exception:
        position = 0
    try:
        from PIL import Image

        _reset_file_pointer(file_obj, 0)
        image = Image.open(file_obj)
        image.verify()
        return True
    except Exception:
        return False
    finally:
        _reset_file_pointer(file_obj, position)


def _read_header(file_obj, size: int = 64) -> bytes:
    try:
        position = file_obj.tell()
    except Exception:
        position = 0
    try:
        _reset_file_pointer(file_obj, 0)
        return file_obj.read(size) or b''
    finally:
        _reset_file_pointer(file_obj, position)


def _valid_video_signature(file_obj, extension: str, content_type: str) -> bool:
    header = _read_header(file_obj, 64)
    if not header:
        return False

    if extension == '.webm' or content_type == 'video/webm':
        return header.startswith(b'\x1a\x45\xdf\xa3')

    if extension in {'.mp4', '.mov'} or content_type in {'video/mp4', 'video/quicktime'}:
        return len(header) >= 12 and header[4:8] == b'ftyp'

    return False
