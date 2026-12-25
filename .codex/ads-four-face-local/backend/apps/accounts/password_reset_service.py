import hashlib
import secrets
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.mail import send_mail
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.utils.logging import structured_log

from .models import DeviceSession, PasswordResetAuditLog, PasswordResetToken


User = get_user_model()


class PasswordResetThrottleError(Exception):
    pass


@dataclass(frozen=True)
class PasswordResetRequestResult:
    message: str
    reset_token: str | None = None


class PasswordResetDeliveryService:
    @staticmethod
    def send_reset(*, user, token: str, channel: str = 'email') -> None:
        if channel != 'email':
            structured_log('warning', 'password_reset_sms_delivery_not_configured', user_id=str(user.id))
            return
        reset_base_url = (getattr(settings, "PASSWORD_RESET_APP_URL", "") or "").strip()
        reset_url = f'{reset_base_url}?token={token}&email={user.email}' if reset_base_url else ''
        subject = 'Reset your VARADHI password'
        body = (
            'Use this password reset token to continue in the app.\n\n'
            f'Token: {token}\n'
        )
        if reset_url:
            body += f'Link: {reset_url}\n\n'
        body += (
            'Open the VARADHI app and enter this token to reset your password.\n\n'
            'If you did not request this, ignore this message.'
        )
        try:
            sent_count = send_mail(
                subject,
                body,
                getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@varadhi.local'),
                [user.email],
                fail_silently=False,
            )
            if sent_count < 1:
                structured_log('warning', 'password_reset_email_not_sent', user_id=str(user.id))
        except Exception as exc:
            structured_log('warning', 'password_reset_email_delivery_failed', user_id=str(user.id), error=str(exc))


class PasswordResetService:
    @staticmethod
    def request_reset(*, email: str, ip_address: str = '', user_agent: str = '') -> PasswordResetRequestResult:
        normalized_email = (email or '').strip().lower()
        user = User.objects.filter(email=normalized_email, is_active=True).first()
        try:
            PasswordResetService._enforce_throttle(normalized_email)
        except PasswordResetThrottleError:
            PasswordResetService._audit(
                user=user,
                email=normalized_email,
                action=PasswordResetAuditLog.Action.THROTTLED,
                ip_address=ip_address,
                user_agent=user_agent,
            )
            raise

        message = 'If an account exists, password reset instructions have been sent.'
        if not user:
            PasswordResetService._audit(
                user=None,
                email=normalized_email,
                action=PasswordResetAuditLog.Action.REQUESTED,
                ip_address=ip_address,
                user_agent=user_agent,
                metadata={'matched_user': False},
            )
            return PasswordResetRequestResult(message=message)

        raw_token = secrets.token_urlsafe(32)
        PasswordResetToken.objects.create(
            user=user,
            token_hash=PasswordResetService._hash_token(raw_token),
            delivery_channel='email',
            destination=user.email,
            expires_at=timezone.now() + timedelta(minutes=PasswordResetService.expiry_minutes()),
            requested_ip=ip_address or None,
            user_agent=user_agent or '',
        )
        PasswordResetDeliveryService.send_reset(user=user, token=raw_token, channel='email')
        PasswordResetService._audit(
            user=user,
            email=normalized_email,
            action=PasswordResetAuditLog.Action.REQUESTED,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        structured_log('info', 'password_reset_requested', user_id=str(user.id))
        return PasswordResetRequestResult(
            message=message,
            reset_token=raw_token if getattr(settings, 'PASSWORD_RESET_EXPOSE_TOKEN', False) else None,
        )

    @staticmethod
    def verify_token(*, email: str, token: str, ip_address: str = '', user_agent: str = '') -> bool:
        reset_token = PasswordResetService._get_token(email=email, token=token)
        if not reset_token.is_usable:
            PasswordResetService._audit(
                user=reset_token.user,
                email=email,
                action=PasswordResetAuditLog.Action.FAILED,
                ip_address=ip_address,
                user_agent=user_agent,
                metadata={'reason': 'expired_or_used'},
            )
            raise ValidationError({'token': 'Reset token is expired or already used.'})
        if not reset_token.verified_at:
            reset_token.verified_at = timezone.now()
            reset_token.save(update_fields=['verified_at', 'updated_at'])
        PasswordResetService._audit(
            user=reset_token.user,
            email=email,
            action=PasswordResetAuditLog.Action.VERIFIED,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        return True

    @staticmethod
    def reset_password(*, email: str, token: str, new_password: str, ip_address: str = '', user_agent: str = '') -> None:
        reset_token = PasswordResetService._get_token(email=email, token=token)
        if not reset_token.is_usable:
            PasswordResetService._audit(
                user=reset_token.user,
                email=email,
                action=PasswordResetAuditLog.Action.FAILED,
                ip_address=ip_address,
                user_agent=user_agent,
                metadata={'reason': 'expired_or_used'},
            )
            raise ValidationError({'token': 'Reset token is expired or already used.'})

        user = reset_token.user
        user.set_password(new_password)
        user.save(update_fields=['password', 'updated_at'])
        reset_token.used_at = timezone.now()
        reset_token.verified_at = reset_token.verified_at or timezone.now()
        reset_token.save(update_fields=['used_at', 'verified_at', 'updated_at'])
        PasswordResetToken.objects.filter(user=user, used_at__isnull=True).exclude(id=reset_token.id).update(used_at=timezone.now())
        DeviceSession.objects.filter(user=user, is_active=True).update(is_active=False)
        PasswordResetService._audit(
            user=user,
            email=email,
            action=PasswordResetAuditLog.Action.RESET,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        structured_log('info', 'password_reset_completed', user_id=str(user.id))

    @staticmethod
    def _get_token(*, email: str, token: str) -> PasswordResetToken:
        normalized_email = (email or '').strip().lower()
        token_hash = PasswordResetService._hash_token(token or '')
        try:
            return PasswordResetToken.objects.select_related('user').get(
                user__email=normalized_email,
                token_hash=token_hash,
            )
        except PasswordResetToken.DoesNotExist:
            PasswordResetService._audit(
                user=None,
                email=normalized_email,
                action=PasswordResetAuditLog.Action.FAILED,
                metadata={'reason': 'token_not_found'},
            )
            raise ValidationError({'token': 'Invalid reset token.'})

    @staticmethod
    def _enforce_throttle(email: str) -> None:
        cooldown_key = f'password_reset:cooldown:{email}'
        hourly_key = f'password_reset:hour:{email}'
        cooldown_seconds = max(0, int(getattr(settings, 'PASSWORD_RESET_RATE_LIMIT_SECONDS', 60)))
        cooldown_value = cache.get(cooldown_key)
        if cooldown_value and not PasswordResetService._cooldown_has_expired(
            cooldown_key,
            cooldown_value,
            cooldown_seconds,
        ):
            raise PasswordResetThrottleError('Please wait before requesting another reset.')
        count = int(cache.get(hourly_key) or 0)
        if count >= int(getattr(settings, 'PASSWORD_RESET_REQUEST_LIMIT_PER_HOUR', 5)):
            raise PasswordResetThrottleError('Password reset request limit reached.')
        if cooldown_seconds:
            cache.set(cooldown_key, str(timezone.now().timestamp()), timeout=cooldown_seconds)
        cache.set(hourly_key, count + 1, timeout=3600)

    @staticmethod
    def _cooldown_has_expired(cooldown_key: str, cooldown_value, cooldown_seconds: int) -> bool:
        if cooldown_seconds <= 0:
            cache.delete(cooldown_key)
            return True
        try:
            requested_at = float(cooldown_value.decode('utf-8') if isinstance(cooldown_value, bytes) else cooldown_value)
        except (TypeError, ValueError):
            remaining_ttl = PasswordResetService._cache_ttl(cooldown_key)
            if remaining_ttl is None:
                return False
            if remaining_ttl < 0 or remaining_ttl > cooldown_seconds:
                cache.delete(cooldown_key)
                return True
            return False

        elapsed_seconds = timezone.now().timestamp() - requested_at
        if elapsed_seconds >= cooldown_seconds:
            cache.delete(cooldown_key)
            return True
        return False

    @staticmethod
    def _cache_ttl(key: str) -> int | None:
        ttl = getattr(cache, 'ttl', None)
        if not callable(ttl):
            return None
        try:
            return ttl(key)
        except Exception:
            return None

    @staticmethod
    def _hash_token(token: str) -> str:
        return hashlib.sha256((token or '').encode('utf-8')).hexdigest()

    @staticmethod
    def expiry_minutes() -> int:
        return max(1, int(getattr(settings, 'PASSWORD_RESET_TOKEN_EXPIRY_MINUTES', 30)))

    @staticmethod
    def _audit(*, user, email: str, action: str, ip_address: str = '', user_agent: str = '', metadata: dict | None = None) -> None:
        try:
            PasswordResetAuditLog.objects.create(
                user=user,
                email=(email or '').strip().lower(),
                action=action,
                ip_address=ip_address or None,
                user_agent=user_agent or '',
                metadata=metadata or {},
            )
        except Exception as exc:
            structured_log('warning', 'password_reset_audit_failed', action=action, error=str(exc))
