import logging
import re

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


YOUTUBE_OEMBED_URL = 'https://www.youtube.com/oembed'
YOUTUBE_UNAVAILABLE_MESSAGE = (
    'This YouTube video is private, unavailable, or cannot be embedded. '
    'Please make it Public/Unlisted or upload a video file.'
)


def looks_like_youtube_url(url: str) -> bool:
    value = str(url or '').strip().lower()
    return any(host in value for host in ('youtube.com/', 'youtu.be/', 'youtube-nocookie.com/'))


def extract_youtube_video_id(url: str) -> str:
    patterns = [
        r'(?:v=|/v/|youtu\.be/|/embed/|/live/|/shorts/)([a-zA-Z0-9_-]{11})',
    ]
    for pattern in patterns:
        match = re.search(pattern, str(url or ''))
        if match:
            return match.group(1)
    return ''


class YouTubeValidationService:
    @classmethod
    def validate_publicly_playable(cls, url: str) -> None:
        if not looks_like_youtube_url(url):
            return
        if not bool(getattr(settings, 'YOUTUBE_OEMBED_VALIDATION_ENABLED', True)):
            return
        if not extract_youtube_video_id(url):
            raise ValueError('Provide a YouTube video URL containing a valid video id.')

        timeout = float(getattr(settings, 'YOUTUBE_OEMBED_VALIDATION_TIMEOUT_SECONDS', 4) or 4)
        try:
            response = requests.get(
                YOUTUBE_OEMBED_URL,
                params={'url': url, 'format': 'json'},
                timeout=timeout,
                headers={'User-Agent': 'VaaradhiNews/1.0'},
            )
        except requests.RequestException as exc:
            logger.warning(
                'youtube_oembed_validation_unavailable',
                extra={'youtube_url': url, 'error': str(exc)},
            )
            return

        if response.status_code != 200:
            raise ValueError(YOUTUBE_UNAVAILABLE_MESSAGE)
