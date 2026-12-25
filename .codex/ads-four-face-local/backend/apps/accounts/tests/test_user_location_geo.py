from django.test import override_settings
from rest_framework.test import APITestCase
from django.urls import reverse
from django.contrib.auth import get_user_model
from unittest.mock import patch


class UserLocationGeoTests(APITestCase):
    def setUp(self):
        self.User = get_user_model()
        self.user = self.User.objects.create_user(email='geo@test.local', password='pass')
        self.url = '/api/v1/user/location/'

    @patch('apps.accounts.views.reverse_geocode')
    def test_reverse_geocode_saved_on_post(self, mock_reverse):
        mock_reverse.return_value = {
            'village': 'Kesaram',
            'city': 'Suryapet',
            'district': 'Suryapet',
            'state': 'Telangana',
            'country': 'India',
        }

        self.client.force_authenticate(self.user)
        resp = self.client.post(self.url, {'lat': 17.1832, 'lon': 79.6442}, format='json')
        self.assertEqual(resp.status_code, 200)

        self.user.refresh_from_db()
        self.assertEqual(self.user.location_village, 'Kesaram')
        self.assertEqual(self.user.location_city, 'Suryapet')
        self.assertEqual(self.user.location_district, 'Suryapet')
        self.assertEqual(self.user.location_state, 'Telangana')
        self.assertEqual(self.user.location_country, 'India')
        self.assertEqual(self.user.location_source, 'nominatim')

    @patch('apps.accounts.views.reverse_geocode')
    def test_location_post_falls_back_when_reverse_geocode_unavailable(self, mock_reverse):
        mock_reverse.return_value = {}

        self.client.force_authenticate(self.user)
        resp = self.client.post(
            self.url,
            {
                'lat': 17.1832,
                'lon': 79.6442,
                'state': ' Telangana ',
                'district': ' Suryapet ',
                'city': ' Suryapet ',
            },
            format='json',
        )
        self.assertEqual(resp.status_code, 200)

        self.user.refresh_from_db()
        self.assertEqual(self.user.location_state, 'Telangana')
        self.assertEqual(self.user.location_district, 'Suryapet')
        self.assertEqual(self.user.location_city, 'Suryapet')
        self.assertEqual(self.user.location_source, 'frontend')
