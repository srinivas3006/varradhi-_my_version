import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient

from apps.articles.models import EPaper


pytestmark = pytest.mark.django_db


def _client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _pdf(name='edition.pdf'):
    return SimpleUploadedFile(name, b'%PDF-1.4\n%VARADHI\n', content_type='application/pdf')


def test_public_epaper_list_returns_only_active_by_language(settings):
    settings.MEDIA_ROOT = settings.BASE_DIR / 'test_media'
    EPaper.objects.create(
        title='Active Telugu',
        pdf_file=_pdf('active.pdf'),
        edition_date=timezone.localdate(),
        language='te',
        is_active=True,
    )
    EPaper.objects.create(
        title='Inactive Telugu',
        pdf_file=_pdf('inactive.pdf'),
        edition_date=timezone.localdate(),
        language='te',
        is_active=False,
    )

    response = APIClient().get('/api/v1/articles/epapers/', {'lang': 'te'})

    assert response.status_code == 200
    assert [item['title'] for item in response.json()['data']] == ['Active Telugu']


def test_admin_epaper_create_activate_deactivate_and_permissions(settings, django_user_model):
    settings.MEDIA_ROOT = settings.BASE_DIR / 'test_media'
    admin = django_user_model.objects.create_user(email='epaper-admin@example.com', password='pass12345', is_admin=True)
    normal = django_user_model.objects.create_user(email='epaper-user@example.com', password='pass12345')

    forbidden = _client_for(normal).post('/admin/api/epapers/', {}, format='multipart')
    assert forbidden.status_code == 403

    response = _client_for(admin).post(
        '/admin/api/epapers/',
        {
            'title': 'Admin Edition',
            'pdf_file': _pdf('admin-edition.pdf'),
            'edition_date': str(timezone.localdate()),
            'language': 'te',
            'is_active': False,
        },
        format='multipart',
    )
    assert response.status_code == 201, response.content
    epaper_id = response.json()['data']['id']

    detail = _client_for(admin).get(f'/admin/api/epapers/{epaper_id}/')
    assert detail.status_code == 200
    assert detail.json()['data']['title'] == 'Admin Edition'

    activate = _client_for(admin).post(f'/admin/api/epapers/{epaper_id}/activate/')
    assert activate.status_code == 200
    assert activate.json()['data']['is_active'] is True

    deactivate = _client_for(admin).post(f'/admin/api/epapers/{epaper_id}/deactivate/')
    assert deactivate.status_code == 200
    assert deactivate.json()['data']['is_active'] is False

