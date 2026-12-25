import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import AdminUserActionLog, DeviceSession, PasswordResetAuditLog, UserFollowedLocation, UserRecentLocation
from apps.locations.models import District, State


def _client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')
    return client


@pytest.fixture
def admin_user(db):
    return get_user_model().objects.create_user(
        email='users-admin-api@example.com',
        password='pass12345',
        full_name='Users Admin',
        is_staff=True,
        is_superuser=True,
        is_admin=True,
    )


@pytest.fixture
def normal_user(db):
    return get_user_model().objects.create_user(
        email='managed-user-api@example.com',
        password='pass12345',
        full_name='Managed User',
    )


@pytest.mark.django_db
def test_admin_can_patch_user_flags(admin_user, normal_user):
    response = _client_for(admin_user).patch(
        f'/admin/api/users/{normal_user.id}/',
        {'is_contributor': True, 'full_name': 'Updated Name'},
        format='json',
    )

    assert response.status_code == 200, response.content
    body = response.json()['data']
    assert body['is_contributor'] is True
    assert body['full_name'] == 'Updated Name'


@pytest.mark.django_db
def test_admin_can_create_user_with_panel_role_and_status(admin_user):
    response = _client_for(admin_user).post(
        '/admin/api/users/',
        {
            'email': 'new-panel-admin@example.com',
            'full_name': 'New Panel Admin',
            'password': 'StrongPass123!',
            'role': 'admin',
            'status': 'inactive',
        },
        format='json',
    )

    assert response.status_code == 201, response.content
    created = get_user_model().objects.get(email='new-panel-admin@example.com')
    assert created.check_password('StrongPass123!')
    assert created.is_admin and created.is_staff and created.is_contributor
    assert created.is_active is False
    assert AdminUserActionLog.objects.filter(user=created, action='created', performed_by=admin_user).exists()


@pytest.mark.django_db
def test_account_actions_store_optional_audit_notes(admin_user, normal_user):
    client = _client_for(admin_user)
    response = client.post(
        f'/admin/api/users/{normal_user.id}/deactivate/',
        {'notes': 'Requested by support.'},
        format='json',
    )

    assert response.status_code == 200, response.content
    log = AdminUserActionLog.objects.get(user=normal_user, action='deactivated')
    assert log.notes == 'Requested by support.'
    listed = client.get(f'/admin/api/users/action-logs/?user={normal_user.id}&action=deactivated')
    assert listed.status_code == 200, listed.content
    assert listed.json()['data'][0]['notes'] == 'Requested by support.'


@pytest.mark.django_db
def test_admin_can_list_and_revoke_user_sessions(admin_user, normal_user):
    session = DeviceSession.objects.create(
        user=normal_user,
        device_id='device-1',
        device_name='Android',
        device_type=DeviceSession.DeviceType.ANDROID,
        refresh_token_jti='jti-1',
        is_active=True,
    )
    client = _client_for(admin_user)

    listed = client.get(f'/admin/api/users/{normal_user.id}/sessions/')
    assert listed.status_code == 200, listed.content
    assert listed.json()['data'][0]['id'] == str(session.id)

    revoked = client.post(f'/admin/api/users/{normal_user.id}/sessions/{session.id}/revoke/')
    assert revoked.status_code == 200, revoked.content
    assert revoked.json()['data']['is_active'] is False


@pytest.mark.django_db
def test_admin_force_logout_revokes_all_user_sessions(admin_user, normal_user):
    DeviceSession.objects.create(
        user=normal_user,
        device_id='device-1',
        device_type=DeviceSession.DeviceType.WEB,
        refresh_token_jti='jti-1',
    )
    DeviceSession.objects.create(
        user=normal_user,
        device_id='device-2',
        device_type=DeviceSession.DeviceType.ANDROID,
        refresh_token_jti='jti-2',
    )

    response = _client_for(admin_user).post(f'/admin/api/users/{normal_user.id}/force-logout/')

    assert response.status_code == 200, response.content
    assert response.json()['data']['revoked_sessions'] == 2
    assert not DeviceSession.objects.filter(user=normal_user, is_active=True).exists()


@pytest.mark.django_db
def test_admin_can_list_global_device_sessions_without_secrets(admin_user, normal_user):
    session = DeviceSession.objects.create(
        user=normal_user,
        device_id='global-device-1',
        device_name='Android',
        device_type=DeviceSession.DeviceType.ANDROID,
        fcm_token='sensitive-fcm-token',
        refresh_token_jti='sensitive-refresh-token-jti',
        is_active=True,
    )

    response = _client_for(admin_user).get(f'/admin/api/users/sessions/?user={normal_user.id}&device_type=android&is_active=true')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data[0]['id'] == str(session.id)
    assert data[0]['user_email'] == normal_user.email
    assert data[0]['has_fcm_token'] is True
    assert 'fcm_token' not in data[0]
    assert 'refresh_token_jti' not in data[0]
    assert 'sensitive-fcm-token' not in str(response.json())


@pytest.mark.django_db
def test_admin_can_list_password_reset_audits_without_tokens(admin_user, normal_user):
    audit = PasswordResetAuditLog.objects.create(
        user=normal_user,
        email=normal_user.email,
        action=PasswordResetAuditLog.Action.REQUESTED,
        metadata={'reason': 'test-only'},
    )

    response = _client_for(admin_user).get(f'/admin/api/users/password-reset-audits/?user={normal_user.id}&action=requested')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data[0]['id'] == str(audit.id)
    assert data[0]['email'] == normal_user.email
    assert 'token' not in data[0]
    assert 'token_hash' not in str(response.json())


@pytest.mark.django_db
def test_admin_can_list_user_followed_and_recent_locations(admin_user, normal_user):
    state = State.objects.create(name_en='Telangana', slug='admin-user-location-telangana', code='AULTS')
    district = District.objects.create(state=state, name_en='Suryapet', slug='admin-user-location-suryapet')
    followed = UserFollowedLocation.objects.create(user=normal_user, district=district)
    recent = UserRecentLocation.objects.create(user=normal_user, district=district)
    client = _client_for(admin_user)

    followed_response = client.get(f'/admin/api/users/{normal_user.id}/locations/followed/?is_active=true')
    recent_response = client.get(f'/admin/api/users/{normal_user.id}/locations/recent/')

    assert followed_response.status_code == 200, followed_response.content
    assert followed_response.json()['data'][0]['id'] == str(followed.id)
    assert followed_response.json()['data'][0]['location_type'] == 'district'
    assert recent_response.status_code == 200, recent_response.content
    assert recent_response.json()['data'][0]['id'] == str(recent.id)


@pytest.mark.django_db
def test_user_admin_diagnostic_endpoints_require_admin(normal_user):
    client = _client_for(normal_user)

    assert client.get('/admin/api/users/sessions/').status_code == 403
    assert client.get('/admin/api/users/password-reset-audits/').status_code == 403
    assert client.get(f'/admin/api/users/{normal_user.id}/locations/followed/').status_code == 403
