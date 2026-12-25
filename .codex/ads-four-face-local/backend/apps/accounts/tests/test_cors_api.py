import pytest
from django.test import Client, override_settings


@pytest.mark.django_db
@override_settings(
    CORS_ALLOWED_ORIGINS=['https://varadhiadmin.netlify.app'],
    CORS_ALLOW_ALL_ORIGINS=False,
)
def test_admin_origin_can_preflight_login():
    response = Client().options(
        '/api/v1/auth/login/',
        HTTP_ORIGIN='https://varadhiadmin.netlify.app',
        HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST',
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS='content-type,authorization',
    )

    assert response.status_code == 200
    assert response['access-control-allow-origin'] == 'https://varadhiadmin.netlify.app'
