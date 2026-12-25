from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from apps.ugc.models import UGCUserProfile


@override_settings(
    CACHES={
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'auth-tests',
        }
    }
)
class AuthFlowTests(APITestCase):
    def test_register_and_login(self):
        register_payload = {
            'email': 'testuser@example.com',
            'password': 'StrongPass123!',
            'password_confirm': 'StrongPass123!',
            'full_name': 'Test User',
            'device_id': 'test-device-id',
            'device_name': 'Pixel',
            'device_type': 'android',
            'fcm_token': 'token-1',
        }
        register_resp = self.client.post('/api/v1/auth/register/', register_payload, format='json')
        self.assertEqual(register_resp.status_code, status.HTTP_201_CREATED)

        login_payload = {
            'email': 'testuser@example.com',
            'password': 'StrongPass123!',
            'device_id': 'test-device-id',
            'device_name': 'Pixel',
            'device_type': 'android',
            'fcm_token': 'token-1',
            'installation_secret': register_resp.json()['data']['installation_secret'],
        }
        login_resp = self.client.post('/api/v1/auth/login/', login_payload, format='json')
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)

        body = login_resp.json()
        self.assertIn('data', body)
        self.assertIn('access', body['data'])
        self.assertIn('refresh', body['data'])

    def test_logout_is_idempotent_for_blacklisted_refresh_token(self):
        payload = {
            'email': 'logout-user@example.com',
            'password': 'StrongPass123!',
            'password_confirm': 'StrongPass123!',
            'full_name': 'Logout User',
            'device_id': 'logout-device-id',
            'device_name': 'Pixel',
            'device_type': 'android',
            'fcm_token': 'token-logout',
        }
        register_resp = self.client.post('/api/v1/auth/register/', payload, format='json')
        self.assertEqual(register_resp.status_code, status.HTTP_201_CREATED)
        tokens = register_resp.json()['data']
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

        logout_payload = {
            'refresh': tokens['refresh'],
            'logout_all_devices': False,
        }
        first_resp = self.client.post('/api/v1/auth/logout/', logout_payload, format='json')
        second_resp = self.client.post('/api/v1/auth/logout/', logout_payload, format='json')

        self.assertEqual(first_resp.status_code, status.HTTP_200_OK, first_resp.content)
        self.assertEqual(second_resp.status_code, status.HTTP_200_OK, second_resp.content)
        self.assertEqual(second_resp.json()['data']['message'], 'Successfully logged out.')

    def test_profile_includes_bound_verified_mobile(self):
        user = get_user_model().objects.create_user(
            email='profile-mobile@example.com',
            password='StrongPass123!',
            full_name='Profile Mobile',
        )
        UGCUserProfile.objects.create(
            user=user,
            verified_mobile='9014066807',
            mobile_verified_at=timezone.now(),
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')

        response = self.client.get('/api/v1/auth/me/')

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        data = response.json()['data']
        self.assertEqual(data['verified_mobile'], '9014066807')
        self.assertTrue(data['mobile_verified'])

    def test_profile_returns_unverified_mobile_state(self):
        user = get_user_model().objects.create_user(
            email='profile-unverified@example.com',
            password='StrongPass123!',
            full_name='Profile Unverified',
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')

        response = self.client.get('/api/v1/auth/me/')

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        data = response.json()['data']
        self.assertIsNone(data['verified_mobile'])
        self.assertFalse(data['mobile_verified'])
