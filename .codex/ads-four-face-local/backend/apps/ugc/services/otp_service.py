import secrets
import time
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core import metrics
from apps.core.utils.logging import structured_log
from apps.ugc.models import OTPDelivery, UGCUserProfile, UserOTP
from apps.ugc.services.sms_providers import configured_provider_names, mask_mobile
from apps.ugc.validators.mobile_validator import validate_indian_mobile


class OTPVerificationError(ValueError):
    pass


class OTPThrottleError(ValueError):
    pass


class OTPServiceUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class OTPResult:
    message: str


class OTPService:
    @staticmethod
    def generate_otp() -> str:
        return f'{secrets.randbelow(1_000_000):06d}'

    @staticmethod
    def _mobile_key(mobile: str, suffix: str) -> str:
        return f'ugc:otp:mobile:{mobile}:{suffix}'

    @staticmethod
    def _user_key(user, suffix: str) -> str:
        return f'ugc:otp:user:{getattr(user, "id", "anonymous")}:{suffix}'

    @staticmethod
    def _ip_key(ip_address: str, suffix: str) -> str:
        return f'ugc:otp:ip:{ip_address or "unknown"}:{suffix}'

    @staticmethod
    def _increment_window(key: str, ttl: int) -> int:
        try:
            added = cache.add(key, 1, ttl)
            if added:
                return 1
            count = cache.incr(key)
            return int(count)
        except Exception as exc:
            structured_log('error', 'otp_rate_limit_cache_failure', key=key, error=str(exc))
            raise OTPServiceUnavailable('OTP service temporarily unavailable.') from exc

    @classmethod
    def _enforce_send_limits(cls, mobile: str, user=None, ip_address: str = '') -> None:
        cooldown_seconds = int(getattr(settings, 'OTP_RESEND_COOLDOWN_SECONDS', 60))
        mobile_limit = int(getattr(settings, 'OTP_SEND_LIMIT_PER_MOBILE', 5))
        user_limit = int(getattr(settings, 'OTP_SEND_LIMIT_PER_USER', 10))
        ip_limit = int(getattr(settings, 'OTP_SEND_LIMIT_PER_IP', 20))
        window_seconds = int(getattr(settings, 'OTP_SEND_THROTTLE_WINDOW_SECONDS', 3600))

        cooldown_key = cls._mobile_key(mobile, 'cooldown')
        try:
            if cache.get(cooldown_key):
                raise OTPThrottleError(f'Please wait {cooldown_seconds} seconds before requesting another OTP.')
        except OTPThrottleError:
            raise
        except Exception as exc:
            structured_log('error', 'otp_rate_limit_cache_failure', key=cooldown_key, error=str(exc))
            raise OTPServiceUnavailable('OTP service temporarily unavailable.') from exc

        mobile_count = cls._increment_window(cls._mobile_key(mobile, 'send-count'), window_seconds)
        if mobile_count > mobile_limit:
            raise OTPThrottleError('OTP request limit reached.')

        ip_count = cls._increment_window(cls._ip_key(ip_address, 'send-count'), window_seconds)
        if ip_count > ip_limit:
            raise OTPThrottleError('OTP request limit reached.')

        if user is not None and getattr(user, 'is_authenticated', False):
            user_count = cls._increment_window(cls._user_key(user, 'send-count'), window_seconds)
            if user_count > user_limit:
                raise OTPThrottleError('OTP request limit reached.')

        try:
            cache.set(cooldown_key, True, cooldown_seconds)
        except Exception as exc:
            structured_log('error', 'otp_rate_limit_cache_failure', key=cooldown_key, error=str(exc))
            raise OTPServiceUnavailable('OTP service temporarily unavailable.') from exc

    @classmethod
    def _enforce_verify_limits(cls, mobile: str, user=None, ip_address: str = '') -> None:
        window_seconds = int(getattr(settings, 'OTP_VERIFY_THROTTLE_WINDOW_SECONDS', 3600))
        mobile_limit = int(getattr(settings, 'OTP_VERIFY_LIMIT_PER_MOBILE', 10))
        user_limit = int(getattr(settings, 'OTP_VERIFY_LIMIT_PER_USER', 20))
        ip_limit = int(getattr(settings, 'OTP_VERIFY_LIMIT_PER_IP', 50))

        mobile_count = cls._increment_window(cls._mobile_key(mobile, 'verify-count'), window_seconds)
        if mobile_count > mobile_limit:
            metrics.OTP_VERIFICATION_THROTTLED_TOTAL.labels(scope='mobile').inc()
            raise OTPThrottleError('OTP verification limit reached.')

        ip_count = cls._increment_window(cls._ip_key(ip_address, 'verify-count'), window_seconds)
        if ip_count > ip_limit:
            metrics.OTP_VERIFICATION_THROTTLED_TOTAL.labels(scope='ip').inc()
            raise OTPThrottleError('OTP verification limit reached.')

        if user is not None and getattr(user, 'is_authenticated', False):
            user_count = cls._increment_window(cls._user_key(user, 'verify-count'), window_seconds)
            if user_count > user_limit:
                metrics.OTP_VERIFICATION_THROTTLED_TOTAL.labels(scope='user').inc()
                raise OTPThrottleError('OTP verification limit reached.')

    @classmethod
    def send_otp(
        cls,
        mobile: str,
        purpose: str = UserOTP.Purpose.UGC_SUBMISSION,
        user=None,
        ip_address: str = '',
    ) -> OTPResult:
        try:
            mobile = validate_indian_mobile(mobile)
        except ValidationError as exc:
            raise OTPVerificationError(exc.messages[0]) from exc

        cls._enforce_send_limits(mobile, user=user, ip_address=ip_address)
        expiry_minutes = int(getattr(settings, 'OTP_EXPIRY_MINUTES', 5))
        otp_code = cls.generate_otp()
        metrics.OTP_REQUESTS_TOTAL.labels(purpose=purpose).inc()
        metrics.OTP_GENERATED_TOTAL.labels(purpose=purpose).inc()
        structured_log('info', 'otp_generated', mobile=mask_mobile(mobile), purpose=purpose)
        UserOTP.objects.filter(
            mobile=mobile,
            purpose=purpose,
            verified=False,
            expires_at__gt=timezone.now(),
        ).update(expires_at=timezone.now())
        record = UserOTP.objects.create(
            mobile=mobile,
            otp_code=make_password(otp_code),
            purpose=purpose,
            expires_at=timezone.now() + timedelta(minutes=expiry_minutes),
        )
        structured_log('info', 'otp_saved', mobile=mask_mobile(mobile), purpose=purpose, otp_id=str(record.id))
        try:
            delivery = cls._create_initial_delivery(record)
            cls._enqueue_sms_delivery(delivery_id=str(delivery.id), otp=otp_code)
        except Exception as exc:
            record.expires_at = timezone.now()
            record.save(update_fields=['expires_at', 'updated_at'])
            structured_log('error', 'sms_enqueue_failure', mobile=mask_mobile(mobile), error=str(exc))
            raise OTPServiceUnavailable('OTP service temporarily unavailable.') from exc
        return OTPResult(message='OTP sent successfully.')

    @staticmethod
    def _create_initial_delivery(record: UserOTP) -> OTPDelivery:
        provider_names = configured_provider_names()
        provider = provider_names[0] if provider_names else 'mock'
        delivery, _created = OTPDelivery.objects.get_or_create(
            otp=record,
            provider=provider,
            defaults={
                'mobile': record.mobile,
                'status': OTPDelivery.Status.PENDING,
            },
        )
        return delivery

    @staticmethod
    def _enqueue_sms_delivery(*, delivery_id: str, otp: str) -> None:
        from apps.ugc.tasks import send_otp_sms_task

        queue = str(getattr(settings, 'SMS_TASK_QUEUE', 'default') or 'default')
        send_otp_sms_task.apply_async(args=[delivery_id, otp], queue=queue)

    @classmethod
    def verify_otp(
        cls,
        mobile: str,
        otp: str,
        purpose: str = UserOTP.Purpose.UGC_SUBMISSION,
        user=None,
        ip_address: str = '',
    ) -> UserOTP:
        started = time.monotonic()
        try:
            mobile = validate_indian_mobile(mobile)
        except ValidationError as exc:
            raise OTPVerificationError(exc.messages[0]) from exc
        cls._enforce_verify_limits(mobile, user=user, ip_address=ip_address)
        error = None
        max_attempts = int(getattr(settings, 'OTP_MAX_VERIFY_ATTEMPTS', 5))
        with transaction.atomic():
            record = (
                UserOTP.objects.select_for_update()
                .filter(
                    mobile=mobile,
                    purpose=purpose,
                    verified=False,
                    expires_at__gt=timezone.now(),
                )
                .order_by('-created_at')
                .first()
            )
            if record is None:
                latest = (
                    UserOTP.objects.filter(mobile=mobile, purpose=purpose)
                    .order_by('-created_at')
                    .first()
                )
                if latest and latest.verified:
                    error = 'OTP already used.'
                elif latest and latest.expires_at <= timezone.now():
                    error = 'OTP expired.'
                else:
                    error = 'OTP not found.'
                metrics.OTP_VERIFICATION_FAILED_TOTAL.labels(purpose=purpose, reason=error).inc()
                metrics.OTP_VERIFICATION_LATENCY.labels(purpose=purpose, outcome='failure').observe(time.monotonic() - started)
                structured_log('warning', 'otp_verification_failure', mobile=mask_mobile(mobile), purpose=purpose, reason=error)
                raise OTPVerificationError(error)

            if record.verified:
                error = 'OTP already used.'
                update_fields = ['updated_at']
            elif record.attempts >= max_attempts:
                error = 'OTP verification attempts exceeded.'
                update_fields = ['updated_at']
            else:
                record.attempts += 1
                update_fields = ['attempts', 'updated_at']

            if error:
                pass
            elif record.expires_at <= timezone.now():
                error = 'OTP expired.'
            elif not check_password(otp, record.otp_code):
                error = 'Invalid OTP.'
            else:
                record.verified = True
                record.expires_at = timezone.now()
                update_fields.extend(['verified', 'expires_at'])

            record.save(update_fields=update_fields)

        if error:
            metrics.OTP_VERIFICATION_FAILED_TOTAL.labels(purpose=purpose, reason=error).inc()
            metrics.OTP_VERIFICATION_LATENCY.labels(purpose=purpose, outcome='failure').observe(time.monotonic() - started)
            structured_log('warning', 'otp_verification_failure', mobile=mask_mobile(mobile), purpose=purpose, reason=error)
            raise OTPVerificationError(error)
        metrics.OTP_VERIFIED_TOTAL.labels(purpose=purpose).inc()
        metrics.OTP_VERIFICATION_LATENCY.labels(purpose=purpose, outcome='success').observe(time.monotonic() - started)
        structured_log('info', 'otp_verification_success', mobile=mask_mobile(mobile), purpose=purpose)
        return record

    @staticmethod
    def has_verified_mobile(mobile: str, purpose: str = UserOTP.Purpose.UGC_SUBMISSION) -> bool:
        try:
            mobile = validate_indian_mobile(mobile)
        except ValidationError:
            return False
        return UserOTP.objects.filter(
            mobile=mobile,
            purpose=purpose,
            verified=True,
        ).exists()

    @staticmethod
    def cleanup_expired_otps() -> int:
        cutoff = timezone.now() - timedelta(hours=int(getattr(settings, 'OTP_CLEANUP_RETENTION_HOURS', 24)))
        batch_size = int(getattr(settings, 'OTP_CLEANUP_BATCH_SIZE', 5000))
        total_deleted = 0
        while True:
            ids = list(
                UserOTP.objects.filter(expires_at__lt=cutoff)
                .order_by('expires_at')
                .values_list('id', flat=True)[:batch_size]
            )
            if not ids:
                break
            deleted, _details = UserOTP.objects.filter(id__in=ids).delete()
            total_deleted += int(deleted)
            if len(ids) < batch_size:
                break
        structured_log('info', 'otp_cleanup_completed', deleted=total_deleted)
        return total_deleted

    @staticmethod
    def cleanup_expired_deliveries() -> int:
        cutoff = timezone.now() - timedelta(hours=int(getattr(settings, 'OTP_CLEANUP_RETENTION_HOURS', 24)))
        batch_size = int(getattr(settings, 'OTP_CLEANUP_BATCH_SIZE', 5000))
        total_deleted = 0
        terminal_statuses = [OTPDelivery.Status.FAILED, OTPDelivery.Status.EXPIRED, OTPDelivery.Status.SENT, OTPDelivery.Status.DELIVERED]
        while True:
            ids = list(
                OTPDelivery.objects.filter(status__in=terminal_statuses, updated_at__lt=cutoff)
                .order_by('updated_at')
                .values_list('id', flat=True)[:batch_size]
            )
            if not ids:
                break
            deleted, _details = OTPDelivery.objects.filter(id__in=ids).delete()
            total_deleted += int(deleted)
            if len(ids) < batch_size:
                break
        structured_log('info', 'otp_delivery_cleanup_completed', deleted=total_deleted)
        return total_deleted

    @staticmethod
    def bind_verified_mobile(user, mobile: str) -> UGCUserProfile:
        if not OTPService.has_verified_mobile(mobile):
            raise OTPVerificationError('Mobile number is not verified.')
        profile, _created = UGCUserProfile.objects.get_or_create(user=user)
        if profile.verified_mobile and profile.verified_mobile != mobile:
            raise OTPVerificationError('Submitted mobile does not match verified mobile.')
        updates = []
        if profile.verified_mobile != mobile:
            profile.verified_mobile = mobile
            updates.append('verified_mobile')
        if not profile.mobile_verified_at:
            profile.mobile_verified_at = timezone.now()
            updates.append('mobile_verified_at')
        if profile.reporter_level == UGCUserProfile.ReporterLevel.NEW_USER:
            profile.reporter_level = UGCUserProfile.ReporterLevel.VERIFIED_USER
            updates.append('reporter_level')
        if updates:
            updates.append('updated_at')
            profile.save(update_fields=updates)
        return profile
