try:
    from django_redis import get_redis_connection  # type: ignore
except Exception:
    get_redis_connection = None
from datetime import timedelta
import os

REDIS_LOCK_THRESHOLD = int(os.environ.get('AUTH_FAIL_THRESHOLD', 5))
LOCK_TTL = int(os.environ.get('AUTH_LOCK_TTL', 900))  # 15 minutes


def _redis():
    try:
        if not get_redis_connection:
            return None
        return get_redis_connection('default')
    except Exception:
        return None


def record_failed_login(ip: str, email: str) -> None:
    r = _redis()
    if r is None:
        return
    ip_key = f'auth:fail:ip:{ip}'
    email_key = f'auth:fail:email:{email}'

    ip_count = r.incr(ip_key)
    r.expire(ip_key, LOCK_TTL)
    email_count = r.incr(email_key)
    r.expire(email_key, LOCK_TTL)

    if ip_count >= REDIS_LOCK_THRESHOLD:
        r.set(f'auth:lock:ip:{ip}', 1, ex=LOCK_TTL)
    if email_count >= REDIS_LOCK_THRESHOLD * 2:
        r.set(f'auth:lock:email:{email}', 1, ex=LOCK_TTL)


def reset_failed_login(ip: str, email: str) -> None:
    r = _redis()
    if r is None:
        return
    try:
        r.delete(f'auth:fail:ip:{ip}')
        r.delete(f'auth:fail:email:{email}')
    except Exception:
        pass


def is_ip_locked(ip: str) -> bool:
    r = _redis()
    if r is None:
        return False
    try:
        return bool(r.get(f'auth:lock:ip:{ip}'))
    except Exception:
        return False


def is_email_locked(email: str) -> bool:
    r = _redis()
    if r is None:
        return False
    try:
        return bool(r.get(f'auth:lock:email:{email}'))
    except Exception:
        return False


def blacklist_refresh_jti(jti: str, exp_seconds: int) -> None:
    r = _redis()
    if r is None:
        return
    try:
        r.set(f'jwt:blacklist:{jti}', 1, ex=exp_seconds)
    except Exception:
        pass


def is_jti_blacklisted(jti: str) -> bool:
    r = _redis()
    if r is None:
        return False
    try:
        return bool(r.get(f'jwt:blacklist:{jti}'))
    except Exception:
        return False
