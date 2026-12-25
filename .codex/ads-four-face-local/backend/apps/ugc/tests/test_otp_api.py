from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.core.checks import Error
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.core.checks import deployment_readiness_checks
from apps.ugc.models import OTPDelivery, UserOTP
from apps.ugc.services.otp_service import OTPService, OTPServiceUnavailable
from apps.ugc.services.sms_providers import (
    AWSSNSProvider,
    SMSConfigurationError,
    TwilioProvider,
    get_sms_provider,
)
from apps.ugc.tasks import send_otp_sms_task


@pytest.fixture(autouse=True)
def otp_test_settings(settings):
    cache.clear()
    settings.SMS_PROVIDER = 'mock'
    settings.PRIMARY_SMS_PROVIDER = 'mock'
    settings.FALLBACK_SMS_PROVIDER = ''
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.CELERY_TASK_EAGER_PROPAGATES = True
    settings.OTP_RESEND_COOLDOWN_SECONDS = 0
    settings.OTP_SEND_LIMIT_PER_IP = 20
    settings.OTP_SEND_LIMIT_PER_MOBILE = 5
    settings.OTP_SEND_LIMIT_PER_USER = 10
    yield
    cache.clear()


@pytest.mark.django_db
def test_otp_send_success_never_returns_otp(monkeypatch):
    monkeypatch.setattr(OTPService, 'generate_otp', staticmethod(lambda: '123456'))
    client = APIClient()

    response = client.post('/api/v1/ugc/send-otp/', {'mobile': '9876543210'}, format='json')

    assert response.status_code == 200, response.content
    body = response.json()
    assert body['data'] == {'message': 'OTP sent successfully.'}
    assert 'otp' not in body['data']
    record = UserOTP.objects.get(mobile='9876543210')
    assert record.otp_code != '123456'
    assert check_password('123456', record.otp_code)
    delivery = OTPDelivery.objects.get(otp=record, provider='mock')
    assert delivery.status == OTPDelivery.Status.SENT
    assert delivery.attempt_count == 1


@pytest.mark.django_db
def test_otp_verify_success(monkeypatch):
    monkeypatch.setattr(OTPService, 'generate_otp', staticmethod(lambda: '123456'))
    client = APIClient()
    send_response = client.post('/api/v1/ugc/send-otp/', {'mobile': '9876543210'}, format='json')
    assert send_response.status_code == 200, send_response.content

    response = client.post(
        '/api/v1/ugc/verify-otp/',
        {'mobile': '9876543210', 'otp': '123456'},
        format='json',
    )

    assert response.status_code == 200
    assert response.json()['data'] == {'message': 'OTP verified.', 'verified': True}
    record = UserOTP.objects.get(mobile='9876543210')
    assert record.verified is True
    assert record.attempts == 1
    assert record.expires_at <= timezone.now()


@pytest.mark.django_db
@pytest.mark.parametrize('mobile', ['987654321', '98765432101', '+918978941066', '89789 41066', 'abcd123456'])
def test_mobile_validation_rejects_non_indian_format(mobile):
    client = APIClient()

    response = client.post('/api/v1/ugc/send-otp/', {'mobile': mobile}, format='json')

    assert response.status_code == 400, response.content
    details = response.json()['errors']['details']
    assert details['mobile'] == ['Mobile number must contain exactly 10 digits.']


@pytest.mark.django_db
def test_otp_expiry_failure():
    client = APIClient()
    UserOTP.objects.create(
        mobile='9876543210',
        otp_code=make_password('123456'),
        expires_at=timezone.now() - timedelta(minutes=1),
    )

    response = client.post(
        '/api/v1/ugc/verify-otp/',
        {'mobile': '9876543210', 'otp': '123456'},
        format='json',
    )

    assert response.status_code == 400, response.content
    assert response.json()['errors']['message'] == 'OTP expired.'
    assert UserOTP.objects.get(mobile='9876543210').attempts == 0


@pytest.mark.django_db
def test_otp_wrong_code_failure():
    client = APIClient()
    UserOTP.objects.create(
        mobile='9876543210',
        otp_code=make_password('123456'),
        expires_at=timezone.now() + timedelta(minutes=5),
    )

    response = client.post(
        '/api/v1/ugc/verify-otp/',
        {'mobile': '9876543210', 'otp': '000000'},
        format='json',
    )

    assert response.status_code == 400, response.content
    assert response.json()['errors']['message'] == 'Invalid OTP.'
    assert UserOTP.objects.get(mobile='9876543210').attempts == 1


@pytest.mark.django_db
def test_otp_resend_cooldown(settings):
    settings.OTP_RESEND_COOLDOWN_SECONDS = 60
    client = APIClient()

    first = client.post('/api/v1/ugc/send-otp/', {'mobile': '9000000001'}, format='json')
    second = client.post('/api/v1/ugc/send-otp/', {'mobile': '9000000001'}, format='json')

    assert first.status_code == 200, first.content
    assert second.status_code == 429, second.content
    assert second.json()['errors']['message'] == 'Please wait 60 seconds before requesting another OTP.'


@pytest.mark.django_db
def test_otp_per_mobile_throttle(settings):
    settings.OTP_SEND_LIMIT_PER_MOBILE = 1
    settings.OTP_SEND_THROTTLE_WINDOW_SECONDS = 3600
    client = APIClient()

    first = client.post('/api/v1/ugc/send-otp/', {'mobile': '9000000002'}, format='json')
    second = client.post('/api/v1/ugc/send-otp/', {'mobile': '9000000002'}, format='json')

    assert first.status_code == 200, first.content
    assert second.status_code == 429, second.content
    assert second.json()['errors']['message'] == 'OTP request limit reached.'


@pytest.mark.django_db
def test_otp_per_ip_throttle(settings):
    settings.OTP_SEND_LIMIT_PER_IP = 1
    client = APIClient()

    first = client.post('/api/v1/ugc/send-otp/', {'mobile': '9000000011'}, format='json', REMOTE_ADDR='10.0.0.1')
    second = client.post('/api/v1/ugc/send-otp/', {'mobile': '9000000012'}, format='json', REMOTE_ADDR='10.0.0.1')

    assert first.status_code == 200, first.content
    assert second.status_code == 429, second.content
    assert second.json()['errors']['message'] == 'OTP request limit reached.'


@pytest.mark.django_db
def test_otp_per_user_throttle(settings):
    settings.OTP_SEND_LIMIT_PER_USER = 1
    settings.OTP_SEND_THROTTLE_WINDOW_SECONDS = 3600
    user = get_user_model().objects.create_user(
        email='otp-throttle@example.com',
        password='pass12345',
        full_name='OTP Throttle',
    )
    token = AccessToken.for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    first = client.post('/api/v1/ugc/send-otp/', {'mobile': '9000000005'}, format='json')
    second = client.post('/api/v1/ugc/send-otp/', {'mobile': '9000000006'}, format='json')

    assert first.status_code == 200, first.content
    assert second.status_code == 429, second.content
    assert second.json()['errors']['message'] == 'OTP request limit reached.'


def test_rate_limit_fails_closed_when_cache_unavailable(monkeypatch):
    def fail_add(*args, **kwargs):
        raise RuntimeError('redis down')

    monkeypatch.setattr('apps.ugc.services.otp_service.cache.add', fail_add)

    with pytest.raises(OTPServiceUnavailable, match='OTP service temporarily unavailable.'):
        OTPService._enforce_send_limits('9000000007', ip_address='127.0.0.1')


@pytest.mark.django_db
def test_redis_outage_returns_503(monkeypatch):
    def fail_add(*args, **kwargs):
        raise RuntimeError('redis down')

    monkeypatch.setattr('apps.ugc.services.otp_service.cache.add', fail_add)
    client = APIClient()

    response = client.post('/api/v1/ugc/send-otp/', {'mobile': '9000000099'}, format='json')

    assert response.status_code == 503
    assert response.json()['errors']['message'] == 'OTP service temporarily unavailable.'


@pytest.mark.django_db
def test_otp_max_verification_attempts(settings):
    settings.OTP_MAX_VERIFY_ATTEMPTS = 1
    client = APIClient()
    UserOTP.objects.create(
        mobile='9000000003',
        otp_code=make_password('123456'),
        attempts=1,
        expires_at=timezone.now() + timedelta(minutes=5),
    )

    response = client.post(
        '/api/v1/ugc/verify-otp/',
        {'mobile': '9000000003', 'otp': '123456'},
        format='json',
    )

    assert response.status_code == 400, response.content
    assert response.json()['errors']['message'] == 'OTP verification attempts exceeded.'


@pytest.mark.django_db
def test_otp_reuse_prevention():
    client = APIClient()
    UserOTP.objects.create(
        mobile='9000000004',
        otp_code=make_password('123456'),
        verified=True,
        expires_at=timezone.now(),
    )

    response = client.post(
        '/api/v1/ugc/verify-otp/',
        {'mobile': '9000000004', 'otp': '123456'},
        format='json',
    )

    assert response.status_code == 400, response.content
    assert response.json()['errors']['message'] == 'OTP already used.'


def test_provider_selection_mock(settings):
    settings.SMS_PROVIDER = 'mock'

    assert get_sms_provider().name == 'mock'


def test_provider_selection_missing_twilio_credentials(settings):
    settings.PRIMARY_SMS_PROVIDER = 'twilio'
    settings.TWILIO_ACCOUNT_SID = ''
    settings.TWILIO_AUTH_TOKEN = ''
    settings.TWILIO_FROM_NUMBER = ''

    with pytest.raises(SMSConfigurationError):
        get_sms_provider()


def test_startup_check_reports_missing_provider_credentials(settings):
    settings.DEBUG = False
    settings.ENVIRONMENT = 'production'
    settings.PRIMARY_SMS_PROVIDER = 'twilio'
    settings.TWILIO_ACCOUNT_SID = ''
    settings.TWILIO_AUTH_TOKEN = ''
    settings.TWILIO_FROM_NUMBER = ''
    settings.SECRET_KEY = 'x' * 60
    settings.ALLOWED_HOSTS = ['api.example.com']
    settings.ENABLE_CLIENT_YOUTUBE_ONLY = False
    settings.ENABLE_NOTIFICATIONS = False
    settings.MEDIA_PROVIDER = 's3'
    settings.AWS_STORAGE_BUCKET_NAME = 'bucket'

    issues = deployment_readiness_checks(None)

    assert any(isinstance(issue, Error) and issue.id == 'incite.E018' for issue in issues)


@pytest.mark.django_db
def test_provider_failover_marks_primary_failed_and_fallback_sent(monkeypatch, settings):
    settings.PRIMARY_SMS_PROVIDER = 'aws_sns'
    settings.FALLBACK_SMS_PROVIDER = 'mock'
    settings.AWS_ACCESS_KEY_ID = 'key'
    settings.AWS_SECRET_ACCESS_KEY = 'secret'
    settings.AWS_REGION = 'ap-south-1'

    class FakeSNS:
        def publish(self, **kwargs):
            raise RuntimeError('sns down')

    monkeypatch.setattr('boto3.client', lambda *args, **kwargs: FakeSNS())
    monkeypatch.setattr(OTPService, 'generate_otp', staticmethod(lambda: '123456'))
    client = APIClient()

    response = client.post('/api/v1/ugc/send-otp/', {'mobile': '9876543210'}, format='json')

    assert response.status_code == 200, response.content
    record = UserOTP.objects.get(mobile='9876543210')
    primary = OTPDelivery.objects.get(otp=record, provider='aws_sns')
    fallback = OTPDelivery.objects.get(otp=record, provider='mock')
    assert primary.status == OTPDelivery.Status.FAILED
    assert primary.attempt_count == 1
    assert fallback.status == OTPDelivery.Status.SENT
    assert fallback.attempt_count == 1


@pytest.mark.django_db
def test_idempotency_skips_second_send_for_same_provider(monkeypatch):
    calls = {'count': 0}

    def fake_send(self, mobile, otp):
        calls['count'] += 1
        return 'mock-id'

    monkeypatch.setattr('apps.ugc.services.sms_providers.MockProvider.send_otp', fake_send)
    otp_record = UserOTP.objects.create(
        mobile='9876543210',
        otp_code=make_password('123456'),
        expires_at=timezone.now() + timedelta(minutes=5),
    )
    delivery = OTPDelivery.objects.create(otp=otp_record, mobile='9876543210', provider='mock')

    send_otp_sms_task(str(delivery.id), '123456')
    send_otp_sms_task(str(delivery.id), '123456')

    assert calls['count'] == 1
    delivery.refresh_from_db()
    assert delivery.status == OTPDelivery.Status.SENT
    assert delivery.attempt_count == 1


@pytest.mark.django_db
def test_verification_per_mobile_throttle(settings):
    settings.OTP_VERIFY_LIMIT_PER_MOBILE = 1
    client = APIClient()
    UserOTP.objects.create(
        mobile='9000000088',
        otp_code=make_password('123456'),
        expires_at=timezone.now() + timedelta(minutes=5),
    )

    first = client.post('/api/v1/ugc/verify-otp/', {'mobile': '9000000088', 'otp': '000000'}, format='json')
    second = client.post('/api/v1/ugc/verify-otp/', {'mobile': '9000000088', 'otp': '000000'}, format='json')

    assert first.status_code == 400
    assert second.status_code == 429
    assert second.json()['errors']['message'] == 'OTP verification limit reached.'


def test_aws_sns_provider_sends(monkeypatch, settings):
    published = {}

    class FakeSNS:
        def publish(self, **kwargs):
            published.update(kwargs)
            return {'MessageId': 'msg-1'}

    monkeypatch.setattr('boto3.client', lambda *args, **kwargs: FakeSNS())
    settings.AWS_ACCESS_KEY_ID = 'key'
    settings.AWS_SECRET_ACCESS_KEY = 'secret'
    settings.AWS_REGION = 'ap-south-1'

    AWSSNSProvider().send_otp('9876543210', '123456')

    assert published['PhoneNumber'] == '+919876543210'
    assert '123456' in published['Message']


def test_twilio_provider_sends(monkeypatch, settings):
    calls = {}

    class FakeResponse:
        status_code = 201

    def fake_post(url, data, auth, timeout):
        calls.update({'url': url, 'data': data, 'auth': auth, 'timeout': timeout})
        return FakeResponse()

    monkeypatch.setattr('requests.post', fake_post)
    settings.TWILIO_ACCOUNT_SID = 'sid'
    settings.TWILIO_AUTH_TOKEN = 'token'
    settings.TWILIO_FROM_NUMBER = '+15005550006'

    TwilioProvider().send_otp('9876543210', '123456')

    assert calls['data']['To'] == '+919876543210'
    assert calls['auth'] == ('sid', 'token')
    assert '123456' in calls['data']['Body']


def test_send_otp_sms_task_retry_configuration():
    assert send_otp_sms_task.max_retries == 3
    assert send_otp_sms_task.retry_backoff is True
