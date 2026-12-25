import json
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from apps.articles.models import (
    Article,
    ArticleMedia,
    ArticleComment,
    ArticleCommentModerationLog,
    ArticleWorkflowLog,
    RecommendationStats,
    ReadingHistory,
    TTSCache,
    TTSMetrics,
)
from apps.categories.models import Category
from apps.locations.models import District, State, Subdistrict, Village


pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def disable_youtube_oembed_validation(settings):
    settings.YOUTUBE_OEMBED_VALIDATION_ENABLED = False


def _client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _payload(category):
    return {
        'title': 'Admin Created Local News',
        'summary': 'Short summary for the admin-created article.',
        'content': 'Full body for the admin-created article.',
        'thumbnail_url': 'https://cdn.varadhi.example.com/articles/admin-created.jpg',
        'category': str(category.id),
        'language': 'en',
        'status': Article.StatusChoice.PUBLISHED,
        'is_featured': True,
        'is_breaking': True,
        'state': 'Telangana',
        'district': 'Hyderabad',
        'city': 'Hyderabad',
        'village': 'Madhapur',
        'subdistrict': 'Serilingampally',
        'priority_score': 10,
        'location_tags': ['Telangana', 'Hyderabad'],
        'source_name': 'VARADHI Desk',
    }


def _tiny_png(name='thumb.png'):
    image = Image.new('RGB', (1, 1), color='red')
    buffer = BytesIO()
    image.save(buffer, format='PNG')
    buffer.seek(0)
    return SimpleUploadedFile(
        name,
        buffer.read(),
        content_type='image/png',
    )


def test_admin_can_create_article_from_admin_api(django_user_model):
    admin = django_user_model.objects.create_user(
        email='article-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='general', name='General')

    response = _client_for(admin).post('/admin/api/articles/', _payload(category), format='json')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['title'] == 'Admin Created Local News'
    assert data['author_email'] == admin.email
    assert data['status'] == Article.StatusChoice.PUBLISHED
    assert data['is_breaking'] is True
    assert data['is_featured'] is True
    assert data['state'] == 'Telangana'
    assert data['district'] == 'Hyderabad'
    assert data['city'] == 'Hyderabad'
    assert data['village'] == 'Madhapur'
    assert data['subdistrict'] == 'Serilingampally'

    article = Article.objects.get(id=data['id'])
    assert article.author == admin
    assert article.published_at is not None
    assert article.metadata['village'] == 'Madhapur'
    assert 'Madhapur' in article.location_tags


def test_admin_can_edit_and_delete_article_gallery_media(django_user_model):
    admin = django_user_model.objects.create_user(
        email='article-media-admin@example.com', password='pass12345', is_admin=True,
    )
    category = Category.objects.create(slug='gallery', name='Gallery')
    article = Article.objects.create(
        title='Gallery article', summary='Summary', content='Content', category=category,
        author=admin, language='en', status=Article.StatusChoice.DRAFT,
    )
    first = ArticleMedia.objects.create(
        article=article, media_type=Article.MediaType.IMAGE,
        url='https://cdn.example.com/first.jpg', is_primary=True,
    )
    second = ArticleMedia.objects.create(
        article=article, media_type=Article.MediaType.IMAGE,
        url='https://cdn.example.com/second.jpg', sort_order=1,
    )
    client = _client_for(admin)

    patched = client.patch(
        f'/admin/api/articles/{article.id}/media/{second.id}/',
        {'caption': 'Updated caption', 'is_primary': True},
        format='json',
    )
    assert patched.status_code == 200, patched.content
    first.refresh_from_db()
    second.refresh_from_db()
    assert second.caption == 'Updated caption' and second.is_primary
    assert first.is_primary is False

    deleted = client.delete(f'/admin/api/articles/{article.id}/media/{second.id}/')
    assert deleted.status_code == 200, deleted.content
    first.refresh_from_db()
    assert first.is_primary is True


def test_admin_created_published_article_is_visible_in_feed(django_user_model):
    admin = django_user_model.objects.create_user(
        email='article-feed-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='local', name='Local')

    create = _client_for(admin).post('/admin/api/articles/', _payload(category), format='json')
    assert create.status_code == 201, create.content

    feed = APIClient().get('/api/v1/articles/feed/', {
        'lang': 'en',
        'state': 'Telangana',
        'district': 'Hyderabad',
        'subdistrict': 'Serilingampally',
        'village': 'Madhapur',
    })

    assert feed.status_code == 200, feed.content
    titles = [item['title'] for item in feed.json()['data']]
    assert 'Admin Created Local News' in titles
    created_item = next(item for item in feed.json()['data'] if item['title'] == 'Admin Created Local News')
    assert created_item['village'] == 'Madhapur'
    assert created_item['subdistrict'] == 'Serilingampally'


def test_admin_can_create_article_with_thumbnail_upload(django_user_model):
    admin = django_user_model.objects.create_user(
        email='article-upload-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='uploads', name='Uploads')
    payload = _payload(category)
    payload.pop('thumbnail_url')
    payload['location_tags'] = json.dumps(payload['location_tags'])
    payload['thumbnail_upload'] = _tiny_png()

    response = _client_for(admin).post('/admin/api/articles/', payload, format='multipart')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['thumbnail_url']
    assert '/articles/thumbnails/' in data['thumbnail_url']


def test_thumbnail_upload_takes_priority_over_thumbnail_url(django_user_model):
    admin = django_user_model.objects.create_user(
        email='article-upload-priority-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='upload-priority', name='Upload Priority')
    payload = _payload(category)
    payload['thumbnail_url'] = 'https://cdn.example.com/old.jpg'
    payload['location_tags'] = json.dumps(payload['location_tags'])
    payload['thumbnail_upload'] = _tiny_png('priority.png')

    response = _client_for(admin).post('/admin/api/articles/', payload, format='multipart')

    assert response.status_code == 201, response.content
    assert response.json()['data']['thumbnail_url'] != 'https://cdn.example.com/old.jpg'


def test_non_admin_cannot_create_article_from_admin_api(django_user_model):
    user = django_user_model.objects.create_user(email='article-user@example.com', password='pass12345')
    category = Category.objects.create(slug='general', name='General')

    response = _client_for(user).post('/admin/api/articles/', _payload(category), format='json')

    assert response.status_code == 403


def _tiny_mp4(name='clip.mp4'):
    return SimpleUploadedFile(
        name,
        b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom',
        content_type='video/mp4',
    )


def test_admin_can_create_uploaded_video_from_admin_api(django_user_model):
    admin = django_user_model.objects.create_user(
        email='video-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    payload = {
        'title': 'Admin Uploaded Video',
        'description': 'Local uploaded video item.',
        'video_upload': _tiny_mp4(),
        'thumbnail_upload': _tiny_png('video-thumb.png'),
        'channel_name': 'VARADHI Desk',
        'language': 'te',
        'is_short': False,
        'state': 'Telangana',
        'district': 'Suryapet',
    }

    response = _client_for(admin).post('/admin/api/articles/videos/', payload, format='multipart')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['title'] == 'Admin Uploaded Video'
    assert data['youtube_video_id'].startswith('local-')
    assert data['video_url']
    assert data['youtube_url'] == data['video_url']
    assert data['thumbnail_url']
    assert data['is_short'] is False


def test_admin_video_create_accepts_state_coverage(django_user_model):
    admin = django_user_model.objects.create_user(
        email='state-video-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    payload = {
        'title': 'State Video',
        'youtube_url': 'https://www.youtube.com/watch?v=statevideo1',
        'channel_name': 'VARADHI Desk',
        'language': 'te',
        'coverage_level': 'STATE',
        'state': 'Telangana',
    }

    response = _client_for(admin).post('/admin/api/articles/videos/', payload, format='json')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['coverage_level'] == 'state'
    assert data['state'] == 'Telangana'


@pytest.mark.parametrize(
    ('coverage_level', 'payload', 'message'),
    [
        ('STATE', {}, 'STATE coverage requires state'),
        ('DISTRICT', {'state': 'Telangana'}, 'DISTRICT coverage requires state and district'),
        ('LOCAL', {'state': 'Telangana', 'district': 'Suryapet'}, 'LOCAL coverage requires a local location'),
    ],
)
def test_admin_video_coverage_validation_errors(django_user_model, coverage_level, payload, message):
    admin = django_user_model.objects.create_user(
        email=f'{coverage_level.lower()}-video-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    body = {
        'title': f'{coverage_level} Video',
        'youtube_url': 'https://www.youtube.com/watch?v=invalidcov1',
        'coverage_level': coverage_level,
    }
    body.update(payload)

    response = _client_for(admin).post('/admin/api/articles/videos/', body, format='json')

    assert response.status_code == 400
    assert message in str(response.json()['errors']['details'])


def test_admin_can_create_short_from_admin_api_and_public_shorts_feed_sees_it(django_user_model):
    admin = django_user_model.objects.create_user(
        email='short-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    payload = {
        'title': 'Admin Uploaded Short',
        'video_upload': _tiny_mp4('short.mp4'),
        'channel_name': 'VARADHI Desk',
        'language': 'te',
        'is_short': True,
        'duration_seconds': 45,
    }

    response = _client_for(admin).post('/admin/api/articles/videos/', payload, format='multipart')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['is_short'] is True

    public_response = APIClient().get('/api/v1/articles/shorts-feed/')
    assert public_response.status_code == 200, public_response.content
    ids = {item['id'] for item in public_response.json()['data']}
    assert data['id'] in ids


def test_non_admin_cannot_create_video_from_admin_api(django_user_model):
    user = django_user_model.objects.create_user(email='video-user@example.com', password='pass12345')

    response = _client_for(user).post('/admin/api/articles/videos/', {
        'title': 'Blocked Video',
        'youtube_url': 'https://www.youtube.com/watch?v=abcdefghijk',
    }, format='json')

    assert response.status_code == 403


def _location_hierarchy(prefix='Suryapet'):
    state = State.objects.create(name_en='Telangana', slug=f'telangana-{prefix.lower()}')
    district = District.objects.create(state=state, name_en='Suryapet', slug=f'suryapet-{prefix.lower()}')
    subdistrict = Subdistrict.objects.create(district=district, name_en='Mothey', slug=f'mothey-{prefix.lower()}')
    village = Village.objects.create(subdistrict=subdistrict, name_en='Kesaram', slug=f'kesaram-{prefix.lower()}')
    return state, district, subdistrict, village


def test_admin_can_create_article_with_canonical_village_and_legacy_payload_stays_same(django_user_model):
    admin = django_user_model.objects.create_user(
        email='canonical-article-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='canonical-local', name='Canonical Local')
    _state, _district, _subdistrict, village = _location_hierarchy('create')
    payload = _payload(category)
    payload.update({
        'title': 'Kesaram canonical update',
        'state': '',
        'district': '',
        'city': '',
        'village': '',
        'subdistrict': '',
        'location_tags': [],
        'canonical_village': str(village.id),
    })

    response = _client_for(admin).post('/admin/api/articles/', payload, format='json')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['state'] == 'Telangana'
    assert data['district'] == 'Suryapet'
    assert data['village'] == 'Kesaram'
    assert data['subdistrict'] == 'Mothey'

    article = Article.objects.get(id=data['id'])
    assert article.canonical_village == village
    assert article.canonical_state_id is None
    assert article.canonical_district_id is None
    assert article.canonical_subdistrict_id is None
    assert article.state == 'Telangana'
    assert article.district == 'Suryapet'
    assert article.metadata['village'] == 'Kesaram'
    assert article.metadata['subdistrict'] == 'Mothey'
    assert article.is_regional is True
    assert {'Telangana', 'Suryapet', 'Mothey', 'Kesaram'}.issubset(set(article.location_tags))

    feed = APIClient().get('/api/v1/articles/feed/', {
        'scope': 'local',
        'state': 'Telangana',
        'district': 'Suryapet',
        'village': 'Kesaram',
    })
    assert feed.status_code == 200, feed.content
    assert any(item['id'] == str(article.id) for item in feed.json()['data'])

    search = APIClient().get('/api/v1/search/', {'q': 'Kesaram', 'lang': 'en'})
    assert search.status_code == 200, search.content
    assert any(item['id'] == str(article.id) for item in search.json()['data']['results'])


def test_admin_article_rejects_invalid_canonical_hierarchy(django_user_model):
    admin = django_user_model.objects.create_user(
        email='invalid-canonical-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='invalid-canonical', name='Invalid Canonical')
    wrong_state = State.objects.create(name_en='Andhra Pradesh', slug='andhra-invalid-canonical')
    _state, _district, _subdistrict, village = _location_hierarchy('invalid')
    payload = _payload(category)
    payload.update({
        'canonical_state': str(wrong_state.id),
        'canonical_village': str(village.id),
    })

    response = _client_for(admin).post('/admin/api/articles/', payload, format='json')

    assert response.status_code == 400
    assert 'canonical_state' in response.json()['errors']['details']


def test_admin_patch_canonical_location_overrides_stale_legacy_location(django_user_model):
    admin = django_user_model.objects.create_user(
        email='patch-canonical-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='patch-canonical', name='Patch Canonical')
    _state, _district, _subdistrict, village = _location_hierarchy('patch')
    create = _client_for(admin).post('/admin/api/articles/', _payload(category), format='json')
    assert create.status_code == 201, create.content
    article_id = create.json()['data']['id']

    response = _client_for(admin).patch(
        f'/admin/api/articles/{article_id}/',
        {
            'state': 'Legacy State',
            'district': 'Legacy District',
            'village': 'Legacy Village',
            'subdistrict': 'Legacy Mandal',
            'canonical_village': str(village.id),
        },
        format='json',
    )

    assert response.status_code == 200, response.content
    article = Article.objects.get(id=article_id)
    assert article.canonical_village == village
    assert article.state == 'Telangana'
    assert article.district == 'Suryapet'
    assert article.metadata['village'] == 'Kesaram'
    assert article.metadata['subdistrict'] == 'Mothey'
    assert 'Legacy Village' not in article.location_tags


def test_admin_can_permanently_delete_article_from_admin_api(django_user_model):
    admin = django_user_model.objects.create_user(
        email='delete-article-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='delete-article', name='Delete Article')
    create = _client_for(admin).post('/admin/api/articles/', _payload(category), format='json')
    assert create.status_code == 201, create.content
    article_id = create.json()['data']['id']
    client = _client_for(admin)

    response = client.delete(f'/admin/api/articles/{article_id}/')

    assert response.status_code == 204, response.content
    assert not Article.objects.filter(id=article_id).exists()
    assert not Article.all_objects.filter(id=article_id).exists()
    assert client.get(f'/admin/api/articles/{article_id}/').status_code == 404
    listed = client.get('/admin/api/articles/')
    assert listed.status_code == 200, listed.content
    listed_data = listed.json()['data']
    listed_items = listed_data.get('results', listed_data) if isinstance(listed_data, dict) else listed_data
    assert all(item['id'] != article_id for item in listed_items)


def test_admin_can_manage_live_news(admin_user):
    client = _client_for(admin_user)
    payload = {
        'title': 'VARADHI Live',
        'youtube_url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
        'thumbnail_url': 'https://cdn.example.com/live.jpg',
        'channel_name': 'VARADHI',
        'is_active': True,
        'autoplay': False,
        'sort_order': 1,
    }

    create = client.post('/admin/api/articles/live-news/', payload, format='json')
    assert create.status_code == 201, create.content
    created_data = create.json()['data']
    live_id = created_data['id']
    assert created_data['youtube_video_id'] == 'dQw4w9WgXcQ'

    listed = client.get('/admin/api/articles/live-news/?is_active=true')
    assert listed.status_code == 200, listed.content
    assert listed.json()['data'][0]['title'] == 'VARADHI Live'

    patch = client.patch(f'/admin/api/articles/live-news/{live_id}/', {'autoplay': True}, format='json')
    assert patch.status_code == 200, patch.content
    assert patch.json()['data']['autoplay'] is True

    delete = client.delete(f'/admin/api/articles/live-news/{live_id}/')
    assert delete.status_code == 204, delete.content


def test_admin_live_news_duplicate_youtube_url_returns_400(admin_user):
    client = _client_for(admin_user)
    payload = {
        'title': 'VARADHI Live',
        'youtube_url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
        'thumbnail_url': 'https://cdn.example.com/live.jpg',
        'channel_name': 'VARADHI',
    }

    first = client.post('/admin/api/articles/live-news/', payload, format='json')
    assert first.status_code == 201, first.content

    duplicate = client.post(
        '/admin/api/articles/live-news/',
        {**payload, 'title': 'VARADHI Live Duplicate'},
        format='json',
    )

    assert duplicate.status_code == 400, duplicate.content
    assert 'already exists' in str(duplicate.json()['errors']['details']).lower()


def test_admin_live_news_invalid_youtube_url_returns_400(admin_user):
    client = _client_for(admin_user)
    payload = {
        'title': 'Invalid Live',
        'youtube_url': 'https://www.youtube.com/channel/UC1234567890',
        'channel_name': 'VARADHI',
    }

    response = client.post('/admin/api/articles/live-news/', payload, format='json')

    assert response.status_code == 400, response.content
    assert 'valid video id' in str(response.json()['errors']['details']).lower()


def test_admin_live_news_private_youtube_url_returns_400(admin_user, settings, monkeypatch):
    settings.YOUTUBE_OEMBED_VALIDATION_ENABLED = True

    class Response:
        status_code = 404

    monkeypatch.setattr(
        'apps.articles.services.youtube_validation_service.requests.get',
        lambda *args, **kwargs: Response(),
    )
    payload = {
        'title': 'Private Live',
        'youtube_url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
        'channel_name': 'VARADHI',
    }

    response = _client_for(admin_user).post('/admin/api/articles/live-news/', payload, format='json')

    assert response.status_code == 400, response.content
    assert 'private' in str(response.json()['errors']['details']).lower()


def test_admin_video_private_youtube_url_returns_400(django_user_model, settings, monkeypatch):
    settings.YOUTUBE_OEMBED_VALIDATION_ENABLED = True

    class Response:
        status_code = 403

    monkeypatch.setattr(
        'apps.articles.services.youtube_validation_service.requests.get',
        lambda *args, **kwargs: Response(),
    )
    admin = django_user_model.objects.create_user(
        email='private-video-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    payload = {
        'title': 'Private Video',
        'youtube_url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
        'channel_name': 'VARADHI',
        'language': 'te',
    }

    response = _client_for(admin).post('/admin/api/articles/videos/', payload, format='json')

    assert response.status_code == 400, response.content
    assert 'private' in str(response.json()['errors']['details']).lower()


def test_admin_article_private_youtube_video_url_returns_400(django_user_model, settings, monkeypatch):
    settings.YOUTUBE_OEMBED_VALIDATION_ENABLED = True

    class Response:
        status_code = 401

    monkeypatch.setattr(
        'apps.articles.services.youtube_validation_service.requests.get',
        lambda *args, **kwargs: Response(),
    )
    admin = django_user_model.objects.create_user(
        email='private-article-video-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='private-article-video', name='Private Article Video')
    payload = _payload(category)
    payload.update({
        'title': 'Private YouTube Article',
        'media_type': Article.MediaType.VIDEO,
        'video_url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
    })

    response = _client_for(admin).post('/admin/api/articles/', payload, format='json')

    assert response.status_code == 400, response.content
    assert 'private' in str(response.json()['errors']['details']).lower()



def test_admin_can_create_article_video_card_with_url(django_user_model):
    admin = django_user_model.objects.create_user(
        email='article-video-url-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='article-video-url', name='Article Video URL')
    payload = _payload(category)
    payload.update({
        'title': 'Admin Created Video Article',
        'media_type': Article.MediaType.VIDEO,
        'video_url': 'https://cdn.varadhi.example.com/articles/videos/local-update.mp4',
        'video_duration_seconds': 90,
    })

    response = _client_for(admin).post('/admin/api/articles/', payload, format='json')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['media_type'] == Article.MediaType.VIDEO
    assert data['video_url'] == payload['video_url']
    assert data['video_duration_seconds'] == 90

    feed = APIClient().get('/api/v1/articles/feed/', {
        'lang': 'en',
        'state': 'Telangana',
        'district': 'Hyderabad',
        'subdistrict': 'Serilingampally',
        'village': 'Madhapur',
    })
    assert feed.status_code == 200, feed.content
    item = next(row for row in feed.json()['data'] if row['id'] == data['id'])
    assert item['media_type'] == Article.MediaType.VIDEO
    assert item['video_url'] == payload['video_url']
    assert item['video_duration_seconds'] == 90


def test_admin_can_create_article_video_card_with_upload(django_user_model):
    admin = django_user_model.objects.create_user(
        email='article-video-upload-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='article-video-upload', name='Article Video Upload')
    payload = _payload(category)
    payload.pop('thumbnail_url')
    payload['location_tags'] = json.dumps(payload['location_tags'])
    payload['media_type'] = Article.MediaType.VIDEO
    payload['video_duration_seconds'] = 60
    payload['video_upload'] = _tiny_mp4('article-card.mp4')
    payload['thumbnail_upload'] = _tiny_png('article-video-thumb.png')

    response = _client_for(admin).post('/admin/api/articles/', payload, format='multipart')

    assert response.status_code == 201, response.content
    data = response.json()['data']
    assert data['media_type'] == Article.MediaType.VIDEO
    assert data['video_url']
    assert '/articles/videos/' in data['video_url']
    assert data['thumbnail_url']
    assert '/articles/thumbnails/' in data['thumbnail_url']


def test_admin_article_video_requires_url_or_upload(django_user_model):
    admin = django_user_model.objects.create_user(
        email='article-video-required-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='article-video-required', name='Article Video Required')
    payload = _payload(category)
    payload['media_type'] = Article.MediaType.VIDEO

    response = _client_for(admin).post('/admin/api/articles/', payload, format='json')

    assert response.status_code == 400
    assert 'video_url' in response.json()['errors']['details']


def test_admin_article_video_duration_limited(django_user_model, settings):
    settings.ARTICLE_VIDEO_MAX_DURATION_SECONDS = 120
    admin = django_user_model.objects.create_user(
        email='article-video-duration-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='article-video-duration', name='Article Video Duration')
    payload = _payload(category)
    payload.update({
        'media_type': Article.MediaType.VIDEO,
        'video_url': 'https://cdn.varadhi.example.com/articles/videos/too-long.mp4',
        'video_duration_seconds': 121,
    })

    response = _client_for(admin).post('/admin/api/articles/', payload, format='json')

    assert response.status_code == 400
    assert 'video_duration_seconds' in response.json()['errors']['details']


def test_admin_can_list_article_workflow_logs(django_user_model):
    admin = django_user_model.objects.create_user(
        email='workflow-log-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='workflow-log', name='Workflow Log')
    article = Article.objects.create(
        title='Workflow Article',
        slug='workflow-article',
        summary='Summary',
        content='Body',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
    )
    log = ArticleWorkflowLog.objects.create(
        article=article,
        actor=admin,
        action=ArticleWorkflowLog.Action.PUBLISH,
        old_status=Article.StatusChoice.APPROVED,
        new_status=Article.StatusChoice.PUBLISHED,
        notes='Published for test',
    )

    response = _client_for(admin).get(f'/admin/api/articles/workflow-logs/?article={article.id}&action=publish')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data[0]['id'] == str(log.id)
    assert data[0]['article_id'] == str(article.id)
    assert data[0]['actor_email'] == admin.email


def test_admin_can_list_reading_history(django_user_model):
    admin = django_user_model.objects.create_user(
        email='reading-history-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    reader = django_user_model.objects.create_user(
        email='reading-history-user@example.com',
        password='pass12345',
    )
    category = Category.objects.create(slug='reading-history', name='Reading History')
    article = Article.objects.create(
        title='Reading Article',
        slug='reading-article',
        summary='Summary',
        content='Body',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
    )
    event = ReadingHistory.objects.create(user=reader, article=article)

    response = _client_for(admin).get(f'/admin/api/articles/reading-history/?user={reader.id}&article={article.id}')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data[0]['id'] == str(event.id)
    assert data[0]['user_email'] == reader.email
    assert data[0]['article_slug'] == article.slug


def test_article_diagnostic_admin_endpoints_require_admin(django_user_model):
    user = django_user_model.objects.create_user(
        email='article-diagnostic-user@example.com',
        password='pass12345',
    )
    assert APIClient().get('/admin/api/articles/workflow-logs/').status_code in {401, 403}
    client = _client_for(user)
    assert client.get('/admin/api/articles/workflow-logs/').status_code == 403
    assert client.get('/admin/api/articles/reading-history/').status_code == 403


def test_admin_can_list_and_retrieve_comment_moderation_logs(django_user_model):
    admin = django_user_model.objects.create_user(
        email='comment-log-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    author = django_user_model.objects.create_user(email='comment-log-author@example.com', password='pass12345')
    category = Category.objects.create(slug='comment-log', name='Comment Log')
    article = Article.objects.create(
        title='Comment Log Article',
        slug='comment-log-article',
        summary='Summary',
        content='Body',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
    )
    comment = ArticleComment.objects.create(article=article, author=author, content='Needs review')
    log = ArticleCommentModerationLog.objects.create(
        comment=comment,
        from_status=ArticleComment.Status.PENDING,
        to_status=ArticleComment.Status.PUBLISHED,
        actor=admin,
        source=ArticleCommentModerationLog.Source.MODERATOR,
        reason='Approved',
    )
    client = _client_for(admin)

    listed = client.get(
        f'/admin/api/articles/comments/moderation-logs/?comment={comment.id}&article={article.id}&source=moderator'
    )
    detail = client.get(f'/admin/api/articles/comments/moderation-logs/{log.id}/')

    assert listed.status_code == 200, listed.content
    data = listed.json()['data']
    assert data[0]['id'] == str(log.id)
    assert data[0]['article_id'] == str(article.id)
    assert data[0]['actor_email'] == admin.email
    assert detail.status_code == 200, detail.content
    assert detail.json()['data']['comment_preview'] == 'Needs review'


def test_admin_can_list_and_retrieve_tts_cache_and_metrics(django_user_model):
    admin = django_user_model.objects.create_user(
        email='tts-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    cache_row = TTSCache.objects.create(
        content_hash='a' * 64,
        content_type='article',
        status='success',
        attempts=1,
    )
    metric = TTSMetrics.objects.create(
        date=timezone.localdate(),
        generated=3,
        cache_hits=2,
        cache_misses=1,
        failures=0,
    )
    client = _client_for(admin)

    cache_list = client.get('/admin/api/articles/tts-cache/?status=success&content_type=article')
    cache_detail = client.get(f'/admin/api/articles/tts-cache/{cache_row.id}/')
    metric_list = client.get(f'/admin/api/articles/tts-metrics/?date_from={metric.date}&date_to={metric.date}')
    metric_detail = client.get(f'/admin/api/articles/tts-metrics/{metric.id}/')

    assert cache_list.status_code == 200, cache_list.content
    assert cache_list.json()['data'][0]['id'] == str(cache_row.id)
    assert cache_list.json()['data'][0]['file_url'] == ''
    assert cache_detail.status_code == 200, cache_detail.content
    assert cache_detail.json()['data']['content_hash'] == cache_row.content_hash
    assert metric_list.status_code == 200, metric_list.content
    assert metric_list.json()['data'][0]['id'] == metric.id
    assert metric_detail.status_code == 200, metric_detail.content
    assert metric_detail.json()['data']['generated'] == 3


def test_admin_can_list_and_retrieve_recommendation_stats(django_user_model):
    admin = django_user_model.objects.create_user(
        email='recommendation-stats-admin@example.com',
        password='pass12345',
        is_admin=True,
    )
    category = Category.objects.create(slug='recommendation-stats', name='Recommendation Stats')
    article = Article.objects.create(
        title='Recommended Article',
        slug='recommended-article',
        summary='Summary',
        content='Body',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
    )
    stat = RecommendationStats.objects.create(
        date=timezone.localdate(),
        article=article,
        impressions=10,
        clicks=2,
        dwell_seconds=30,
    )
    client = _client_for(admin)

    listed = client.get(f'/admin/api/articles/recommendation-stats/?article={article.id}')
    detail = client.get(f'/admin/api/articles/recommendation-stats/{stat.id}/')

    assert listed.status_code == 200, listed.content
    assert listed.json()['data'][0]['id'] == stat.id
    assert listed.json()['data'][0]['article_id'] == str(article.id)
    assert listed.json()['data'][0]['ctr'] == 0.2
    assert detail.status_code == 200, detail.content
    assert detail.json()['data']['average_dwell_seconds'] == 15.0


def test_extra_article_diagnostic_admin_endpoints_require_admin(django_user_model):
    user = django_user_model.objects.create_user(
        email='extra-article-diagnostic-user@example.com',
        password='pass12345',
    )
    guest = APIClient()
    assert guest.get('/admin/api/articles/comments/moderation-logs/').status_code in {401, 403}
    assert guest.get('/admin/api/articles/tts-cache/').status_code in {401, 403}
    assert guest.get('/admin/api/articles/tts-metrics/').status_code in {401, 403}
    assert guest.get('/admin/api/articles/recommendation-stats/').status_code in {401, 403}

    client = _client_for(user)
    assert client.get('/admin/api/articles/comments/moderation-logs/').status_code == 403
    assert client.get('/admin/api/articles/tts-cache/').status_code == 403
    assert client.get('/admin/api/articles/tts-metrics/').status_code == 403
    assert client.get('/admin/api/articles/recommendation-stats/').status_code == 403


def test_missing_extra_article_diagnostic_admin_rows_return_404(admin_user):
    client = _client_for(admin_user)

    missing_log = client.get('/admin/api/articles/comments/moderation-logs/00000000-0000-0000-0000-000000000000/')
    missing_tts = client.get('/admin/api/articles/tts-cache/00000000-0000-0000-0000-000000000000/')
    missing_metric = client.get('/admin/api/articles/tts-metrics/999999/')
    missing_stat = client.get('/admin/api/articles/recommendation-stats/999999/')

    assert missing_log.status_code == 404
    assert missing_tts.status_code == 404
    assert missing_metric.status_code == 404
    assert missing_stat.status_code == 404
    assert missing_log.json()['errors']['code'] == 404
