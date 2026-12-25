import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.ugc.models import UGCUserProfile, UserNewsSubmission


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(
        email='ugc-feed@example.com',
        password='pass12345',
        full_name='UGC Feed User',
    )


@pytest.fixture
def auth_client(user):
    token = AccessToken.for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
    return client


def _submission(user, title, status=UserNewsSubmission.Status.APPROVED, **location):
    media_metadata = location.get('media_metadata', {'publication_level': 'global'})
    return UserNewsSubmission.objects.create(
        user=user,
        mobile='9876543210',
        title=title,
        description=f'{title} description',
        language=location.get('language', 'en'),
        content_type=UserNewsSubmission.ContentType.IMAGE,
        media_type=UserNewsSubmission.MediaType.IMAGE,
        media_url='https://example.com/media.jpg',
        thumbnail_url='https://example.com/thumb.jpg',
        location_lat='17.385044',
        location_lon='78.486671',
        village=location.get('village', ''),
        subdistrict=location.get('subdistrict', ''),
        district=location.get('district', ''),
        state=location.get('state', ''),
        country='India',
        status=status,
        published_at=location.get('published_at'),
        mobile_verified=True,
        media_metadata=media_metadata,
    )


def _items(response):
    return response.json()['data']


@pytest.mark.django_db
def test_approved_visible(user):
    published_at = timezone.now()
    _submission(
        user,
        'Approved UGC',
        district='Suryapet',
        state='Telangana',
        published_at=published_at,
    )

    response = APIClient().get('/api/v1/ugc/feed/')

    assert response.status_code == 200
    data = _items(response)
    assert len(data) == 1
    assert data[0]['type'] == 'ugc'
    assert data[0]['title'] == 'Approved UGC'
    assert data[0]['source'] == UserNewsSubmission.SourceType.USER_UPLOAD
    assert data[0]['published_at'] is not None
    assert data[0]['uploader']['display_name'] == 'UGC Feed User'
    assert data[0]['uploader']['avatar_url'] is None


@pytest.mark.django_db
def test_uploader_display_name_never_exposes_full_email():
    email_only_user = get_user_model().objects.create_user(
        email='citizen.reporter@example.com',
        password='pass12345',
        full_name='',
    )
    _submission(email_only_user, 'Email fallback UGC')

    response = APIClient().get('/api/v1/ugc/feed/')

    assert response.status_code == 200
    uploader = _items(response)[0]['uploader']
    assert uploader['display_name'] == 'citizen.reporter'
    assert '@' not in uploader['display_name']


@pytest.mark.django_db
def test_uploader_includes_profile_photo_url(user):
    user.profile_image = 'profiles/reporter.jpg'
    user.save(update_fields=['profile_image'])
    _submission(user, 'Avatar UGC')

    response = APIClient().get('/api/v1/ugc/feed/')

    assert response.status_code == 200
    avatar_url = _items(response)[0]['uploader']['avatar_url']
    assert avatar_url
    assert avatar_url.endswith('/profiles/reporter.jpg')


@pytest.mark.django_db
def test_rejected_hidden(user):
    _submission(user, 'Rejected UGC', status=UserNewsSubmission.Status.REJECTED)

    response = APIClient().get('/api/v1/ugc/feed/')

    assert response.status_code == 200
    assert _items(response) == []


@pytest.mark.django_db
def test_blocked_uploader_hidden(user):
    _submission(user, 'Blocked UGC')
    UGCUserProfile.objects.create(user=user, is_blocked_uploader=True)

    response = APIClient().get('/api/v1/ugc/feed/')

    assert response.status_code == 200
    assert _items(response) == []


@pytest.mark.django_db
def test_district_ranking(auth_client, user):
    user.location_district = 'Suryapet'
    user.location_state = 'Telangana'
    user.save(update_fields=['location_district', 'location_state'])
    _submission(user, 'Other district', district='Nalgonda', state='Telangana')
    _submission(user, 'District match', district='Suryapet', state='Telangana')

    response = auth_client.get('/api/v1/ugc/feed/')

    assert response.status_code == 200
    data = _items(response)
    assert data[0]['title'] == 'District match'
    assert data[0]['priority_score'] > data[1]['priority_score']


@pytest.mark.django_db
def test_village_ranking(auth_client, user):
    user.location_village = 'Kesaram'
    user.location_subdistrict = 'Mothey'
    user.location_district = 'Suryapet'
    user.location_state = 'Telangana'
    user.save(update_fields=['location_village', 'location_subdistrict', 'location_district', 'location_state'])
    _submission(user, 'District only', district='Suryapet', state='Telangana')
    _submission(user, 'Village match', village='Kesaram', subdistrict='Mothey', district='Suryapet', state='Telangana')

    response = auth_client.get('/api/v1/ugc/feed/')

    assert response.status_code == 200
    assert _items(response)[0]['title'] == 'Village match'


@pytest.mark.django_db
def test_anonymous_feed(user):
    _submission(user, 'Anonymous visible', district='Suryapet', state='Telangana')

    response = APIClient().get('/api/v1/ugc/feed/')

    assert response.status_code == 200
    data = _items(response)
    assert data[0]['title'] == 'Anonymous visible'
    assert data[0]['priority_score'] >= 0


@pytest.mark.django_db
def test_authenticated_personalized_feed(auth_client, user):
    user.location_state = 'Telangana'
    user.save(update_fields=['location_state'])
    _submission(user, 'AP item', state='Andhra Pradesh')
    _submission(user, 'Telangana item', state='Telangana')

    response = auth_client.get('/api/v1/ugc/feed/')

    assert response.status_code == 200
    assert _items(response)[0]['title'] == 'Telangana item'


@pytest.mark.django_db
def test_pagination_compatibility(user):
    _submission(user, 'First item')
    _submission(user, 'Second item')

    response = APIClient().get('/api/v1/ugc/feed/?page_size=1')

    assert response.status_code == 200
    body = response.json()
    assert len(body['data']) == 1
    assert 'next' in body['meta']
    assert 'previous' in body['meta']


@pytest.mark.django_db
def test_local_scope_shows_matching_district_for_guest(user):
    _submission(user, 'Suryapet UGC', district='Suryapet', state='Telangana')

    response = APIClient().get('/api/v1/ugc/feed/?scope=local&state=Telangana&district=Suryapet')

    assert response.status_code == 200
    assert [item['title'] for item in _items(response)] == ['Suryapet UGC']


@pytest.mark.django_db
@pytest.mark.parametrize('district', ['Hyderabad', 'Warangal'])
def test_local_scope_hides_unrelated_districts_for_guest(user, district):
    _submission(user, 'Suryapet UGC', district='Suryapet', state='Telangana')

    response = APIClient().get(f'/api/v1/ugc/feed/?scope=local&state=Telangana&district={district}')

    assert response.status_code == 200
    assert _items(response) == []


@pytest.mark.django_db
def test_main_scope_preserves_broad_feed(user):
    _submission(user, 'Suryapet UGC', district='Suryapet', state='Telangana')

    response = APIClient().get('/api/v1/ugc/feed/?scope=main&state=Telangana&district=Hyderabad')

    assert response.status_code == 200
    assert [item['title'] for item in _items(response)] == ['Suryapet UGC']


@pytest.mark.django_db
def test_missing_publication_level_does_not_leak_to_other_state(user):
    _submission(
        user,
        'Legacy Telangana UGC',
        state='Telangana',
        district='Hyderabad',
        media_metadata={},
    )
    _submission(
        user,
        'Global UGC',
        media_metadata={'publication_level': 'global'},
    )

    response = APIClient().get('/api/v1/ugc/feed/?scope=main&state=Andhra Pradesh')

    assert response.status_code == 200
    titles = [item['title'] for item in _items(response)]
    assert 'Global UGC' in titles
    assert 'Legacy Telangana UGC' not in titles


@pytest.mark.django_db
def test_feed_filters_language_and_all_disables_filter(user):
    _submission(user, 'English UGC', language='en')
    _submission(user, 'Telugu UGC', language='te')

    english = APIClient().get('/api/v1/ugc/feed/?lang=en')
    telugu = APIClient().get('/api/v1/ugc/feed/?lang=te')
    all_languages = APIClient().get('/api/v1/ugc/feed/?lang=all')

    assert [item['title'] for item in _items(english)] == ['English UGC']
    assert [item['title'] for item in _items(telugu)] == ['Telugu UGC']
    assert {item['title'] for item in _items(all_languages)} == {
        'English UGC',
        'Telugu UGC',
    }


@pytest.mark.django_db
def test_main_scope_keeps_fresh_ugc_above_old_location_match(user):
    fresh = _submission(user, 'Fresh Global')
    old_local = _submission(
        user,
        'Old Local',
        state='Telangana',
        district='Hyderabad',
    )
    UserNewsSubmission.objects.filter(pk=old_local.pk).update(
        created_at=timezone.now() - timezone.timedelta(days=10)
    )

    response = APIClient().get(
        '/api/v1/ugc/feed/?scope=main&lang=en&state=Telangana&district=Hyderabad'
    )

    assert response.status_code == 200
    assert _items(response)[0]['id'] == str(fresh.id)


@pytest.mark.django_db
@pytest.mark.parametrize('scope', ['main', 'local'])
def test_feed_orders_by_latest_publication_time(user, scope):
    now = timezone.now()
    older_publication = _submission(
        user,
        'Older publication',
        state='Telangana',
        district='Suryapet',
        published_at=now - timezone.timedelta(hours=2),
    )
    latest_publication = _submission(
        user,
        'Latest publication',
        state='Telangana',
        district='Suryapet',
        published_at=now,
    )
    UserNewsSubmission.objects.filter(pk=latest_publication.pk).update(
        created_at=older_publication.created_at - timezone.timedelta(days=1)
    )

    response = APIClient().get(
        f'/api/v1/ugc/feed/?scope={scope}&lang=en&state=Telangana&district=Suryapet'
    )

    assert response.status_code == 200
    assert [item['id'] for item in _items(response)[:2]] == [
        str(latest_publication.id),
        str(older_publication.id),
    ]


@pytest.mark.django_db
def test_local_scope_uses_authenticated_profile_location(auth_client, user):
    user.location_district = 'Suryapet'
    user.location_state = 'Telangana'
    user.save(update_fields=['location_district', 'location_state'])
    _submission(user, 'Suryapet UGC', district='Suryapet', state='Telangana')
    _submission(user, 'Hyderabad UGC', district='Hyderabad', state='Telangana')

    response = auth_client.get('/api/v1/ugc/feed/?scope=local')

    assert response.status_code == 200
    assert [item['title'] for item in _items(response)] == ['Suryapet UGC']


@pytest.mark.django_db
def test_local_scope_query_params_override_profile_location(auth_client, user):
    user.location_district = 'Hyderabad'
    user.location_state = 'Telangana'
    user.save(update_fields=['location_district', 'location_state'])
    _submission(user, 'Suryapet UGC', district='Suryapet', state='Telangana')
    _submission(user, 'Hyderabad UGC', district='Hyderabad', state='Telangana')

    response = auth_client.get('/api/v1/ugc/feed/?scope=local&state=Telangana&district=Suryapet')

    assert response.status_code == 200
    assert [item['title'] for item in _items(response)] == ['Suryapet UGC']


@pytest.mark.django_db
def test_local_scope_separates_location_cache(user):
    _submission(user, 'Suryapet UGC', district='Suryapet', state='Telangana')
    client = APIClient()

    first = client.get('/api/v1/ugc/feed/?scope=local&state=Telangana&district=Suryapet')
    second = client.get('/api/v1/ugc/feed/?scope=local&state=Telangana&district=Hyderabad')

    assert first.status_code == 200
    assert second.status_code == 200
    assert [item['title'] for item in _items(first)] == ['Suryapet UGC']
    assert _items(second) == []


@pytest.mark.django_db
def test_publication_level_global_visible_without_location(user):
    _submission(user, 'Global UGC', media_metadata={'publication_level': 'global'})

    response = APIClient().get('/api/v1/ugc/feed/')

    assert response.status_code == 200
    assert [item['title'] for item in _items(response)] == ['Global UGC']


@pytest.mark.django_db
def test_publication_level_state_visible_only_in_matching_state(user):
    _submission(user, 'Telangana State UGC', state='Telangana', media_metadata={'publication_level': 'state'})
    client = APIClient()

    matching = client.get('/api/v1/ugc/feed/?state=Telangana')
    other = client.get('/api/v1/ugc/feed/?state=Andhra Pradesh')
    missing = client.get('/api/v1/ugc/feed/')

    assert [item['title'] for item in _items(matching)] == ['Telangana State UGC']
    assert _items(other) == []
    assert _items(missing) == []


@pytest.mark.django_db
def test_publication_level_district_visible_only_in_matching_district(user):
    _submission(
        user,
        'Suryapet District UGC',
        state='Telangana',
        district='Suryapet',
        media_metadata={'publication_level': 'district'},
    )
    client = APIClient()

    matching = client.get('/api/v1/ugc/feed/?state=Telangana&district=Suryapet')
    other = client.get('/api/v1/ugc/feed/?state=Telangana&district=Hyderabad')
    missing = client.get('/api/v1/ugc/feed/?state=Telangana')

    assert [item['title'] for item in _items(matching)] == ['Suryapet District UGC']
    assert _items(other) == []
    assert _items(missing) == []


@pytest.mark.django_db
def test_publication_level_local_visible_only_in_matching_local_context(user):
    _submission(
        user,
        'Village Local UGC',
        state='Telangana',
        district='Suryapet',
        subdistrict='Mothey',
        village='Kesaram',
        media_metadata={'publication_level': 'local'},
    )
    client = APIClient()

    matching = client.get('/api/v1/ugc/feed/?state=Telangana&district=Suryapet&subdistrict=Mothey&village=Kesaram')
    district_only = client.get('/api/v1/ugc/feed/?state=Telangana&district=Suryapet')
    other_village = client.get('/api/v1/ugc/feed/?state=Telangana&district=Suryapet&subdistrict=Mothey&village=Other')

    assert [item['title'] for item in _items(matching)] == ['Village Local UGC']
    assert _items(district_only) == []
    assert _items(other_village) == []


@pytest.mark.django_db
def test_publication_level_rejected_content_remains_hidden(user):
    _submission(
        user,
        'Rejected Global UGC',
        status=UserNewsSubmission.Status.REJECTED,
        media_metadata={'publication_level': 'global'},
    )

    response = APIClient().get('/api/v1/ugc/feed/')

    assert response.status_code == 200
    assert _items(response) == []
