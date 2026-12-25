"""Firebase phone verification bridge for UGC contributor uploads."""
import json
import logging

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, ValidationError

from apps.ugc.models import UGCUserProfile
from apps.ugc.validators.mobile_validator import validate_indian_mobile
from .rate_limit_service import RateLimitService

logger = logging.getLogger(__name__)


class FirebaseUGCPhoneVerificationService:
    """Verify Firebase Phone Auth ID tokens and bind the phone to UGC profile."""

    @staticmethod
    def _ensure_firebase_app():
        try:
            import firebase_admin
            from firebase_admin import credentials
        except ImportError as exc:
            logger.exception('firebase_admin_missing')
            raise AuthenticationFailed('Firebase authentication is not configured.') from exc

        if firebase_admin._apps:
            return firebase_admin

        credentials_path = (getattr(settings, 'FIREBASE_CREDENTIALS_PATH', '') or '').strip()
        credentials_json = (getattr(settings, 'FIREBASE_CREDENTIALS_JSON', '') or '').strip()

        try:
            if credentials_path:
                credential = credentials.Certificate(credentials_path)
            elif credentials_json:
                credential = credentials.Certificate(json.loads(credentials_json))
            else:
                raise ValueError('Firebase credentials are missing.')
            firebase_admin.initialize_app(credential)
        except Exception as exc:
            logger.exception('firebase_admin_init_failed')
            raise AuthenticationFailed('Firebase authentication is not configured.') from exc
        return firebase_admin

    @staticmethod
    def _normalize_indian_mobile(phone_number: str) -> str:
        value = (phone_number or '').strip().replace(' ', '').replace('-', '')
        if value.startswith('+91'):
            value = value[3:]
        elif value.startswith('91') and len(value) == 12:
            value = value[2:]
        try:
            return validate_indian_mobile(value)
        except DjangoValidationError as exc:
            raise ValidationError({'detail': 'Firebase token does not contain a verified Indian phone number.'}) from exc

    @classmethod
    def verify_id_token(cls, id_token: str) -> dict:
        cls._ensure_firebase_app()
        try:
            from firebase_admin import auth
            decoded = auth.verify_id_token(id_token, check_revoked=True)
        except Exception as exc:
            logger.warning('ugc_firebase_phone_token_invalid', exc_info=True)
            raise AuthenticationFailed('Invalid Firebase token.') from exc

        expected_project_id = (getattr(settings, 'FIREBASE_PROJECT_ID', '') or '').strip()
        token_project_id = str(decoded.get('aud') or '').strip()
        if expected_project_id and token_project_id and token_project_id != expected_project_id:
            raise AuthenticationFailed('Firebase token project is not allowed.')

        uid = str(decoded.get('uid') or decoded.get('user_id') or '').strip()
        phone_number = str(decoded.get('phone_number') or '').strip()
        if not uid or not phone_number:
            raise ValidationError({'detail': 'Firebase token does not contain a verified phone number.'})

        return {
            'uid': uid,
            'mobile': cls._normalize_indian_mobile(phone_number),
            'phone_number': phone_number,
            'claims': decoded,
        }

    @classmethod
    @transaction.atomic
    def verify_and_bind(cls, *, user, id_token: str) -> dict:
        identity = cls.verify_id_token(id_token)
        mobile = identity['mobile']

        profile = RateLimitService.get_profile(user)
        profile = UGCUserProfile.objects.select_for_update().get(pk=profile.pk)
        if profile.verified_mobile and profile.verified_mobile != mobile:
            raise ValidationError({'detail': 'Submitted mobile does not match verified mobile.'})

        update_fields = []
        if profile.verified_mobile != mobile:
            profile.verified_mobile = mobile
            update_fields.append('verified_mobile')
        if not profile.mobile_verified_at:
            profile.mobile_verified_at = timezone.now()
            update_fields.append('mobile_verified_at')
        if profile.reporter_level == UGCUserProfile.ReporterLevel.NEW_USER:
            profile.reporter_level = UGCUserProfile.ReporterLevel.VERIFIED_USER
            update_fields.append('reporter_level')
        if update_fields:
            update_fields.append('updated_at')
            profile.save(update_fields=update_fields)

        logger.info('UGC Firebase phone verified: user=%s mobile=%s', user.id, mobile)
        return {
            'mobile': mobile,
            'verified': True,
            'reporter_level': profile.reporter_level,
        }
