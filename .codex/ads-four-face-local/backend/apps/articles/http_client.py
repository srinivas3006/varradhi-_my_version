"""Reusable HTTP client with requests.Session and retries.

Provides a module-level session configured with urllib3 Retry and a small
convenience wrapper to enforce default timeouts.
"""
from typing import Optional

from requests import Session, Response
from requests.adapters import HTTPAdapter
from requests.exceptions import RequestException
from urllib3.util.retry import Retry
from apps.articles.youtube_quota import is_globally_suspended, try_acquire_channel_lock, handle_rate_limit
from apps.core.utils.logging import structured_log

DEFAULT_TIMEOUT = 8  # seconds


_SESSION: Optional[Session] = None

YOUTUBE_QUOTA_MARKERS = (
    'quota',
    'quotaexceeded',
    'dailylimitexceeded',
    'ratelimit',
    'rate limit',
    'user-rate-limit-exceeded',
)


def _build_session() -> Session:
    s = Session()
    # Configure retries: total=3, backoff_factor=1, retry on 5xx
    retry = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=(500, 502, 503, 504),
        allowed_methods=("HEAD", "GET", "OPTIONS"),
    )
    adapter = HTTPAdapter(max_retries=retry)
    s.mount('https://', adapter)
    s.mount('http://', adapter)
    return s


def get_session() -> Session:
    global _SESSION
    if _SESSION is None:
        _SESSION = _build_session()
    return _SESSION


def _retry_after_seconds(resp: Response) -> int | None:
    try:
        retry_after = resp.headers.get('Retry-After')
        return int(retry_after) if retry_after else None
    except (AttributeError, TypeError, ValueError):
        return None


def _looks_like_youtube_quota_response(resp: Response) -> bool:
    status = getattr(resp, 'status_code', None)
    if status == 429:
        return True
    if status != 403:
        return False
    body = ''
    try:
        body = getattr(resp, 'text', '') or ''
    except Exception:
        body = ''
    normalized = body.replace('_', '').replace('-', '').replace(' ', '').lower()
    return any(marker.replace('_', '').replace('-', '').replace(' ', '') in normalized for marker in YOUTUBE_QUOTA_MARKERS)


def get(url: str, params: dict | None = None, timeout: Optional[int] = None, youtube_scope: str = 'default', **kwargs) -> Response:
    """Perform a GET request using the shared session with a default timeout.

    Raises requests.RequestException on network errors or non-success statuses
    after retries handled by urllib3.
    """
    session = get_session()
    if timeout is None:
        timeout = DEFAULT_TIMEOUT

    # If this looks like a YouTube API URL, consult quota manager
    try:
        lower = (url or '').lower()
        is_youtube = ('youtube.googleapis.com' in lower) or ('youtube.com' in lower) or ('googleapis.com/youtube' in lower)
    except Exception:
        is_youtube = False

    if is_youtube:
        # Global suspend check
        if is_globally_suspended():
            structured_log('warning', 'youtube_global_suspend_skip', url=url, scope=youtube_scope)
            raise RequestException('YouTube global suspend active')

        # If channel-specific param present, attempt to acquire per-channel cooldown
        channel_id = None
        try:
            if isinstance(params, dict):
                # common param names
                channel_id = params.get('channelId') or params.get('channel_id') or params.get('id')
        except Exception:
            channel_id = None
        allowed = try_acquire_channel_lock(channel_id, scope=youtube_scope)
        if not allowed:
            structured_log('info', 'youtube_channel_cooldown_skip', channel_id=channel_id, scope=youtube_scope, url=url)
            raise RequestException('YouTube channel cooldown active')

    resp = session.get(url, params=params, timeout=timeout, **kwargs)

    # Handle YouTube quota centrally. YouTube Data API commonly reports daily
    # quota exhaustion as 403 quotaExceeded, not only as HTTP 429.
    try:
        if is_youtube and _looks_like_youtube_quota_response(resp):
            retry_after = _retry_after_seconds(resp)
            reason = 'http_429' if getattr(resp, 'status_code', None) == 429 else 'quota_403'
            handle_rate_limit(retry_after, reason=reason)
            structured_log(
                'warning',
                'youtube_api_rate_limited',
                url=url,
                scope=youtube_scope,
                status_code=getattr(resp, 'status_code', None),
                retry_after=retry_after,
                reason=reason,
            )
            raise RequestException('YouTube API quota/rate limit active')
    except RequestException:
        raise
    except Exception:
        # non-fatal to continue
        pass

    return resp


def post(url: str, data: dict | None = None, json: dict | None = None, timeout: Optional[int] = None, **kwargs) -> Response:
    session = get_session()
    if timeout is None:
        timeout = DEFAULT_TIMEOUT
    return session.post(url, data=data, json=json, timeout=timeout, **kwargs)


def build_session() -> Session:
    """Return a new Session instance configured with the same retry policy.

    Use this when callers need an isolated session (e.g., per-client headers).
    """
    return _build_session()
