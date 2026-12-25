import pytest
from datetime import timedelta
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.posters.models import Poster, PosterCategory, PosterImage


GOOD_MORNING = 'good_morning'
FESTIVAL = 'festival'
PANCHANGAM = 'panchangam'
HEALTH_TIP = 'health_tip'
JYOTHISHYAM = 'jyothishyam'
GOVERNMENT_UPDATE = 'government_update'
DAILY_QUOTE = 'daily_quote'


def _poster(title, **overrides):
    data = {
        'title': title,
        'category': GOOD_MORNING,
        'image_url': f'https://cdn.varadhi.example.com/posters/{title.lower().replace(" ", "-")}.jpg',
        'thumbnail_url': '',
        'language': 'te',
        'festival_name': '',
        'is_active': True,
        'sort_order': 0,
    }
    data.update(overrides)
    return Poster.objects.create(**data)


def _client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')
    return client


@pytest.mark.django_db
def test_guest_can_list_active_posters_with_envelope():
    _poster('Good Morning')

    response = APIClient().get('/api/v1/posters/')

    assert response.status_code == 200
    body = response.json()
    assert body['data'][0]['title'] == 'Good Morning'
    assert body['data'][0]['category'] == GOOD_MORNING
    assert body['data'][0]['share_url'].endswith(f"/poster/{body['data'][0]['id']}/")
    assert 'next' in body['meta']
    assert 'previous' in body['meta']
    assert body['errors'] is None


@pytest.mark.django_db
def test_inactive_posters_are_hidden():
    _poster('Visible Poster')
    _poster('Hidden Poster', is_active=False)

    response = APIClient().get('/api/v1/posters/')

    assert response.status_code == 200
    titles = [item['title'] for item in response.json()['data']]
    assert titles == ['Visible Poster']


@pytest.mark.django_db
def test_public_feed_respects_poster_schedule():
    now = timezone.now()
    _poster('Always Visible')
    _poster('Current Poster', starts_at=now - timedelta(hours=1), ends_at=now + timedelta(hours=1))
    _poster('Future Poster', starts_at=now + timedelta(hours=1))
    _poster('Expired Poster', ends_at=now - timedelta(hours=1))

    response = APIClient().get('/api/v1/posters/')

    assert response.status_code == 200
    assert {item['title'] for item in response.json()['data']} == {'Always Visible', 'Current Poster'}


@pytest.mark.django_db
def test_scheduled_poster_detail_is_hidden_outside_visibility_window():
    poster = _poster('Future Poster', starts_at=timezone.now() + timedelta(hours=1))

    response = APIClient().get(f'/api/v1/posters/{poster.id}/')

    assert response.status_code == 404


@pytest.mark.django_db
def test_admin_rejects_invalid_poster_schedule(django_user_model):
    admin_user = django_user_model.objects.create_user(
        email='poster-schedule-admin@example.com', password='pass12345', is_admin=True,
    )
    now = timezone.now()

    response = _client_for(admin_user).post(
        '/admin/api/posters/',
        {
            'title': 'Invalid Schedule',
            'category': GOOD_MORNING,
            'image_url': 'https://cdn.varadhi.example.com/cards/invalid-schedule.jpg',
            'starts_at': (now + timedelta(hours=2)).isoformat(),
            'ends_at': (now + timedelta(hours=1)).isoformat(),
        },
        format='json',
    )

    assert response.status_code == 400
    assert response.json()['errors']['details']['ends_at'] == ['End time must be later than start time.']


@pytest.mark.django_db
def test_category_filter_works():
    _poster('Good Morning')
    _poster('Festival Poster', category=FESTIVAL)

    response = APIClient().get('/api/v1/posters/?category=festival')

    assert response.status_code == 200
    assert [item['title'] for item in response.json()['data']] == ['Festival Poster']


@pytest.mark.django_db
def test_language_filter_works_through_lang_param():
    _poster('Telugu Poster', language='te')
    _poster('English Poster', language='en')

    response = APIClient().get('/api/v1/posters/?lang=en')

    assert response.status_code == 200
    assert [item['title'] for item in response.json()['data']] == ['English Poster']


@pytest.mark.django_db
def test_all_language_returns_posters_from_every_language():
    _poster('Telugu Poster', language='te')
    _poster('English Poster', language='en')

    response = APIClient().get('/api/v1/posters/?lang=all')

    assert response.status_code == 200
    assert {item['title'] for item in response.json()['data']} == {
        'Telugu Poster',
        'English Poster',
    }


@pytest.mark.django_db
def test_pagination_works():
    _poster('First Poster', sort_order=1)
    _poster('Second Poster', sort_order=2)

    response = APIClient().get('/api/v1/posters/?page_size=1')

    assert response.status_code == 200
    body = response.json()
    assert len(body['data']) == 1
    assert body['meta']['next'] is not None
    assert 'previous' in body['meta']


@pytest.mark.django_db
def test_uploaded_image_url_takes_precedence_over_legacy_image_url(settings):
    settings.MEDIA_URL = '/media/'
    _poster(
        'Uploaded Poster',
        image='posters/2026/06/uploaded.jpg',
        image_url='https://cdn.varadhi.example.com/posters/fallback.jpg',
    )

    response = APIClient().get('/api/v1/posters/')

    assert response.status_code == 200
    image_url = response.json()['data'][0]['image_url']
    assert image_url.endswith('/media/posters/2026/06/uploaded.jpg')
    assert response.json()['data'][0]['share_url'].endswith(f"/poster/{response.json()['data'][0]['id']}/")


@pytest.mark.django_db
def test_legacy_image_url_is_used_when_no_image_file_exists():
    _poster('Legacy Poster', image_url='https://cdn.varadhi.example.com/posters/legacy.jpg')

    response = APIClient().get('/api/v1/posters/')

    assert response.status_code == 200
    assert response.json()['data'][0]['image_url'] == 'https://cdn.varadhi.example.com/posters/legacy.jpg'


def test_poster_admin_exposes_safe_image_upload_field():
    model_admin = admin.site._registry[Poster]

    assert 'image' in model_admin.fields
    assert 'image_preview' in model_admin.readonly_fields


@pytest.mark.django_db
def test_poster_requires_uploaded_image_or_image_url():
    poster = Poster(
        title='Missing Image',
        category=GOOD_MORNING,
        image_url='',
        language='te',
    )

    with pytest.raises(ValidationError):
        poster.full_clean()


@pytest.mark.django_db
def test_info_card_category_filter_works_for_new_categories():
    _poster('Today Panchangam', category=PANCHANGAM)
    _poster('Health Tip', category=HEALTH_TIP)

    response = APIClient().get('/api/v1/posters/?category=panchangam&lang=te')

    assert response.status_code == 200
    data = response.json()['data']
    assert [item['title'] for item in data] == ['Today Panchangam']
    assert data[0]['category'] == PANCHANGAM
    assert data[0]['images'][0]['image_url'] == data[0]['image_url']


@pytest.mark.django_db
def test_multiple_poster_images_return_sorted_for_swipe_ui():
    poster = _poster('Jyothishyam Card', category=JYOTHISHYAM)
    PosterImage.objects.create(poster=poster, image_url='https://cdn.varadhi.example.com/cards/2.jpg', sort_order=2)
    PosterImage.objects.create(poster=poster, image_url='https://cdn.varadhi.example.com/cards/1.jpg', sort_order=1)

    response = APIClient().get('/api/v1/posters/?category=jyothishyam')

    assert response.status_code == 200
    images = response.json()['data'][0]['images']
    assert [image['image_url'] for image in images] == [
        'https://cdn.varadhi.example.com/cards/1.jpg',
        'https://cdn.varadhi.example.com/cards/2.jpg',
    ]


@pytest.mark.django_db
def test_admin_can_create_card_and_add_images(django_user_model):
    admin_user = django_user_model.objects.create_user(
        email='poster-admin@example.com',
        password='pass12345',
        full_name='Poster Admin',
        is_admin=True,
    )
    client = _client_for(admin_user)

    create = client.post(
        '/api/v1/posters/admin/',
        {
            'title': 'Government Update',
            'category': GOVERNMENT_UPDATE,
            'image_url': 'https://cdn.varadhi.example.com/cards/gov-main.jpg',
            'language': 'te',
            'is_active': True,
        },
        format='json',
    )

    assert create.status_code == 201, create.content
    poster_id = create.json()['data']['id']
    first = client.post(
        f'/api/v1/posters/admin/{poster_id}/images/',
        {'image_url': 'https://cdn.varadhi.example.com/cards/gov-1.jpg', 'sort_order': 2},
        format='json',
    )
    second = client.post(
        f'/api/v1/posters/admin/{poster_id}/images/',
        {'image_url': 'https://cdn.varadhi.example.com/cards/gov-0.jpg', 'sort_order': 1},
        format='json',
    )

    assert first.status_code == 201, first.content
    assert second.status_code == 201, second.content
    public = APIClient().get('/api/v1/posters/?category=government_update')
    assert [image['sort_order'] for image in public.json()['data'][0]['images']] == [1, 2]


@pytest.mark.django_db
def test_non_admin_cannot_manage_cards(django_user_model):
    user = django_user_model.objects.create_user(email='poster-user@example.com', password='pass12345')

    response = _client_for(user).post(
        '/api/v1/posters/admin/',
        {
            'title': 'Blocked',
            'category': DAILY_QUOTE,
            'image_url': 'https://cdn.varadhi.example.com/cards/blocked.jpg',
        },
        format='json',
    )

    assert response.status_code == 403


@pytest.mark.django_db
def test_admin_can_manage_dynamic_poster_categories(django_user_model):
    admin_user = django_user_model.objects.create_user(
        email='poster-category-admin@example.com', password='pass12345', is_admin=True,
    )
    client = _client_for(admin_user)

    created = client.post(
        '/admin/api/posters/categories/',
        {'slug': 'sports_update', 'name': 'Sports Update', 'icon': 'sports', 'sort_order': 20},
        format='json',
    )
    assert created.status_code == 201, created.content
    category_id = created.json()['data']['id']

    poster = client.post(
        '/admin/api/posters/',
        {
            'title': 'Sports Card', 'category': 'sports_update',
            'image_url': 'https://cdn.varadhi.example.com/cards/sports.jpg',
        },
        format='json',
    )
    assert poster.status_code == 201, poster.content

    renamed = client.patch(
        f'/admin/api/posters/categories/{category_id}/',
        {'slug': 'daily_sports', 'name': 'Daily Sports'},
        format='json',
    )
    assert renamed.status_code == 200, renamed.content
    assert Poster.objects.get(id=poster.json()['data']['id']).category == 'daily_sports'

    blocked_delete = client.delete(f'/admin/api/posters/categories/{category_id}/')
    assert blocked_delete.status_code == 400


@pytest.mark.django_db
def test_public_category_list_only_returns_active_categories():
    PosterCategory.objects.create(slug='visible', name='Visible', is_active=True)
    PosterCategory.objects.create(slug='hidden', name='Hidden', is_active=False)

    response = APIClient().get('/api/v1/posters/categories/')

    assert response.status_code == 200
    slugs = [item['slug'] for item in response.json()['data']]
    assert 'visible' in slugs
    assert 'hidden' not in slugs


@pytest.mark.django_db
def test_admin_cannot_assign_inactive_or_missing_category(django_user_model):
    admin_user = django_user_model.objects.create_user(
        email='poster-inactive-category@example.com', password='pass12345', is_admin=True,
    )
    PosterCategory.objects.create(slug='inactive_category', name='Inactive', is_active=False)

    response = _client_for(admin_user).post(
        '/admin/api/posters/',
        {
            'title': 'Invalid Card', 'category': 'inactive_category',
            'image_url': 'https://cdn.varadhi.example.com/cards/invalid.jpg',
        },
        format='json',
    )

    assert response.status_code == 400
