import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.analytics.models import AnalyticsEvent
from apps.articles.models import Article, ArticleReaction
from apps.articles.services.reaction_service import ArticleReactionService
from apps.categories.models import Category

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clear_cache(settings):
    settings.CELERY_TASK_ALWAYS_EAGER = True
    cache.clear()


@pytest.fixture
def category():
    return Category.objects.create(name='Reaction Category', slug='reaction-category', is_active=True)


@pytest.fixture
def article(category):
    return Article.objects.create(
        title='Reaction Story',
        slug='reaction-story',
        summary='Reaction summary',
        content='Reaction content',
        category=category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
    )


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(email='reaction-user@example.com', password='StrongPass123!')


def _auth_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def admin_user(django_user_model):
    return django_user_model.objects.create_user(
        email='reaction-admin@example.com',
        password='StrongPass123!',
        is_admin=True,
        is_staff=True,
    )


def _put(client, article, reaction_type='like', **headers):
    return client.put(
        f'/api/v1/articles/{article.id}/reaction/',
        {'reaction_type': reaction_type},
        format='json',
        **headers,
    )


def _delete(client, article, **headers):
    return client.delete(f'/api/v1/articles/{article.id}/reaction/', **headers)


def test_database_rejects_missing_actor(article):
    with pytest.raises(IntegrityError):
        ArticleReaction.objects.create(article=article, reaction_type=ArticleReaction.ReactionType.LIKE)


def test_database_rejects_both_actor_types(article, user):
    with pytest.raises(IntegrityError):
        ArticleReaction.objects.create(
            article=article,
            user=user,
            guest_actor_hash='abc',
            reaction_type=ArticleReaction.ReactionType.LIKE,
        )


def test_database_rejects_duplicate_user_reaction(article, user):
    ArticleReaction.objects.create(article=article, user=user, reaction_type=ArticleReaction.ReactionType.LIKE)
    with pytest.raises(IntegrityError):
        ArticleReaction.objects.create(article=article, user=user, reaction_type=ArticleReaction.ReactionType.DISLIKE)


def test_database_rejects_duplicate_guest_reaction(article):
    guest_hash = ArticleReactionService.hash_guest_actor('device-a')
    ArticleReaction.objects.create(article=article, guest_actor_hash=guest_hash, reaction_type=ArticleReaction.ReactionType.LIKE)
    with pytest.raises(IntegrityError):
        ArticleReaction.objects.create(article=article, guest_actor_hash=guest_hash, reaction_type=ArticleReaction.ReactionType.DISLIKE)


def test_same_user_can_react_to_different_articles(article, category, user):
    other = Article.objects.create(
        title='Other Reaction Story', slug='other-reaction-story', content='x', category=category,
        status=Article.StatusChoice.PUBLISHED, published_at=timezone.now(), language='en'
    )
    ArticleReaction.objects.create(article=article, user=user, reaction_type=ArticleReaction.ReactionType.LIKE)
    ArticleReaction.objects.create(article=other, user=user, reaction_type=ArticleReaction.ReactionType.DISLIKE)
    assert ArticleReaction.objects.filter(user=user).count() == 2


def test_different_actors_can_react_to_same_article(article, user, django_user_model):
    other = django_user_model.objects.create_user(email='reaction-other@example.com', password='StrongPass123!')
    ArticleReaction.objects.create(article=article, user=user, reaction_type=ArticleReaction.ReactionType.LIKE)
    ArticleReaction.objects.create(article=article, user=other, reaction_type=ArticleReaction.ReactionType.DISLIKE)
    ArticleReaction.objects.create(
        article=article,
        guest_actor_hash=ArticleReactionService.hash_guest_actor('device-b'),
        reaction_type=ArticleReaction.ReactionType.LIKE,
    )
    assert ArticleReaction.objects.filter(article=article).count() == 3


def test_admin_can_list_reactions_with_filters_and_pagination(article, user, admin_user, django_user_model):
    other = django_user_model.objects.create_user(email='reaction-filter-other@example.com', password='StrongPass123!')
    first = ArticleReaction.objects.create(article=article, user=user, reaction_type=ArticleReaction.ReactionType.LIKE)
    ArticleReaction.objects.create(article=article, user=other, reaction_type=ArticleReaction.ReactionType.DISLIKE)
    client = _auth_client(admin_user)

    listed = client.get('/admin/api/articles/reactions/', {'article': str(article.id), 'reaction_type': 'like', 'page_size': 1})

    assert listed.status_code == 200, listed.content
    payload = listed.json()
    assert payload['data'][0]['id'] == str(first.id)
    assert payload['data'][0]['article_id'] == str(article.id)
    assert payload['data'][0]['article_title'] == article.title
    assert payload['data'][0]['user_id'] == str(user.id)
    assert payload['data'][0]['user_email'] == user.email
    assert payload['data'][0]['actor_type'] == 'user'
    assert payload['data'][0]['reaction_type'] == 'like'
    assert payload['meta']['next'] is None


def test_admin_reaction_pagination_returns_next(article, user, admin_user, django_user_model):
    other = django_user_model.objects.create_user(email='reaction-page-other@example.com', password='StrongPass123!')
    ArticleReaction.objects.create(article=article, user=user, reaction_type=ArticleReaction.ReactionType.LIKE)
    ArticleReaction.objects.create(article=article, user=other, reaction_type=ArticleReaction.ReactionType.DISLIKE)
    client = _auth_client(admin_user)

    response = client.get('/admin/api/articles/reactions/', {'page_size': 1})

    assert response.status_code == 200, response.content
    assert len(response.json()['data']) == 1
    assert response.json()['meta']['next']


def test_admin_can_retrieve_reaction(article, user, admin_user):
    reaction = ArticleReaction.objects.create(article=article, user=user, reaction_type=ArticleReaction.ReactionType.LIKE)
    client = _auth_client(admin_user)

    response = client.get(f'/admin/api/articles/reactions/{reaction.id}/')

    assert response.status_code == 200, response.content
    assert response.json()['data']['id'] == str(reaction.id)


def test_reaction_admin_endpoints_require_admin(article, user, django_user_model):
    reaction = ArticleReaction.objects.create(article=article, user=user, reaction_type=ArticleReaction.ReactionType.LIKE)
    normal_user = django_user_model.objects.create_user(email='reaction-normal@example.com', password='StrongPass123!')
    normal_client = _auth_client(normal_user)
    anonymous = APIClient()

    assert normal_client.get('/admin/api/articles/reactions/').status_code in {401, 403}
    assert anonymous.get('/admin/api/articles/reactions/').status_code in {401, 403}
    assert normal_client.get(f'/admin/api/articles/reactions/{reaction.id}/').status_code in {401, 403}
    assert anonymous.get(f'/admin/api/articles/reactions/{reaction.id}/').status_code in {401, 403}


def test_admin_reaction_detail_missing_returns_404_envelope(admin_user):
    client = _auth_client(admin_user)

    response = client.get('/admin/api/articles/reactions/00000000-0000-0000-0000-000000000000/')

    assert response.status_code == 404
    assert response.json()['data'] is None
    assert response.json()['errors']['code'] == 404


def test_admin_can_delete_reaction_and_counts_stay_correct(article, user, admin_user):
    user_client = _auth_client(user)
    admin_client = _auth_client(admin_user)
    created = _put(user_client, article, 'like')
    assert created.status_code == 200
    reaction = ArticleReaction.objects.get(article=article, user=user)
    article.refresh_from_db()
    assert article.like_count == 1

    deleted = admin_client.delete(f'/admin/api/articles/reactions/{reaction.id}/')

    assert deleted.status_code == 204, deleted.content
    assert not ArticleReaction.objects.filter(id=reaction.id).exists()
    article.refresh_from_db()
    assert article.like_count == 0
    assert article.dislike_count == 0


def test_public_reaction_behavior_unchanged_after_admin_api_addition(article, user):
    client = _auth_client(user)

    response = _put(client, article, 'dislike')

    assert response.status_code == 200
    assert response.json()['data']['my_reaction'] == 'dislike'
    article.refresh_from_db()
    assert article.dislike_count == 1


def test_authenticated_reaction_state_machine_and_counters(article, user):
    client = _auth_client(user)

    first = _put(client, article, 'like')
    assert first.status_code == 200
    assert first.json()['data']['my_reaction'] == 'like'
    assert first.json()['data']['like_count'] == 1
    assert first.json()['data']['dislike_count'] == 0

    repeated = _put(client, article, 'like')
    assert repeated.status_code == 200
    assert repeated.json()['data']['like_count'] == 1

    switched = _put(client, article, 'dislike')
    assert switched.status_code == 200
    assert switched.json()['data']['my_reaction'] == 'dislike'
    assert switched.json()['data']['like_count'] == 0
    assert switched.json()['data']['dislike_count'] == 1

    repeated_dislike = _put(client, article, 'dislike')
    assert repeated_dislike.json()['data']['dislike_count'] == 1

    back_to_like = _put(client, article, 'like')
    assert back_to_like.json()['data']['like_count'] == 1
    assert back_to_like.json()['data']['dislike_count'] == 0

    removed = _delete(client, article)
    assert removed.status_code == 200
    assert removed.json()['data']['my_reaction'] is None
    assert removed.json()['data']['like_count'] == 0
    assert removed.json()['data']['dislike_count'] == 0

    repeated_delete = _delete(client, article)
    assert repeated_delete.status_code == 200
    assert repeated_delete.json()['data']['like_count'] == 0
    assert Article.objects.get(id=article.id).like_count == 0


def test_delete_dislike_decrements_dislike(article, user):
    client = _auth_client(user)
    _put(client, article, 'dislike')
    response = _delete(client, article)
    assert response.json()['data']['dislike_count'] == 0


def test_guest_reaction_requires_and_hashes_x_device_id(article):
    missing = _put(APIClient(), article, 'like')
    assert missing.status_code == 400
    assert 'device_id' in missing.json()['errors']['details']

    client = APIClient()
    response = _put(client, article, 'like', HTTP_X_DEVICE_ID='APK-Device-1')
    assert response.status_code == 200
    reaction = ArticleReaction.objects.get(article=article)
    assert reaction.guest_actor_hash
    assert reaction.guest_actor_hash != 'APK-Device-1'
    assert reaction.guest_actor_hash == ArticleReactionService.hash_guest_actor('apk-device-1')


def test_guest_identity_is_deterministic_and_independent(article):
    client = APIClient()
    _put(client, article, 'like', HTTP_X_DEVICE_ID='device-a')
    repeated = _put(client, article, 'like', HTTP_X_DEVICE_ID='device-a')
    assert repeated.json()['data']['like_count'] == 1
    second = _put(client, article, 'like', HTTP_X_DEVICE_ID='device-b')
    assert second.json()['data']['like_count'] == 2
    assert ArticleReaction.objects.filter(article=article).count() == 2


def test_authenticated_user_ignores_guest_header(article, user):
    client = _auth_client(user)
    response = _put(client, article, 'like', HTTP_X_DEVICE_ID='guest-device')
    assert response.status_code == 200
    reaction = ArticleReaction.objects.get(article=article)
    assert reaction.user == user
    assert reaction.guest_actor_hash == ''


def test_invalid_and_inaccessible_articles(article, category, user):
    client = _auth_client(user)
    invalid = _put(client, article, 'wow')
    assert invalid.status_code == 400

    draft = Article.objects.create(
        title='Draft Story', slug='draft-reaction-story', content='x', category=category,
        status=Article.StatusChoice.DRAFT, language='en'
    )
    response = _put(client, draft, 'like')
    assert response.status_code == 404


def test_feed_and_detail_return_counts_and_my_reaction(article, user):
    client = _auth_client(user)
    _put(client, article, 'like')

    feed = client.get('/api/v1/articles/feed/', {'lang': 'en'})
    assert feed.status_code == 200
    item = feed.json()['data'][0]
    assert item['like_count'] == 1
    assert item['dislike_count'] == 0
    assert item['my_reaction'] == 'like'

    detail = client.get(f'/api/v1/articles/{article.slug}/')
    assert detail.status_code == 200
    assert detail.json()['data']['my_reaction'] == 'like'


def test_guest_feed_my_reaction_and_no_cross_actor_cache_leak(article):
    anonymous = APIClient().get('/api/v1/articles/feed/', {'lang': 'en'})
    assert anonymous.status_code == 200
    assert anonymous.json()['data'][0]['my_reaction'] is None

    device_a = APIClient()
    _put(device_a, article, 'like', HTTP_X_DEVICE_ID='device-a')
    feed_a = device_a.get('/api/v1/articles/feed/', {'lang': 'en'}, HTTP_X_DEVICE_ID='device-a')
    assert feed_a.json()['data'][0]['my_reaction'] == 'like'

    feed_b = APIClient().get('/api/v1/articles/feed/', {'lang': 'en'}, HTTP_X_DEVICE_ID='device-b')
    assert feed_b.json()['data'][0]['my_reaction'] is None
    assert feed_b.json()['data'][0]['like_count'] == 1


def test_feed_reaction_lookup_query_count_is_bounded(category):
    for idx in range(25):
        Article.objects.create(
            title=f'Bounded Reaction {idx}', slug=f'bounded-reaction-{idx}', content='x', category=category,
            status=Article.StatusChoice.PUBLISHED, published_at=timezone.now(), language='en'
        )
    client = APIClient()
    cache.clear()
    with CaptureQueriesContext(connection) as small:
        response_small = client.get('/api/v1/articles/feed/', {'lang': 'en', 'page_size': 5}, HTTP_X_DEVICE_ID='bounded-device')
    cache.clear()
    with CaptureQueriesContext(connection) as large:
        response_large = client.get('/api/v1/articles/feed/', {'lang': 'en', 'page_size': 20}, HTTP_X_DEVICE_ID='bounded-device')
    assert response_small.status_code == 200
    assert response_large.status_code == 200
    assert len(large) <= len(small) + 2


def test_analytics_emitted_after_successful_mutation_and_not_failed(article, user, monkeypatch, django_capture_on_commit_callbacks):
    calls = []

    def fake_enqueue(*, data, user=None):
        calls.append((data, user))

    monkeypatch.setattr('apps.articles.services.reaction_service.AnalyticsEventService.enqueue_event', fake_enqueue)
    client = _auth_client(user)
    with django_capture_on_commit_callbacks(execute=True):
        _put(client, article, 'like')
        _put(client, article, 'like')
        _put(client, article, 'dislike')
        _put(client, article, 'invalid')

    assert len(calls) == 2
    assert calls[0][0]['metadata'] == {'previous_reaction': None, 'reaction': 'like'}
    assert calls[1][0]['metadata'] == {'previous_reaction': 'like', 'reaction': 'dislike'}


def test_reconcile_article_reaction_counts_restores_corrupt_counters(article, user):
    guest_hash = ArticleReactionService.hash_guest_actor('repair-device')
    ArticleReaction.objects.create(article=article, user=user, reaction_type=ArticleReaction.ReactionType.LIKE)
    ArticleReaction.objects.create(article=article, guest_actor_hash=guest_hash, reaction_type=ArticleReaction.ReactionType.DISLIKE)
    Article.objects.filter(id=article.id).update(like_count=99, dislike_count=88)

    call_command('reconcile_article_reaction_counts', article_id=str(article.id))
    repaired = Article.objects.get(id=article.id)
    assert repaired.like_count == 1
    assert repaired.dislike_count == 1

    call_command('reconcile_article_reaction_counts', article_id=str(article.id))
    repaired.refresh_from_db()
    assert repaired.like_count == 1
    assert repaired.dislike_count == 1

@pytest.mark.django_db(transaction=True)
def test_concurrent_same_actor_like_requests_keep_single_reaction(category):
    article = Article.objects.create(
        title='Concurrent Like Story', slug='concurrent-like-story', content='x', category=category,
        status=Article.StatusChoice.PUBLISHED, published_at=timezone.now(), language='en'
    )

    from concurrent.futures import ThreadPoolExecutor

    def request_like():
        return APIClient().put(
            f'/api/v1/articles/{article.id}/reaction/',
            {'reaction_type': 'like'},
            format='json',
            HTTP_X_DEVICE_ID='same-concurrent-device',
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        statuses = list(executor.map(lambda _: request_like(), range(2)))

    article.refresh_from_db()
    assert statuses == [200, 200]
    assert ArticleReaction.objects.filter(article=article).count() == 1
    assert article.like_count == 1
    assert article.dislike_count == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_opposite_reactions_keep_valid_final_state(category, django_user_model):
    user = django_user_model.objects.create_user(email='concurrent-reaction@example.com', password='StrongPass123!')
    article = Article.objects.create(
        title='Concurrent Opposite Story', slug='concurrent-opposite-story', content='x', category=category,
        status=Article.StatusChoice.PUBLISHED, published_at=timezone.now(), language='en'
    )

    from concurrent.futures import ThreadPoolExecutor

    def request_reaction(reaction_type):
        client = APIClient()
        client.force_authenticate(user=user)
        return client.put(
            f'/api/v1/articles/{article.id}/reaction/',
            {'reaction_type': reaction_type},
            format='json',
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        statuses = list(executor.map(request_reaction, ['like', 'dislike']))

    article.refresh_from_db()
    reaction = ArticleReaction.objects.get(article=article, user=user)
    assert statuses == [200, 200]
    assert reaction.reaction_type in {'like', 'dislike'}
    assert article.like_count + article.dislike_count == 1
    assert {article.like_count, article.dislike_count} == {0, 1}
