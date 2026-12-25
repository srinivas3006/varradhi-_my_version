from django.shortcuts import render

"""
Auth views — thin HTTP adapters.
Views handle: request parsing → serializer validation → service call → response.
Zero business logic here.
"""
import json
import logging
from rest_framework import status
from rest_framework import serializers
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from drf_spectacular.utils import (
    OpenApiExample,
    extend_schema,
    inline_serializer,
)

from apps.core.throttles import AccountDeletionRateThrottle, LoginRateThrottle, TokenRefreshRateThrottle
from apps.core.client_ip import get_client_ip
from apps.core.openapi import envelope_serializer, list_envelope_serializer, object_envelope_serializer
from django.conf import settings
from .serializers import (
    RegisterSerializer, LoginSerializer, TokenRefreshSerializer,
    LogoutSerializer, PasswordChangeSerializer,
    PasswordResetConfirmSerializer, PasswordResetRequestSerializer, PasswordResetVerifySerializer,
    UserProfileSerializer, DeviceSessionSerializer,
    UserPreferenceSerializer, UserPreferenceUpdateSerializer,
    UserLocationSerializer,
    AuthResponseSerializer,
    AccountDeletionRequestCreateSerializer, AccountDeletionRequestSerializer,
)
from .account_deletion_service import AccountDeletionService
from .services import AuthService
from .password_reset_service import PasswordResetService, PasswordResetThrottleError
from .selectors import get_active_sessions_for_user
from .geo_service import reverse_geocode

logger = logging.getLogger(__name__)


class RegisterView(APIView):
    """
    POST /api/v1/auth/register/
    Public endpoint — no auth required.
    """
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    @extend_schema(
        auth=[],
        tags=['Auth'],
        request=RegisterSerializer,
        responses={201: object_envelope_serializer('RegisterEnvelope', AuthResponseSerializer)},
        examples=[
            OpenApiExample(
                'Register Request',
                value={
                    'email': 'user@example.com',
                    'password': 'StrongPass123!',
                    'password_confirm': 'StrongPass123!',
                    'full_name': 'John Doe',
                    'preferred_language': 'en',
                    'device_id': 'android-device-123',
                    'device_name': 'Pixel 8',
                    'device_type': 'android',
                    'fcm_token': 'fcm-token-value',
                },
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = AuthService.register(serializer.validated_data)

        return Response(result, status=status.HTTP_201_CREATED)


class LoginView(APIView):
    """
    POST /api/v1/auth/login/
    Rate limited: 5 attempts/min per IP.
    """
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    @extend_schema(
        auth=[],
        tags=['Auth'],
        request=LoginSerializer,
        responses={200: object_envelope_serializer('LoginEnvelope', AuthResponseSerializer)},
        examples=[
            OpenApiExample(
                'Login Request',
                value={
                    'email': 'user@example.com',
                    'password': 'StrongPass123!',
                    'device_id': 'android-device-123',
                    'device_name': 'Pixel 8',
                    'device_type': 'android',
                    'fcm_token': 'fcm-token-value',
                },
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = AuthService.login(
            validated_data=serializer.validated_data,
            ip_address=get_client_ip(request),
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
        )

        response = Response(result, status=status.HTTP_200_OK)
        # Optionally set tokens in secure cookies for browsers (opt-in)
        try:
            if getattr(settings, 'JWT_USE_COOKIES', False):
                access_name = getattr(settings, 'JWT_ACCESS_COOKIE_NAME', 'access')
                refresh_name = getattr(settings, 'JWT_REFRESH_COOKIE_NAME', 'refresh')
                secure = getattr(settings, 'JWT_COOKIE_SECURE', True)
                samesite = getattr(settings, 'JWT_COOKIE_SAMESITE', 'Lax')
                response.set_cookie(access_name, result.get('access'), httponly=True, secure=secure, samesite=samesite)
                response.set_cookie(refresh_name, result.get('refresh'), httponly=True, secure=secure, samesite=samesite)
        except Exception:
            logger.warning('Unable to set login JWT cookies', exc_info=True)

        return response


class TokenRefreshView(APIView):
    """
    POST /api/v1/auth/token/refresh/
    Issues new access + refresh tokens.
    Validates against DeviceSession — not just SimpleJWT blacklist.
    """
    permission_classes = [AllowAny]
    throttle_classes = [TokenRefreshRateThrottle]

    @extend_schema(
        auth=[],
        tags=['Auth'],
        request=TokenRefreshSerializer,
        responses={
            200: envelope_serializer(
                'TokenRefreshEnvelope',
                inline_serializer(
                    name='TokenRefreshResponse',
                    fields={
                        'access': serializers.CharField(),
                        'refresh': serializers.CharField(),
                    },
                ),
            )
        },
        examples=[
            OpenApiExample(
                'Token Refresh Request',
                value={'refresh': '<refresh_token>', 'device_id': 'android-device-123'},
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = TokenRefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        result = AuthService.refresh_token(
            validated_data=serializer.validated_data,
            ip_address=get_client_ip(request),
        )

        response = Response(result, status=status.HTTP_200_OK)
        try:
            if getattr(settings, 'JWT_USE_COOKIES', False):
                access_name = getattr(settings, 'JWT_ACCESS_COOKIE_NAME', 'access')
                refresh_name = getattr(settings, 'JWT_REFRESH_COOKIE_NAME', 'refresh')
                secure = getattr(settings, 'JWT_COOKIE_SECURE', True)
                samesite = getattr(settings, 'JWT_COOKIE_SAMESITE', 'Lax')
                response.set_cookie(access_name, result.get('access'), httponly=True, secure=secure, samesite=samesite)
                response.set_cookie(refresh_name, result.get('refresh'), httponly=True, secure=secure, samesite=samesite)
        except Exception:
            logger.warning('Unable to refresh JWT cookies', exc_info=True)

        return response


class LogoutView(APIView):
    """
    POST /api/v1/auth/logout/
    Deactivates session and blacklists refresh token.
    logout_all_devices=true kills all sessions.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['Auth'],
        request=LogoutSerializer,
        responses={
            200: envelope_serializer(
                'LogoutEnvelope',
                inline_serializer(
                    name='LogoutResponse',
                    fields={'message': serializers.CharField()},
                ),
            )
        },
        examples=[
            OpenApiExample(
                'Logout Request',
                value={'refresh': '<refresh_token>', 'logout_all_devices': False},
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        AuthService.logout(request.user, serializer.validated_data)

        return Response(
            {'message': 'Successfully logged out.'},
            status=status.HTTP_200_OK,
        )


class PasswordChangeView(APIView):
    """
    POST /api/v1/auth/password/change/
    Changes password and invalidates all device sessions (force re-login).
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['Auth'],
        request=PasswordChangeSerializer,
        responses={
            200: envelope_serializer(
                'PasswordChangeEnvelope',
                inline_serializer(
                    name='PasswordChangeResponse',
                    fields={'message': serializers.CharField()},
                ),
            )
        },
        examples=[
            OpenApiExample(
                'Password Change Request',
                value={
                    'current_password': 'OldPass123!',
                    'new_password': 'NewPass456!',
                    'new_password_confirm': 'NewPass456!',
                },
                request_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = PasswordChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        AuthService.change_password(request.user, serializer.validated_data)

        return Response(
            {'message': 'Password changed successfully. Please log in again.'},
            status=status.HTTP_200_OK,
        )


class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    @extend_schema(
        auth=[],
        tags=['Auth'],
        request=PasswordResetRequestSerializer,
        responses={
            200: envelope_serializer(
                'PasswordResetRequestEnvelope',
                inline_serializer(
                    name='PasswordResetRequestResponse',
                    fields={'message': serializers.CharField()},
                ),
            )
        },
    )
    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = PasswordResetService.request_reset(
                email=serializer.validated_data['email'],
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', ''),
            )
        except PasswordResetThrottleError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        payload = {'message': result.message}
        if result.reset_token:
            payload['reset_token'] = result.reset_token
        return Response(payload, status=status.HTTP_200_OK)


class PasswordResetVerifyView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    @extend_schema(
        auth=[],
        tags=['Auth'],
        request=PasswordResetVerifySerializer,
        responses={
            200: envelope_serializer(
                'PasswordResetVerifyEnvelope',
                inline_serializer(
                    name='PasswordResetVerifyResponse',
                    fields={'message': serializers.CharField()},
                ),
            )
        },
    )
    def post(self, request):
        serializer = PasswordResetVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        PasswordResetService.verify_token(
            email=serializer.validated_data['email'],
            token=serializer.validated_data['token'],
            ip_address=get_client_ip(request),
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
        )
        return Response({'message': 'Reset token verified.', 'verified': True}, status=status.HTTP_200_OK)


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    @extend_schema(
        auth=[],
        tags=['Auth'],
        request=PasswordResetConfirmSerializer,
        responses={
            200: envelope_serializer(
                'PasswordResetConfirmEnvelope',
                inline_serializer(
                    name='PasswordResetConfirmResponse',
                    fields={'message': serializers.CharField()},
                ),
            )
        },
    )
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        PasswordResetService.reset_password(
            email=serializer.validated_data['email'],
            token=serializer.validated_data['token'],
            new_password=serializer.validated_data['new_password'],
            ip_address=get_client_ip(request),
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
        )
        return Response({'message': 'Password reset successfully. Please log in again.'}, status=status.HTTP_200_OK)


class UserProfileView(APIView):
    """
    GET  /api/v1/auth/me/         → Fetch profile
    PATCH /api/v1/auth/me/        → Update profile (partial)
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=['Auth'], responses={200: object_envelope_serializer('UserProfileEnvelope', UserProfileSerializer)})
    def get(self, request):
        serializer = UserProfileSerializer(request.user)
        return Response(serializer.data)

    @extend_schema(tags=['Auth'], request=UserProfileSerializer, responses={200: object_envelope_serializer('UserProfileUpdateEnvelope', UserProfileSerializer)})
    def patch(self, request):
        serializer = UserProfileSerializer(
            request.user,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class DeviceSessionListView(APIView):
    """
    GET    /api/v1/auth/sessions/           → List all active sessions
    DELETE /api/v1/auth/sessions/{id}/      → Revoke a specific session
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=['Auth'], responses={200: list_envelope_serializer('DeviceSessionListEnvelope', DeviceSessionSerializer)})
    def get(self, request):
        sessions = get_active_sessions_for_user(request.user)
        serializer = DeviceSessionSerializer(sessions, many=True)
        return Response(serializer.data)


class DeviceSessionRevokeView(APIView):
    """
    DELETE /api/v1/auth/sessions/{session_id}/
    Allows a user to remotely log out a specific device.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['Auth'],
        responses={
            200: envelope_serializer(
                'SessionRevokeEnvelope',
                inline_serializer(
                    name='SessionRevokeResponse',
                    fields={'message': serializers.CharField()},
                ),
            )
        },
    )
    def delete(self, request, session_id):
        try:
            session = request.user.device_sessions.get(
                id=session_id,
                is_active=True,
            )
        except Exception:
            return Response(
                {'message': 'Session not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        from django.db import transaction
        from apps.notifications.devices import DeviceRegistrationService
        with transaction.atomic():
            DeviceRegistrationService.release(request.user, [session])
            session.deactivate()
        return Response(
            {'message': 'Session revoked successfully.'},
            status=status.HTTP_200_OK,
        )


class UserPreferenceUpdateView(APIView):
    """
    PATCH /api/v1/users/me/preferences/
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['Users'],
        request=UserPreferenceUpdateSerializer,
        responses={200: object_envelope_serializer('UserPreferenceEnvelope', UserPreferenceSerializer)},
    )
    def patch(self, request):
        serializer = UserPreferenceUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        from apps.analytics.models import UserPreference

        preference, _ = UserPreference.objects.get_or_create(user=request.user)
        weights = serializer.validated_data['category_weights']
        preference.category_weights = weights
        preference.top_categories = sorted(weights, key=weights.get, reverse=True)[:10]
        preference.save(update_fields=['category_weights', 'top_categories', 'updated_at'])

        return Response(UserPreferenceSerializer(preference).data, status=status.HTTP_200_OK)


class UserLocationView(APIView):
    """
    POST /api/v1/user/location/
    Stores a lightweight last-known location for the authenticated user.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['Users'],
        request=UserLocationSerializer,
        responses={
            200: envelope_serializer(
                'UserLocationEnvelope',
                inline_serializer(
                    name='UserLocationResponse',
                    fields={
                        'lat': serializers.FloatField(allow_null=True),
                        'lon': serializers.FloatField(allow_null=True),
                        'village': serializers.CharField(allow_null=True, allow_blank=True),
                        'city': serializers.CharField(allow_null=True, allow_blank=True),
                        'subdistrict': serializers.CharField(allow_null=True, allow_blank=True),
                        'district': serializers.CharField(allow_null=True, allow_blank=True),
                        'state': serializers.CharField(allow_null=True, allow_blank=True),
                        'country': serializers.CharField(allow_null=True, allow_blank=True),
                        'location_source': serializers.CharField(allow_null=True, allow_blank=True),
                        'location_updated_at': serializers.DateTimeField(allow_null=True),
                    },
                ),
            )
        },
    )
    def post(self, request):
        serializer = UserLocationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        user = request.user
        previous_location = dict(vars(user))
        # We expect frontend to send only lat/lon. Reverse-geocode server-side for production-safety.
        lat = data.get('lat')
        lon = data.get('lon')
        changed = []
        if lat is not None:
            user.location_lat = lat
            changed.append('location_lat')
        if lon is not None:
            user.location_lon = lon
            changed.append('location_lon')

        # Extract frontend structured fields directly from raw request data
        structured_keys = ['village', 'city', 'subdistrict', 'district', 'state', 'country']
        frontend_values = {}
        frontend_supplied = False
        for k in structured_keys:
            # normalize empty strings to None
            val = request.data.get(k)
            if isinstance(val, str):
                val = val.strip()
                if val == '':
                    val = None
            if val is not None:
                frontend_supplied = True
            frontend_values[k] = val

        # Always attempt geocoding when lat/lon provided for validation/fallback
        geodata = None
        try:
            if lat is not None and lon is not None:
                geodata = reverse_geocode(lat, lon)
        except Exception:
            logger.warning('Reverse geocoding failed during location update', exc_info=True)
            geodata = None

        frontend_wins = False
        chosen_source = None

        if frontend_supplied:
            # compare any supplied frontend field against backend-normalized value
            if geodata:
                for k, fval in frontend_values.items():
                    if not fval:
                        continue
                    bval = geodata.get(k)
                    if bval and str(fval).strip().lower() != str(bval).strip().lower():
                        frontend_wins = True
                        break

            # If frontend wins, save frontend values and only use backend for missing fields
            if frontend_wins:
                for k, fval in frontend_values.items():
                    if k == 'city':
                        # city decision handled below
                        continue
                    if fval:
                        setattr(user, f'location_{k}', fval)
                        changed.append(f'location_{k}')
                    else:
                        # fill missing frontend fields from backend if available
                        if geodata and geodata.get(k):
                            setattr(user, f'location_{k}', geodata.get(k))
                            changed.append(f'location_{k}')
                user.location_source = 'frontend'
                chosen_source = 'frontend'
            else:
                # frontend provided but backend agrees (or no backend available):
                # prefer backend-normalized values when available, else frontend
                if geodata:
                    # apply city selection rules below; set non-city fields
                    for k in structured_keys:
                        if k == 'city':
                            continue
                        if geodata.get(k):
                            setattr(user, f'location_{k}', geodata.get(k))
                            changed.append(f'location_{k}')
                    user.location_source = geodata.get('location_provider') or 'nominatim'
                    chosen_source = user.location_source
                else:
                    # no backend: save frontend values
                    for k, fval in frontend_values.items():
                        if k == 'city':
                            # city handled below
                            if fval:
                                setattr(user, f'location_{k}', fval)
                                changed.append(f'location_{k}')
                            continue
                        if fval:
                            setattr(user, f'location_{k}', fval)
                            changed.append(f'location_{k}')
                    user.location_source = 'frontend'
                    chosen_source = 'frontend'
            changed.append('location_source')

        else:
            # No structured frontend location — use geocoder when available
            if geodata:
                # set non-city fields from backend
                for k in structured_keys:
                    if k == 'city':
                        continue
                    if geodata.get(k):
                        setattr(user, f'location_{k}', geodata.get(k))
                        changed.append(f'location_{k}')
                user.location_source = geodata.get('location_provider') or 'nominatim'
                chosen_source = user.location_source
                changed.append('location_source')
            else:
                # No geocode available — preserve any client-supplied city/state/country
                for k in ('city', 'state', 'country'):
                    if k in data and data.get(k):
                        setattr(user, f'location_{k}', data.get(k))
                        changed.append(f'location_{k}')
                user.location_source = 'client'
                chosen_source = 'client'
                changed.append('location_source')

        # CITY assignment: apply hierarchy per rules
        def _norm_str(x):
            return str(x).strip().lower() if x else None

        frontend_city = frontend_values.get('city')
        backend_city = geodata.get('city') if geodata else None
        backend_village = geodata.get('village') if geodata else None
        backend_subdistrict = geodata.get('subdistrict') if geodata else None
        backend_district = geodata.get('district') if geodata else None

        chosen_city = None
        if frontend_city:
            chosen_city = frontend_city
        else:
            if backend_city:
                be = _norm_str(backend_city)
                bv = _norm_str(backend_village)
                fv = _norm_str(frontend_values.get('village'))
                fsd = _norm_str(frontend_values.get('subdistrict'))
                fd = _norm_str(frontend_values.get('district'))
                # backend city allowed only if distinct from backend village and not equal to any frontend village/subdistrict/district
                if be and be != bv and be != fv and be != fsd and be != fd:
                    chosen_city = backend_city
                else:
                    chosen_city = None
            else:
                chosen_city = None

        # persist chosen_city to DB (ensure changed list updated)
        if chosen_city is not None:
            user.location_city = chosen_city
            changed.append('location_city')
        else:
            user.location_city = None
            changed.append('location_city')

        # debug log for decision
        try:
            logger.info('LOCATION_SOURCE_DECISION %s', json.dumps({
                'frontend_supplied': frontend_supplied,
                'frontend_values': frontend_values,
                'backend_values': geodata,
                'frontend_wins': frontend_wins,
                'chosen_source': chosen_source,
            }, ensure_ascii=False))
        except Exception:
            logger.info('LOCATION_SOURCE_DECISION %s', {
                'frontend_supplied': frontend_supplied,
                'frontend_values': frontend_values,
                'backend_values': geodata,
                'frontend_wins': frontend_wins,
                'chosen_source': chosen_source,
            })

        from django.utils import timezone
        user.location_updated_at = timezone.now()
        changed.append('location_updated_at')

        from apps.accounts.location_profile_service import location_text_updates

        location_data = {
            field.removeprefix('location_'): getattr(user, field)
            for field in changed
            if field in {f'location_{name}' for name in structured_keys}
        }
        # An explicit empty value clears a field, even when geocoding has a fallback.
        location_data.update({key: None for key in structured_keys
                              if key in request.data and frontend_values[key] is None})
        for field, value in location_text_updates(previous_location, location_data).items():
            setattr(user, field, value)
            changed.append(field)

        # Persist fields defensively
        try:
            if changed:
                user.save(update_fields=list(set(changed)))
            else:
                user.save()
        except Exception:
            user.save()
        try:
            from django.core.cache import cache
            cache.delete(f'user_recommendations:{user.id}')
        except Exception:
            logger.warning('Failed invalidating recommendation cache for user %s', user.id, exc_info=True)

        try:
            from apps.accounts.location_profile_service import apply_home_location
            from apps.locations.services.location_resolver_service import LocationResolverService
            resolution = LocationResolverService().resolve_legacy({
                'state': user.location_state or '',
                'district': user.location_district or '',
                'subdistrict': user.location_subdistrict or '',
                'village': user.location_village or '',
                'city': user.location_city or '',
                'location_tags': [
                    value for value in (user.location_state, user.location_district, user.location_subdistrict, user.location_village) if value
                ],
            })
            if resolution.resolved and resolution.confidence >= 0.85:
                from apps.accounts.location_profile_service import UserLocationPayload
                apply_home_location(
                    user,
                    UserLocationPayload(
                        state=resolution.state,
                        district=resolution.district,
                        subdistrict=resolution.subdistrict,
                        village=resolution.village,
                    ),
                    source='legacy_location_resolver',
                )
                if 'city' in location_data:
                    user.location_city = location_data['city'] or None
                    user.save(update_fields=['location_city', 'updated_at'])
        except Exception:
            logger.exception('Failed resolving canonical user location')

        # Return saved normalized hierarchy to the client
        payload = {
            'lat': user.location_lat,
            'lon': user.location_lon,
            'village': user.location_village,
            'city': user.location_city,
            'subdistrict': user.location_subdistrict,
            'district': user.location_district,
            'state': user.location_state,
            'country': user.location_country,
            'location_source': user.location_source,
            'location_updated_at': user.location_updated_at,
        }

        return Response(payload, status=status.HTTP_200_OK)


class AccountDeletionRequestView(APIView):
    """
    POST   /api/v1/auth/account/deletion-request/  → raise a deletion request
    GET    /api/v1/auth/account/deletion-request/  → status of the latest request
    DELETE /api/v1/auth/account/deletion-request/  → withdraw a pending request
    """
    permission_classes = [IsAuthenticated]
    throttle_classes = [AccountDeletionRateThrottle]

    @extend_schema(
        tags=['Auth'],
        request=AccountDeletionRequestCreateSerializer,
        responses={201: object_envelope_serializer('AccountDeletionRequestEnvelope', AccountDeletionRequestSerializer)},
    )
    def post(self, request):
        serializer = AccountDeletionRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        deletion_request = AccountDeletionService.create_request(
            user=request.user,
            reason=serializer.validated_data['reason'],
            notes=serializer.validated_data.get('notes', ''),
            ip_address=get_client_ip(request) or None,
        )
        return Response(
            AccountDeletionRequestSerializer(deletion_request).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(
        tags=['Auth'],
        responses={200: object_envelope_serializer('AccountDeletionStatusEnvelope', AccountDeletionRequestSerializer)},
    )
    def get(self, request):
        deletion_request = AccountDeletionService.get_latest_request(request.user)
        if not deletion_request:
            return Response({'detail': 'No deletion request found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(AccountDeletionRequestSerializer(deletion_request).data)

    @extend_schema(
        tags=['Auth'],
        request=None,
        responses={200: object_envelope_serializer('AccountDeletionCancelEnvelope', AccountDeletionRequestSerializer)},
    )
    def delete(self, request):
        deletion_request = AccountDeletionService.cancel_request(user=request.user)
        return Response(AccountDeletionRequestSerializer(deletion_request).data)
