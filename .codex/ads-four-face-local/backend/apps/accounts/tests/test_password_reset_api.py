import pytest
from datetime import timedelta
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import PasswordResetAuditLog, PasswordResetToken


@pytest.fixture(autouse=True)
def clear_password_reset_cache():
    cache.clear()


@pytest.fixture
def user(db, django_user_model):
    return django_user_model.objects.create_user(
        email='reset-user@example.com',
        password='OldPass123!',
        full_name='Reset User',
    )


@pytest.mark.django_db
@override_settings(DEBUG=True, PASSWORD_RESET_EXPOSE_TOKEN=True, PASSWORD_RESET_RATE_LIMIT_SECONDS=1)
def test_password_reset_request_verify_and_confirm(user):
    client = APIClient()
    request_response = client.post(
        '/api/v1/auth/password/reset/request/',
        {'email': user.email},
        format='json',
    )

    assert request_response.status_code == 200, request_response.content
    reset_token = request_response.json()['data']['reset_token']
    assert PasswordResetToken.objects.filter(user=user, used_at__isnull=True).exists()
    assert PasswordResetAuditLog.objects.filter(user=user, action=PasswordResetAuditLog.Action.REQUESTED).exists()

    verify_response = client.post(
        '/api/v1/auth/password/reset/verify/',
        {'email': user.email, 'token': reset_token},
        format='json',
    )
    assert verify_response.status_code == 200, verify_response.content
    assert verify_response.json()['data']['verified'] is True

    confirm_response = client.post(
        '/api/v1/auth/password/reset/confirm/',
        {
            'email': user.email,
            'token': reset_token,
            'new_password': 'NewPass123!',
            'new_password_confirm': 'NewPass123!',
        },
        format='json',
    )
    assert confirm_response.status_code == 200, confirm_response.content

    user.refresh_from_db()
    assert user.check_password('NewPass123!')
    assert PasswordResetToken.objects.get(user=user).used_at is not None
    assert PasswordResetAuditLog.objects.filter(user=user, action=PasswordResetAuditLog.Action.RESET).exists()


@pytest.mark.django_db
@override_settings(DEBUG=True, PASSWORD_RESET_EXPOSE_TOKEN=True, PASSWORD_RESET_RATE_LIMIT_SECONDS=1)
def test_password_reset_token_cannot_be_reused(user):
    client = APIClient()
    reset_token = client.post(
        '/api/v1/auth/password/reset/request/',
        {'email': user.email},
        format='json',
    ).json()['data']['reset_token']
    payload = {
        'email': user.email,
        'token': reset_token,
        'new_password': 'NewPass123!',
        'new_password_confirm': 'NewPass123!',
    }

    first = client.post('/api/v1/auth/password/reset/confirm/', payload, format='json')
    second = client.post('/api/v1/auth/password/reset/confirm/', payload, format='json')

    assert first.status_code == 200, first.content
    assert second.status_code == 400, second.content


@pytest.mark.django_db
@override_settings(DEBUG=True, PASSWORD_RESET_EXPOSE_TOKEN=True, PASSWORD_RESET_RATE_LIMIT_SECONDS=1)
def test_password_reset_expired_token_fails(user):
    client = APIClient()
    reset_token = client.post(
        '/api/v1/auth/password/reset/request/',
        {'email': user.email},
        format='json',
    ).json()['data']['reset_token']
    PasswordResetToken.objects.filter(user=user).update(expires_at=timezone.now() - timedelta(minutes=1))

    response = client.post(
        '/api/v1/auth/password/reset/verify/',
        {'email': user.email, 'token': reset_token},
        format='json',
    )

    assert response.status_code == 400, response.content


@pytest.mark.django_db
@override_settings(DEBUG=True, PASSWORD_RESET_RATE_LIMIT_SECONDS=60)
def test_password_reset_request_is_throttled(user):
    client = APIClient()

    first = client.post('/api/v1/auth/password/reset/request/', {'email': user.email}, format='json')
    second = client.post('/api/v1/auth/password/reset/request/', {'email': user.email}, format='json')

    assert first.status_code == 200, first.content
    assert second.status_code == 429, second.content
    assert PasswordResetAuditLog.objects.filter(user=user, action=PasswordResetAuditLog.Action.THROTTLED).exists()


@pytest.mark.django_db
@override_settings(DEBUG=True)
def test_password_reset_unknown_email_does_not_enumerate_users():
    client = APIClient()

    response = client.post(
        '/api/v1/auth/password/reset/request/',
        {'email': 'missing@example.com'},
        format='json',
    )

    assert response.status_code == 200, response.content
    assert 'reset_token' not in response.json()['data']


@pytest.mark.django_db
@override_settings(DEBUG=True, PASSWORD_RESET_EXPOSE_TOKEN=False, PASSWORD_RESET_RATE_LIMIT_SECONDS=1)
def test_password_reset_token_not_exposed_unless_explicitly_enabled(user):
    client = APIClient()

    response = client.post(
        '/api/v1/auth/password/reset/request/',
        {'email': user.email},
        format='json',
    )

    assert response.status_code == 200, response.content
    assert 'reset_token' not in response.json()['data']
    assert PasswordResetToken.objects.filter(user=user, used_at__isnull=True).exists()


@pytest.mark.django_db
@override_settings(DEBUG=True, PASSWORD_RESET_RATE_LIMIT_SECONDS=5)
def test_password_reset_cooldown_uses_current_setting_for_existing_keys(user):
    client = APIClient()
    cache.set(
        f'password_reset:cooldown:{user.email}',
        str((timezone.now() - timedelta(seconds=10)).timestamp()),
        timeout=60,
    )

    response = client.post(
        '/api/v1/auth/password/reset/request/',
        {'email': user.email},
        format='json',
    )

    assert response.status_code == 200, response.content
