import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.mail import send_mail
from django.utils import timezone
from django.views.generic import TemplateView
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.throttles import AccountDeletionRateThrottle
from apps.core.client_ip import get_client_ip

from .account_deletion_service import AccountDeletionService
from .models import AccountDeletionRequest
from .serializers import AccountDeletionRequestSerializer

logger = logging.getLogger(__name__)

User = get_user_model()

WEB_DELETION_CACHE_PREFIX = 'account_deletion_web'
WEB_DELETION_TTL_MINUTES = 15


def _hash_code(code: str) -> str:
    return hashlib.sha256((code or '').encode('utf-8')).hexdigest()


def _cache_key(request_token: str) -> str:
    return f'{WEB_DELETION_CACHE_PREFIX}:{request_token}'


def _normalize_mobile(value: str) -> str:
    text = ''.join(ch for ch in str(value or '').strip() if ch.isdigit() or ch == '+')
    return text[:20]


def _find_user(*, email: str = '', mobile: str = ''):
    normalized_email = (email or '').strip().lower()
    normalized_mobile = _normalize_mobile(mobile)
    if normalized_email:
        return User.objects.filter(email=normalized_email, is_active=True).first()
    if normalized_mobile:
        try:
            from apps.ugc.models import UGCUserProfile
        except Exception:
            return None
        profile = (
            UGCUserProfile.objects
            .select_related('user')
            .filter(verified_mobile=normalized_mobile, user__is_active=True)
            .first()
        )
        return profile.user if profile else None
    return None


class AccountDeletionPageView(TemplateView):
    template_name = 'account_deletion.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['support_email'] = (getattr(settings, 'SUPPORT_EMAIL', '') or '').strip()
        context['code_ttl_minutes'] = WEB_DELETION_TTL_MINUTES
        return context


class PublicAccountDeletionStartSerializer(serializers.Serializer):
    email = serializers.EmailField(required=False, allow_blank=True)
    mobile = serializers.CharField(required=False, allow_blank=True, max_length=20)
    reason = serializers.ChoiceField(
        choices=AccountDeletionRequest.Reason.choices,
        default=AccountDeletionRequest.Reason.PRIVACY,
    )
    notes = serializers.CharField(required=False, allow_blank=True, max_length=1000)
    confirm = serializers.BooleanField()

    def validate(self, attrs):
        email = (attrs.get('email') or '').strip().lower()
        mobile = _normalize_mobile(attrs.get('mobile') or '')
        if not email and not mobile:
            raise serializers.ValidationError({'detail': 'Enter your registered email or verified mobile number.'})
        if not attrs.get('confirm'):
            raise serializers.ValidationError({'confirm': 'You must confirm that approved account deletion is irreversible.'})
        attrs['email'] = email
        attrs['mobile'] = mobile
        return attrs


class PublicAccountDeletionVerifySerializer(serializers.Serializer):
    request_token = serializers.CharField(max_length=128)
    verification_code = serializers.CharField(max_length=12)


class PublicAccountDeletionStartView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [AccountDeletionRateThrottle]

    def post(self, request):
        serializer = PublicAccountDeletionStartSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = _find_user(email=data.get('email', ''), mobile=data.get('mobile', ''))
        code = f'{secrets.randbelow(1000000):06d}'
        request_token = secrets.token_urlsafe(32)
        cache.set(
            _cache_key(request_token),
            {
                'user_id': str(user.id) if user else '',
                'code_hash': _hash_code(code),
                'reason': data['reason'],
                'notes': data.get('notes', ''),
                'email': data.get('email', ''),
                'mobile': data.get('mobile', ''),
                'requested_ip': get_client_ip(request),
                'created_at': timezone.now().isoformat(),
            },
            timeout=int(timedelta(minutes=WEB_DELETION_TTL_MINUTES).total_seconds()),
        )

        if user:
            subject = 'Verify your Vaaradhi account deletion request'
            body = (
                'We received a request to delete your Vaaradhi Telugu News account.\n\n'
                f'Your verification code is: {code}\n\n'
                f'This code expires in {WEB_DELETION_TTL_MINUTES} minutes.\n\n'
                'If you did not request account deletion, ignore this email and your account will remain unchanged.'
            )
            try:
                sent_count = send_mail(
                    subject,
                    body,
                    getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@varadhi.local'),
                    [user.email],
                    fail_silently=False,
                )
            except Exception:
                logger.exception('Account deletion verification email delivery failed')
                sent_count = 0
            if sent_count < 1:
                logger.warning('Account deletion verification email was not accepted for delivery')

        payload = {
            'message': 'A verification code has been sent to the email address on your Vaaradhi account.',
            'request_token': request_token,
            'expires_in_minutes': WEB_DELETION_TTL_MINUTES,
            'masked_email': _mask_email_for_display(data.get('email', '')) if data.get('email') else 'your account email',
        }
        if user and getattr(settings, 'ACCOUNT_DELETION_WEB_EXPOSE_CODE', False):
            payload['verification_code'] = code
        return Response(payload, status=status.HTTP_200_OK)


class PublicAccountDeletionVerifyView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [AccountDeletionRateThrottle]

    def post(self, request):
        serializer = PublicAccountDeletionVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        request_token = data['request_token']
        cached = cache.get(_cache_key(request_token))
        if not cached:
            return Response({'detail': 'Verification code expired. Please request a new code.'}, status=status.HTTP_400_BAD_REQUEST)
        if not cached.get('user_id'):
            return Response({'detail': 'Invalid verification code.'}, status=status.HTTP_400_BAD_REQUEST)
        if not secrets.compare_digest(cached.get('code_hash', ''), _hash_code(data['verification_code'].strip())):
            return Response({'detail': 'Invalid verification code.'}, status=status.HTTP_400_BAD_REQUEST)

        user = User.objects.filter(id=cached.get('user_id'), is_active=True).first()
        if not user:
            cache.delete(_cache_key(request_token))
            return Response({'detail': 'The account is no longer active or could not be found.'}, status=status.HTTP_404_NOT_FOUND)

        deletion_request = AccountDeletionService.create_request(
            user=user,
            reason=cached.get('reason') or AccountDeletionRequest.Reason.OTHER,
            notes=cached.get('notes') or '',
            ip_address=cached.get('requested_ip') or get_client_ip(request) or None,
        )
        cache.delete(_cache_key(request_token))
        return Response(AccountDeletionRequestSerializer(deletion_request).data, status=status.HTTP_201_CREATED)


def _mask_email_for_display(email: str) -> str:
    email = (email or '').strip()
    if '@' not in email:
        return ''
    local, _, domain = email.partition('@')
    keep = local[:2]
    return f'{keep}{"*" * max(len(local) - len(keep), 1)}@{domain}'
