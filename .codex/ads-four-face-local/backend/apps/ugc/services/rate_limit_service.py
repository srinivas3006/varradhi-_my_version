from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.ugc.models import UGCUserProfile


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    reason: str = ''
    limit: int = 0
    used: int = 0


class RateLimitService:
    @staticmethod
    def get_profile(user) -> UGCUserProfile:
        defaults = {
            'trust_score': int(getattr(settings, 'UGC_DEFAULT_TRUST_SCORE', 0)),
            'reporter_level': getattr(settings, 'UGC_DEFAULT_REPORTER_LEVEL', UGCUserProfile.ReporterLevel.NEW_USER),
        }
        profile, _created = UGCUserProfile.objects.get_or_create(user=user, defaults=defaults)
        return profile

    @classmethod
    def can_upload(cls, user) -> RateLimitResult:
        profile = cls.get_profile(user)
        cls._reset_window_if_needed(profile)

        if profile.is_blocked_uploader:
            return RateLimitResult(False, 'Uploader is blocked.', used=profile.daily_upload_count)
        if not profile.mobile_verified_at:
            return RateLimitResult(False, 'Mobile number is not verified.', used=profile.daily_upload_count)

        limit = cls._limit_for(profile)
        if profile.daily_upload_count >= limit:
            return RateLimitResult(False, 'Daily upload limit reached.', limit=limit, used=profile.daily_upload_count)
        return RateLimitResult(True, limit=limit, used=profile.daily_upload_count)

    @classmethod
    @transaction.atomic
    def increment_upload_counter(cls, user) -> UGCUserProfile:
        profile = UGCUserProfile.objects.select_for_update().get(user=user)
        cls._reset_window_if_needed(profile, save=False)
        profile.daily_upload_count += 1
        profile.last_upload_at = timezone.now()
        profile.save(update_fields=['daily_upload_count', 'last_upload_at', 'updated_at'])
        return profile

    @staticmethod
    def mark_mobile_verified(user, mobile: str | None = None) -> UGCUserProfile:
        profile = RateLimitService.get_profile(user)
        if mobile:
            from apps.ugc.services.otp_service import OTPService, OTPVerificationError

            if profile.mobile_verified_at:
                if profile.verified_mobile == mobile:
                    return profile
                if not profile.verified_mobile and OTPService.has_verified_mobile(mobile):
                    profile.verified_mobile = mobile
                    profile.save(update_fields=['verified_mobile', 'updated_at'])
                    return profile
                raise OTPVerificationError('Submitted mobile does not match verified mobile.')
            return OTPService.bind_verified_mobile(user, mobile)
        updates = []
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

    @classmethod
    def verified_mobile_matches(cls, user, mobile: str) -> bool:
        profile = cls.get_profile(user)
        return bool(profile.mobile_verified_at and profile.verified_mobile == mobile)

    @staticmethod
    def _reset_window_if_needed(profile: UGCUserProfile, save: bool = True) -> None:
        last_upload_date = timezone.localtime(profile.last_upload_at).date() if profile.last_upload_at else None
        if not last_upload_date or last_upload_date < timezone.localdate():
            profile.daily_upload_count = 0
            if save:
                profile.save(update_fields=['daily_upload_count', 'updated_at'])

    @staticmethod
    def _limit_for(profile: UGCUserProfile) -> int:
        if profile.reporter_level == UGCUserProfile.ReporterLevel.ADMIN_REPORTER:
            return int(getattr(settings, 'UGC_ADMIN_DAILY_UPLOAD_LIMIT', 100))
        if profile.reporter_level == UGCUserProfile.ReporterLevel.TRUSTED_REPORTER:
            return int(getattr(settings, 'UGC_TRUSTED_DAILY_UPLOAD_LIMIT', 50))
        return int(getattr(settings, 'UGC_VERIFIED_DAILY_UPLOAD_LIMIT', 10))
