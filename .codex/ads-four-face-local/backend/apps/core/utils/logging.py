import json
import logging
from typing import Any

logger = logging.getLogger('apps')
SENSITIVE_KEY_PARTS = ('password', 'secret', 'token', 'api_key', 'authorization', 'credential')


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: '***REDACTED***' if any(part in str(key).lower() for part in SENSITIVE_KEY_PARTS) else _redact(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value]
    return value


def structured_log(level: str, message: str, **data: Any) -> None:
    """Emit a structured JSON log using the 'apps' logger.

    Usage: structured_log('info', 'TTS generated', user_id=..., task_id=..., content_hash=...)
    """
    payload = {'message': message}
    payload.update(_redact(data or {}))
    text = json.dumps(payload, default=str)
    level = level.lower()
    if level == 'debug':
        logger.debug(text)
    elif level == 'warning':
        logger.warning(text)
    elif level == 'error':
        logger.error(text)
    else:
        logger.info(text)
