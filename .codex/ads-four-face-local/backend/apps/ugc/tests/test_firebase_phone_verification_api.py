import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ugc.models import UGCUserProfile


VERIFY_FIREBASE_PHONE_URL = '/api/v1/ugc/verify-firebase-phone/'


def _mock_firebase_phone(monkeypatch, mobile='9876543210'):
    monkeypatch.setattr(
        'apps.ugc.services.firebase_phone_verification.FirebaseUGCPhoneVerificationService.verify_id_token',
        classmethod(lambda cls, token: {
            'uid': 'firebase-phone-uid',
            'mobile': mobile,
            'phone_number': f'+91{mobile}',
            'claims': {},
        }),
    )


@pytest.mark.django_db
def test_firebase_phone_verification_binds_mobile_to_ugc_profile(monkeypatch, django_user_model):
    _mock_firebase_phone(monkeypatch)
    user = django_user_model.objects.create_user(
        email='ugc-phone@example.com',
        password='StrongPass123!',
        full_name='UGC Reporter',
    )
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.post(
        VERIFY_FIREBASE_PHONE_URL,
        {'id_token': 'valid-firebase-id-token'},
        format='json',
    )

    assert response.status_code == 200, response.content
    body = response.json()['data']
    assert body['message'] == 'Mobile verified.'
    assert body['verified'] is True
    assert body['mobile'] == '9876543210'
    assert body['reporter_level'] == UGCUserProfile.ReporterLevel.VERIFIED_USER

    profile = UGCUserProfile.objects.get(user=user)
    assert profile.verified_mobile == '9876543210'
    assert profile.mobile_verified_at is not None
    assert profile.reporter_level == UGCUserProfile.ReporterLevel.VERIFIED_USER


@pytest.mark.django_db
def test_firebase_phone_verification_rejects_different_bound_mobile(monkeypatch, django_user_model):
    _mock_firebase_phone(monkeypatch, mobile='9876543211')
    user = django_user_model.objects.create_user(
        email='ugc-phone-mismatch@example.com',
        password='StrongPass123!',
        full_name='UGC Reporter',
    )
    UGCUserProfile.objects.create(
        user=user,
        verified_mobile='9876543210',
        mobile_verified_at=timezone.now(),
        reporter_level=UGCUserProfile.ReporterLevel.VERIFIED_USER,
    )
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.post(
        VERIFY_FIREBASE_PHONE_URL,
        {'id_token': 'valid-firebase-id-token'},
        format='json',
    )

    assert response.status_code == 400
    assert response.json()['errors']['message'] == 'Submitted mobile does not match verified mobile.'


@pytest.mark.django_db
def test_firebase_phone_verification_requires_login():
    response = APIClient().post(
        VERIFY_FIREBASE_PHONE_URL,
        {'id_token': 'valid-firebase-id-token'},
        format='json',
    )

    assert response.status_code == 401
