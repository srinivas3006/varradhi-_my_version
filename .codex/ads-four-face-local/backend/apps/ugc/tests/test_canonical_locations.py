from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.locations.models import District, State, Subdistrict, Village
from apps.ugc.models import UserNewsSubmission, UserOTP


@pytest.fixture
def location_tree(db):
    state = State.objects.create(name_en='Telangana', slug='telangana', code='TS')
    district = District.objects.create(state=state, name_en='Suryapet', slug='suryapet')
    subdistrict = Subdistrict.objects.create(district=district, name_en='Mothey', slug='mothey')
    village = Village.objects.create(subdistrict=subdistrict, name_en='Kesaram', slug='kesaram')
    return state, district, subdistrict, village


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(
        email='ugc-canonical@example.com',
        password='pass12345',
        full_name='UGC Canonical User',
    )


def _auth_client(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')
    return client


def _submission(user, **overrides):
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title=overrides.pop('title', 'Canonical UGC'),
        description='Canonical UGC description',
        language=overrides.pop('language', 'en'),
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385044',
        location_lon='78.486671',
        country='India',
        status=UserNewsSubmission.Status.APPROVED,
        mobile_verified=True,
        **overrides,
    )


@pytest.mark.django_db
def test_submit_news_resolves_canonical_village(location_tree, user):
    _state, _district, _subdistrict, village = location_tree
    UserOTP.objects.create(
        mobile='9876543210',
        otp_code='123456',
        verified=True,
        expires_at=timezone.now() + timedelta(minutes=5),
    )
    payload = {
        'mobile': '9876543210',
        'title': 'Kesaram road update',
        'description': 'Road repair work started.',
        'category': 'local',
        'content_type': 'TEXT',
        'media_url': '',
        'thumbnail_url': '',
        'location_lat': '17.385044',
        'location_lon': '78.486671',
        'village': 'Kesaram',
        'subdistrict': 'Mothey',
        'district': 'Suryapet',
        'state': 'Telangana',
        'country': 'India',
    }

    response = _auth_client(user).post('/api/v1/ugc/submit/', payload, format='json')

    assert response.status_code == 201, response.content
    submission = UserNewsSubmission.objects.get(user=user)
    assert submission.canonical_village == village
    assert submission.village == 'Kesaram'


@pytest.mark.django_db
def test_ugc_local_feed_matches_canonical_village_without_legacy_text(location_tree, user):
    _state, _district, _subdistrict, village = location_tree
    _submission(user, title='Canonical only village', canonical_village=village, village='', subdistrict='', district='', state='')

    response = APIClient().get('/api/v1/ugc/feed/?scope=local&state=Telangana&district=Suryapet&village=Kesaram')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert [item['title'] for item in data] == ['Canonical only village']
    assert data[0]['state'] == 'Telangana'
    assert data[0]['district'] == 'Suryapet'
    assert data[0]['subdistrict'] == 'Mothey'
    assert data[0]['village'] == 'Kesaram'


@pytest.mark.django_db
def test_ugc_local_feed_keeps_legacy_fallback(user):
    _submission(user, title='Legacy village', village='Kesaram', subdistrict='Mothey', district='Suryapet', state='Telangana')

    response = APIClient().get('/api/v1/ugc/feed/?scope=local&state=Telangana&district=Suryapet&village=Kesaram')

    assert response.status_code == 200, response.content
    assert [item['title'] for item in response.json()['data']] == ['Legacy village']


@pytest.mark.django_db
def test_backfill_ugc_locations_dry_run_does_not_write(location_tree, user, tmp_path):
    _state, _district, _subdistrict, village = location_tree
    submission = _submission(user, title='Backfill me', village='Kesaram', subdistrict='Mothey', district='Suryapet', state='Telangana')
    report = tmp_path / 'ugc_backfill.json'

    call_command('backfill_ugc_locations', dry_run=True, report=str(report), only_unresolved=True)

    submission.refresh_from_db()
    assert submission.canonical_village_id is None
    assert report.exists()
    assert report.with_suffix('.csv').exists()

    call_command('backfill_ugc_locations', report=str(report), only_unresolved=True)
    submission.refresh_from_db()
    assert submission.canonical_village == village
