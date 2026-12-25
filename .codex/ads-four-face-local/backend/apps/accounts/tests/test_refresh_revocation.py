from unittest.mock import Mock

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import DeviceSession

pytestmark = pytest.mark.django_db


@pytest.fixture
def refresh_session(django_user_model):
    user = django_user_model.objects.create_user(email='revocation@example.com', password='password')
    token = RefreshToken.for_user(user)
    session = DeviceSession.objects.create(user=user, device_id='revocation-device',
                                           refresh_token_jti=token['jti'], is_active=True)
    return token, session


def refresh(token, session):
    return APIClient().post('/api/v1/auth/token/refresh/',
        {'refresh': str(token), 'device_id': session.device_id}, format='json')


def test_redis_revocation_rejects_matching_active_session(refresh_session, monkeypatch):
    token, session = refresh_session
    monkeypatch.setattr('apps.accounts.security.is_jti_blacklisted', lambda jti: True)
    response = refresh(token, session)
    assert response.status_code == 401, response.content
    assert response.json()['errors']['message'] == 'Session is invalid or has been revoked.'
    session.refresh_from_db()
    assert session.refresh_token_jti == token['jti']
    assert session.is_active


def test_valid_session_rotates_with_redis_available(refresh_session, monkeypatch):
    token, session = refresh_session
    monkeypatch.setattr('apps.accounts.security.is_jti_blacklisted', lambda jti: False)
    response = refresh(token, session)
    assert response.status_code == 200, response.content
    session.refresh_from_db()
    assert session.refresh_token_jti != token['jti']
    assert response.json()['data']['refresh']


@pytest.mark.parametrize('valid_session', [True, False])
def test_redis_outage_preserves_database_session_checks(refresh_session, monkeypatch, valid_session):
    token, session = refresh_session
    redis = Mock()
    redis.get.side_effect = RedisConnectionError('simulated outage')
    monkeypatch.setattr('apps.accounts.security._redis', lambda: redis)
    if not valid_session:
        session.is_active = False
        session.save(update_fields=['is_active'])
    response = refresh(token, session)
    assert response.status_code == (200 if valid_session else 401), response.content


def test_database_blacklist_still_rejects_refresh(refresh_session, monkeypatch):
    token, session = refresh_session
    token.blacklist()
    monkeypatch.setattr('apps.accounts.security.is_jti_blacklisted', lambda jti: False)
    response = refresh(token, session)
    assert response.status_code == 401, response.content
    session.refresh_from_db()
    assert session.refresh_token_jti == token['jti']


def test_revoke_is_durable_without_redis_and_is_idempotent(refresh_session, monkeypatch):
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
    token, session = refresh_session
    monkeypatch.setattr('apps.accounts.security._redis', lambda: None)
    client = APIClient()
    client.force_authenticate(session.user)
    for _ in range(2):
        response = client.post('/api/v1/auth/revoke/', {'jti': token['jti'], 'exp_seconds': 0}, format='json')
        assert response.status_code == 200, response.content
    session.refresh_from_db()
    assert not session.is_active
    assert BlacklistedToken.objects.filter(token__jti=token['jti']).count() == 1
    assert refresh(token, session).status_code == 401


def test_cannot_revoke_other_users_token(refresh_session, django_user_model):
    token, session = refresh_session
    other = django_user_model.objects.create_user(email='other-revoker@example.com', password='password')
    client = APIClient()
    client.force_authenticate(other)
    response = client.post('/api/v1/auth/revoke/', {'jti': token['jti']}, format='json')
    assert response.status_code == 404, response.content
    session.refresh_from_db()
    assert session.is_active


def test_failed_durable_write_does_not_report_revoked(refresh_session, monkeypatch):
    from django.db import DatabaseError
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
    token, session = refresh_session
    monkeypatch.setattr(BlacklistedToken.objects, 'get_or_create', Mock(side_effect=DatabaseError('simulated failure')))
    client = APIClient()
    client.force_authenticate(session.user)
    response = client.post('/api/v1/auth/revoke/', {'jti': token['jti']}, format='json')
    assert response.status_code == 500, response.content
    session.refresh_from_db()
    assert session.is_active


def test_legacy_owned_session_can_be_revoked_without_outstanding_token(refresh_session):
    from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
    token, session = refresh_session
    OutstandingToken.objects.filter(jti=token['jti']).delete()
    client = APIClient()
    client.force_authenticate(session.user)
    response = client.post('/api/v1/auth/revoke/', {'jti': token['jti']}, format='json')
    assert response.status_code == 200, response.content
    session.refresh_from_db()
    assert not session.is_active


def test_guest_cannot_revoke_token(refresh_session):
    token, _ = refresh_session
    response = APIClient().post('/api/v1/auth/revoke/', {'jti': token['jti']}, format='json')
    assert response.status_code == 401
