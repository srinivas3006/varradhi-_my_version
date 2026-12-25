"""
Auth service layer.
ALL business logic lives here — views are thin HTTP adapters.

Pattern: Service functions receive validated data (from serializers)
and return either a result dict or raise ServiceException / DRF exceptions.
"""
import logging
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.db import transaction
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework.exceptions import AuthenticationFailed
from apps.core.exceptions import ServiceException
from .models import DeviceSession

User = get_user_model()
logger = logging.getLogger(__name__)


class AuthService:
    """
    Handles registration, login, token refresh, logout.
    Stateless JWT + stateful DeviceSession = best of both worlds.
    """

    @staticmethod
    def register(validated_data: dict) -> dict:
        """
        Create user + first device session + issue tokens.
        Wrapped in a single logical operation for atomicity.
        """
        from django.db import transaction

        # Extract device fields before creating user
        device_data = {
            'device_id': validated_data.pop('device_id'),
            'device_name': validated_data.pop('device_name', ''),
            'device_type': validated_data.pop('device_type', DeviceSession.DeviceType.UNKNOWN),
            'fcm_token': validated_data.pop('fcm_token', ''),
            'installation_secret': validated_data.pop('installation_secret', ''),
        }

        with transaction.atomic():
            user = User.objects.create_user(
                email=validated_data['email'],
                password=validated_data['password'],
                full_name=validated_data.get('full_name', ''),
                preferred_language=validated_data.get('preferred_language', 'en'),
            )
            tokens = AuthService._issue_tokens(user)
            session = AuthService._create_or_update_session(
                user=user,
                device_data=device_data,
                refresh_jti=tokens['refresh_jti'],
            )

        logger.info('User registered: %s | session: %s', user.email, session.id)
        return AuthService._build_auth_response(user, tokens, session)

    @staticmethod
    def login(validated_data: dict, ip_address: str = None, user_agent: str = '') -> dict:
        """
        Authenticate credentials, create/update device session, issue tokens.
        Never reveal whether email or password was wrong (prevents enumeration).
        """
        email = validated_data['email']
        password = validated_data['password']

        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            # Intentional: same error as wrong password
            from .security import record_failed_login
            record_failed_login(ip_address or 'unknown', email)
            raise AuthenticationFailed('Invalid credentials.')

        if not user.check_password(password):
            logger.warning('Failed login attempt for email: %s from IP: %s', email, ip_address)
            from .security import record_failed_login
            record_failed_login(ip_address or 'unknown', email)
            raise AuthenticationFailed('Invalid credentials.')

        if not user.is_active:
            raise AuthenticationFailed('This account has been deactivated.')

        tokens = AuthService._issue_tokens(user)
        device_data = {
            'device_id': validated_data['device_id'],
            'device_name': validated_data.get('device_name', ''),
            'device_type': validated_data.get('device_type', DeviceSession.DeviceType.UNKNOWN),
            'fcm_token': validated_data.get('fcm_token', ''),
            'installation_secret': validated_data.get('installation_secret', ''),
        }
        session = AuthService._create_or_update_session(
            user=user,
            device_data=device_data,
            refresh_jti=tokens['refresh_jti'],
            ip_address=ip_address,
            user_agent=user_agent,
        )

        logger.info('User logged in: %s | device: %s', email, device_data['device_id'])
        # Reset failed-login counters on success
        try:
            from .security import reset_failed_login
            reset_failed_login(ip_address or 'unknown', email)
        except Exception:
            pass
        return AuthService._build_auth_response(user, tokens, session)

    @staticmethod
    @transaction.atomic
    def refresh_token(validated_data: dict, ip_address: str = None) -> dict:
        """
        Rotate refresh token with device-level validation.

        Why double-validate?
        SimpleJWT's blacklist checks the JTI against its own table.
        We ALSO check DeviceSession.refresh_token_jti to ensure the token
        belongs to the device claiming to use it — prevents token theft
        across devices.
        """
        raw_refresh = validated_data['refresh']
        device_id = validated_data['device_id']

        try:
            refresh = RefreshToken(raw_refresh)
        except TokenError as e:
            raise AuthenticationFailed(f'Invalid or expired refresh token: {str(e)}')

        jti = refresh.payload.get('jti')
        user_id = refresh.payload.get('user_id')

        # The helper handles Redis outages; a positive revocation must propagate.
        from .security import is_jti_blacklisted
        if is_jti_blacklisted(jti):
            logger.warning('Attempt to use blacklisted refresh jti: %s', jti)
            raise AuthenticationFailed('Session is invalid or has been revoked.')

        # Validate against our DeviceSession table
        try:
            session = DeviceSession.objects.select_for_update(of=('self',)).select_related('user').get(
                user_id=user_id,
                device_id=device_id,
                refresh_token_jti=jti,
                is_active=True,
            )
        except DeviceSession.DoesNotExist:
            logger.warning(
                'Refresh token JTI mismatch or session inactive: user=%s device=%s',
                user_id, device_id,
            )
            raise AuthenticationFailed('Session is invalid or has been revoked.')

        # Rotate: blacklist old token, issue new pair
        try:
            refresh.blacklist()
        except Exception:
            pass  # Blacklisting fails if already blacklisted — we already caught that above

        new_tokens = AuthService._issue_tokens(session.user)

        # Update session with new JTI
        session.refresh_token_jti = new_tokens['refresh_jti']
        session.last_used_at = timezone.now()
        if ip_address:
            session.ip_address = ip_address
        session.save(update_fields=['refresh_token_jti', 'last_used_at', 'ip_address', 'updated_at'])

        return {
            'access': new_tokens['access'],
            'refresh': new_tokens['refresh'],
            'session_id': str(session.id),
        }

    @staticmethod
    @transaction.atomic
    def revoke_refresh_jti(user, jti: str, exp_seconds: int = 3600) -> None:
        from rest_framework.exceptions import NotFound
        from rest_framework_simplejwt.token_blacklist.models import OutstandingToken, BlacklistedToken
        from apps.notifications.devices import DeviceRegistrationService
        from .security import blacklist_refresh_jti

        sessions = list(DeviceSession.objects.select_for_update().filter(user=user, refresh_token_jti=jti))
        token = OutstandingToken.objects.filter(user=user, jti=jti).first()
        if not sessions and not token:
            raise NotFound('Token not found.')
        if token:
            BlacklistedToken.objects.get_or_create(token=token)
            exp_seconds = max(1, int((token.expires_at - timezone.now()).total_seconds()))
        DeviceRegistrationService.release(user, [session for session in sessions if session.is_active])
        DeviceSession.objects.filter(pk__in=[session.pk for session in sessions]).update(is_active=False)
        # The database is authoritative; cache failure must not undo durable revocation.
        transaction.on_commit(lambda: blacklist_refresh_jti(jti, max(1, exp_seconds)))

    @staticmethod
    @transaction.atomic
    def logout(user, validated_data: dict) -> None:
        """
        Deactivate session(s) and blacklist the refresh token.
        logout_all_devices=True deactivates ALL sessions for this user.
        """
        raw_refresh = validated_data['refresh']
        logout_all = validated_data.get('logout_all_devices', False)
        jti = ''

        # Blacklist the provided refresh token
        try:
            token = RefreshToken(raw_refresh)
            jti = token.payload.get('jti', '')
            token.blacklist()
            # Also store in Redis-backed blacklist for fast checks
            try:
                from .security import blacklist_refresh_jti
                exp = token.payload.get('exp')
                if exp:
                    import time
                    ttl = max(0, int(exp - time.time()))
                    if ttl > 0:
                        blacklist_refresh_jti(token.payload.get('jti'), ttl)
            except Exception:
                pass
        except TokenError:
            # Decode with signature/expiry verification, but without the
            # blacklist lookup, so repeat logout still revokes its session.
            from rest_framework_simplejwt.state import token_backend
            from rest_framework_simplejwt.exceptions import TokenBackendError
            try:
                payload = token_backend.decode(raw_refresh, verify=True)
                if payload.get('token_type') == 'refresh' and str(payload.get('user_id')) == str(user.pk):
                    jti = payload.get('jti', '')
            except TokenBackendError:
                pass

        from apps.notifications.devices import DeviceRegistrationService
        if logout_all:
            DeviceRegistrationService.release(user, DeviceSession.objects.filter(user=user, is_active=True))
            count = DeviceSession.objects.filter(user=user, is_active=True).update(
                is_active=False
            )
            logger.info('All sessions deactivated for user %s (%d sessions)', user.email, count)
        elif jti:
            DeviceRegistrationService.release(user, DeviceSession.objects.filter(user=user, refresh_token_jti=jti))
            DeviceSession.objects.filter(
                user=user,
                refresh_token_jti=jti,
            ).update(is_active=False)

    @staticmethod
    def change_password(user, validated_data: dict) -> None:
        """Verify current password, set new password, invalidate all sessions."""
        if not user.check_password(validated_data['current_password']):
            raise ServiceException('Current password is incorrect.', code='wrong_password')

        user.set_password(validated_data['new_password'])
        user.save(update_fields=['password', 'updated_at'])

        # Security: after password change, force re-login on all devices
        DeviceSession.objects.filter(user=user, is_active=True).update(is_active=False)
        logger.info('Password changed for user %s — all sessions revoked', user.email)

    # ── Private helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _issue_tokens(user) -> dict:
        """
        Issue a fresh JWT pair. Returns both tokens and the refresh JTI
        so we can store it in DeviceSession.
        """
        refresh = RefreshToken.for_user(user)
        return {
            'refresh': str(refresh),
            'access': str(refresh.access_token),
            'refresh_jti': refresh.payload['jti'],
        }

    @staticmethod
    @transaction.atomic
    def _create_or_update_session(
        user, device_data: dict, refresh_jti: str,
        ip_address: str = None, user_agent: str = '',
    ) -> DeviceSession:
        """
        Upsert a DeviceSession for this user+device combination.
        If the same device logs in again, we update the existing session
        instead of creating a duplicate.
        """
        from apps.notifications.devices import DeviceRegistrationService
        installation = None
        if device_data.get('fcm_token'):
            installation = DeviceRegistrationService.bind(user, device_data)
        session, _ = DeviceSession.objects.update_or_create(
            user=user,
            device_id=device_data['device_id'],
            defaults={
                'device_name': device_data.get('device_name', ''),
                'device_type': device_data.get('device_type', DeviceSession.DeviceType.UNKNOWN),
                'fcm_token': device_data.get('fcm_token', ''),
                'refresh_token_jti': refresh_jti,
                'is_active': True,
                'last_used_at': timezone.now(),
                'ip_address': ip_address,
                'user_agent': user_agent,
            },
        )
        # Enforce concurrent device/session limits
        try:
            import os
            max_sessions = int(os.environ.get('MAX_CONCURRENT_SESSIONS', '10'))
            active_qs = DeviceSession.objects.filter(user=user, is_active=True).order_by('-last_used_at')
            if active_qs.count() > max_sessions:
                # Deactivate oldest beyond the max limit
                to_deactivate = active_qs.reverse()[0: active_qs.count() - max_sessions]
                for s in to_deactivate:
                    s.is_active = False
                    s.save(update_fields=['is_active', 'updated_at'])
        except Exception:
            pass
        if installation and hasattr(installation, 'registration_secret'):
            session.registration_secret = installation.registration_secret
        return session

    @staticmethod
    def _build_auth_response(user, tokens: dict, session: DeviceSession) -> dict:
        """Build the standardized auth response payload."""
        from .serializers import UserProfileSerializer
        response = {
            'access': tokens['access'],
            'refresh': tokens['refresh'],
            'session_id': str(session.id),
            'user': UserProfileSerializer(user).data,
        }
        if hasattr(session, 'registration_secret'):
            response['installation_secret'] = session.registration_secret
        return response
