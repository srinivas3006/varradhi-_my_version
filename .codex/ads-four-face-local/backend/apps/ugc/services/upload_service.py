from apps.ugc.models import UGCUserProfile, UserOTP
from apps.ugc.services.otp_service import OTPService
from apps.ugc.validators.media_validator import validate_media_url


class SubmissionValidationError(ValueError):
    pass


class UploadService:
    @staticmethod
    def validate_submission_payload(data: dict, user=None) -> dict:
        mobile = data.get('mobile')
        if not mobile:
            raise SubmissionValidationError('Verified mobile is required.')
        if not (
            UploadService._user_has_bound_verified_mobile(user, mobile)
            or OTPService.has_verified_mobile(mobile, purpose=UserOTP.Purpose.UGC_SUBMISSION)
        ):
            raise SubmissionValidationError('Mobile number is not verified.')

        media_url = data.get('media_url') or ''
        thumbnail_url = data.get('thumbnail_url') or ''
        if media_url:
            validate_media_url(media_url)
        if thumbnail_url:
            validate_media_url(thumbnail_url)
        for item in data.get('media_items') or []:
            if item.get('media_url'):
                validate_media_url(item['media_url'])
            if item.get('thumbnail_url'):
                validate_media_url(item['thumbnail_url'])
        return data

    @staticmethod
    def _user_has_bound_verified_mobile(user, mobile: str) -> bool:
        if not user or not getattr(user, 'is_authenticated', False):
            return False
        try:
            profile = user.ugc_profile
        except UGCUserProfile.DoesNotExist:
            return False
        return bool(profile.mobile_verified_at and profile.verified_mobile == mobile)
