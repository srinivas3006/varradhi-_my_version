from django.test import override_settings
from django.urls import reverse

import pytest

from apps.articles.models import Article, NewsVideo
from apps.categories.models import Category
from apps.polls.models import Poll, PollOption
from apps.posters.models import Poster
from apps.ugc.models import UserNewsSubmission


pytestmark = pytest.mark.django_db

PLAY_STORE_URL = (
    'https://play.google.com/store/apps/details?id=com.varadhi'
    '&referrer=utm_source%3Dshare%26utm_medium%3Ddeep_link'
)


@pytest.fixture()
def category():
    return Category.objects.create(name='General Share', slug='general-share')


@pytest.fixture()
def user(django_user_model):
    return django_user_model.objects.create_user(
        email='share@example.com',
        password='secret123',
        full_name='Share Tester',
    )


@override_settings(PUBLIC_SHARE_BASE_URL='https://vaaradhinews.com')
def test_article_share_page_serves_og_metadata(client, category, user):
    article = Article.objects.create(
        title='Telangana local story',
        slug='telangana-local-story',
        summary='A crisp public share summary.',
        content='Full article body',
        thumbnail_url='https://cdn.example.com/article.jpg',
        category=category,
        author=user,
        status=Article.StatusChoice.PUBLISHED,
    )

    response = client.get(reverse('share-article', kwargs={'slug': article.slug}))

    assert response.status_code == 200
    html = response.content.decode()
    assert 'property="og:title" content="Telangana local story"' in html
    assert 'property="og:url" content="https://vaaradhinews.com/article/telangana-local-story/"' in html
    assert 'property="og:image" content="https://cdn.example.com/article.jpg"' in html


def test_article_share_page_hides_unpublished_articles(client, category, user):
    article = Article.objects.create(
        title='Draft story',
        slug='draft-story',
        content='Draft body',
        category=category,
        author=user,
        status=Article.StatusChoice.DRAFT,
    )

    response = client.get(reverse('share-article', kwargs={'slug': article.slug}))

    assert response.status_code == 404


@override_settings(PUBLIC_SHARE_BASE_URL='https://vaaradhinews.com')
def test_public_share_pages_for_supported_content(client, user):
    poster = Poster.objects.create(
        title='Festival poster',
        category='festival',
        image_url='https://cdn.example.com/poster.jpg',
        is_active=True,
    )
    video = NewsVideo.objects.create(
        title='Uploaded short video',
        youtube_video_id='local-share-video',
        youtube_url='https://youtu.be/abcdefghijk',
        thumbnail_url='https://cdn.example.com/video.jpg',
        description='Video share description',
    )
    poll = Poll.objects.create(
        question='Which issue matters most?',
        option_a='Roads',
        option_b='Water',
        is_active=True,
    )
    PollOption.objects.create(poll=poll, label='Roads', sort_order=0)
    ugc = UserNewsSubmission.objects.create(
        user=user,
        mobile='9999999999',
        title='User reported news',
        description='Community report description',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385000',
        location_lon='78.486700',
        status=UserNewsSubmission.Status.APPROVED,
        mobile_verified=True,
    )

    checks = [
        ('share-poster', {'poster_id': poster.id}, 'Festival poster'),
        ('share-video', {'video_id': video.id}, 'Uploaded short video'),
        ('share-poll', {'poll_id': poll.id}, 'Which issue matters most?'),
        ('share-ugc', {'submission_id': ugc.id}, 'User reported news'),
    ]
    for route_name, kwargs, expected_title in checks:
        response = client.get(reverse(route_name, kwargs=kwargs))
        assert response.status_code == 200
        assert f'property="og:title" content="{expected_title}"' in response.content.decode()


def test_android_browsers_redirect_all_share_pages_to_play_store(client, category, user):
    article = Article.objects.create(
        title='Android article',
        slug='android-article',
        content='Article body',
        category=category,
        author=user,
        status=Article.StatusChoice.PUBLISHED,
    )
    poster = Poster.objects.create(
        title='Android poster',
        category='festival',
        image_url='https://cdn.example.com/poster.jpg',
        is_active=True,
    )
    video = NewsVideo.objects.create(
        title='Android video',
        youtube_video_id='androidvid1',
        youtube_url='https://youtu.be/androidvid1',
    )
    poll = Poll.objects.create(
        question='Android poll?',
        option_a='Yes',
        option_b='No',
        is_active=True,
    )
    ugc = UserNewsSubmission.objects.create(
        user=user,
        mobile='9999999999',
        title='Android UGC',
        description='Community report',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385000',
        location_lon='78.486700',
        status=UserNewsSubmission.Status.APPROVED,
        mobile_verified=True,
    )

    routes = [
        ('share-article', {'slug': article.slug}),
        ('share-poster', {'poster_id': poster.id}),
        ('share-video', {'video_id': video.id}),
        ('share-poll', {'poll_id': poll.id}),
        ('share-ugc', {'submission_id': ugc.id}),
    ]
    android_user_agent = 'Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 Chrome/140 Mobile'

    for route_name, kwargs in routes:
        response = client.get(
            reverse(route_name, kwargs=kwargs),
            HTTP_USER_AGENT=android_user_agent,
        )
        assert response.status_code == 302
        assert response['Location'] == PLAY_STORE_URL


@pytest.mark.parametrize(
    'user_agent',
    [
        'WhatsApp/2.26 Android',
        'facebookexternalhit/1.1 Android',
        'Twitterbot/1.0 Android',
        'TelegramBot Android',
        'Mozilla/5.0 (Linux; Android 15) Googlebot/2.1',
    ],
)
def test_android_preview_bots_keep_share_metadata(client, category, user, user_agent):
    article = Article.objects.create(
        title='Preview bot article',
        slug=f'preview-bot-{abs(hash(user_agent))}',
        content='Preview body',
        category=category,
        author=user,
        status=Article.StatusChoice.PUBLISHED,
    )

    response = client.get(
        reverse('share-article', kwargs={'slug': article.slug}),
        HTTP_USER_AGENT=user_agent,
    )

    assert response.status_code == 200
    assert 'property="og:title" content="Preview bot article"' in response.content.decode()


@override_settings(
    ANDROID_APP_PACKAGE_NAME='com.vaaradhi.news',
    ANDROID_SHA256_CERT_FINGERPRINTS=['AA:BB:CC'],
)
def test_assetlinks_json_uses_configured_android_identity(client):
    response = client.get(reverse('assetlinks-json'))

    assert response.status_code == 200
    assert response.json() == [
        {
            'relation': ['delegate_permission/common.handle_all_urls'],
            'target': {
                'namespace': 'android_app',
                'package_name': 'com.vaaradhi.news',
                'sha256_cert_fingerprints': ['AA:BB:CC'],
            },
        }
    ]


@override_settings(IOS_APP_TEAM_ID='ABCDE12345', IOS_APP_BUNDLE_ID='com.vaaradhi.news')
def test_apple_app_site_association_uses_configured_ios_identity(client):
    response = client.get(reverse('apple-app-site-association'))

    assert response.status_code == 200
    assert response.json()['applinks']['details'] == [
        {
            'appID': 'ABCDE12345.com.vaaradhi.news',
            'paths': ['/article/*', '/poster/*', '/video/*', '/poll/*', '/ugc/*'],
        }
    ]


@override_settings(PUBLIC_SHARE_BASE_URL='https://vaaradhinews.com')
def test_public_apis_return_main_domain_share_urls(client, category, user):
    article = Article.objects.create(
        title='Share URL article',
        slug='share-url-article',
        summary='Share URL summary.',
        content='Share URL body',
        category=category,
        author=user,
        status=Article.StatusChoice.PUBLISHED,
        published_at='2026-09-20T10:00:00+05:30',
    )
    poster = Poster.objects.create(
        title='Share URL poster',
        category='daily_quote',
        image_url='https://cdn.example.com/poster.jpg',
        is_active=True,
    )
    video = NewsVideo.objects.create(
        title='Share URL video',
        youtube_video_id='shareurlvid1',
        youtube_url='https://youtu.be/shareurlvid1',
        thumbnail_url='https://cdn.example.com/video.jpg',
    )

    article_response = client.get('/api/v1/articles/feed/?lang=en')
    poster_response = client.get('/api/v1/posters/')
    video_response = client.get('/api/v1/articles/video-feed/')

    article_item = next(item for item in article_response.json()['data'] if item['id'] == str(article.id))
    poster_item = next(item for item in poster_response.json()['data'] if item['id'] == str(poster.id))
    video_item = next(item for item in video_response.json()['data'] if item['id'] == str(video.id))

    assert article_item['share_url'] == 'https://vaaradhinews.com/article/share-url-article/'
    assert poster_item['share_url'] == f'https://vaaradhinews.com/poster/{poster.id}/'
    assert video_item['share_url'] == f'https://vaaradhinews.com/video/{video.id}/'
