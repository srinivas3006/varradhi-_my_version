import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.analytics.models import AnalyticsEvent, UserInterestProfile
from apps.analytics.personalization import AIPersonalizationRankingService, InterestProfileService
from apps.analytics.tasks import ingest_analytics_event
from apps.articles.models import Article
from apps.articles.services.recommendation import get_recommendations_for_user
from apps.categories.models import Category
from apps.locations.models import District, State, Subdistrict, Village


def _user(django_user_model, email='ai-user@example.com', *, is_admin=False):
    return django_user_model.objects.create_user(email=email, password='pass12345', is_admin=is_admin, full_name=email.split('@')[0])


def _location_tree(prefix='ai'):
    state = State.objects.create(name_en=f'{prefix} Telangana', slug=f'{prefix}-telangana', code=f'{prefix}-ts')
    district = District.objects.create(state=state, name_en=f'{prefix} Suryapet', slug=f'{prefix}-suryapet')
    subdistrict = Subdistrict.objects.create(district=district, name_en=f'{prefix} Kodad', slug=f'{prefix}-kodad')
    village = Village.objects.create(subdistrict=subdistrict, name_en=f'{prefix} Mellacheruvu', slug=f'{prefix}-mellacheruvu')
    return state, district, subdistrict, village


def _article(category, slug, *, village=None, title=None, views=0, published_at=None, breaking=False):
    return Article.objects.create(
        title=title or slug.replace('-', ' ').title(),
        slug=slug,
        summary=f'{slug} summary',
        content='body text for personalization article',
        category=category,
        language='en',
        status=Article.StatusChoice.PUBLISHED,
        published_at=published_at or timezone.now(),
        canonical_village=village,
        view_count=views,
        is_breaking=breaking,
    )


@pytest.mark.django_db
def test_interest_profile_updates_from_analytics_event(django_user_model):
    user = _user(django_user_model)
    _state, _district, _subdistrict, village = _location_tree('profile')
    category = Category.objects.create(name='Sports AI', slug='sports-ai')
    article = _article(category, 'profile-sports-ai', village=village)
    event = AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.READ_COMPLETION,
        occurred_at=timezone.now(),
        user=user,
        article=article,
        category=category,
        state=village.subdistrict.district.state,
        district=village.subdistrict.district,
        subdistrict=village.subdistrict,
        village=village,
        language='en',
        dwell_seconds=90,
        scroll_depth=100,
    )

    profile = InterestProfileService.update_from_event(event)

    assert profile.user == user
    assert profile.category_weights[str(category.id)] > 0
    assert profile.location_weights[f'village:{village.id}'] > 0
    assert profile.language_weights['en'] > 0
    assert profile.total_events == 1


@pytest.mark.django_db
def test_ingest_task_updates_interest_profile(django_user_model):
    user = _user(django_user_model, 'task-profile@example.com')
    category = Category.objects.create(name='Task AI', slug='task-ai')
    article = _article(category, 'task-profile-article')

    ingest_analytics_event({
        'event_type': 'article_open',
        'occurred_at': timezone.now().isoformat(),
        'user_id': str(user.id),
        'article_id': str(article.id),
        'language': 'en',
    })

    profile = UserInterestProfile.objects.get(user=user)
    assert profile.category_weights[str(category.id)] > 0


@pytest.mark.django_db
def test_interest_profile_rebuild_is_idempotent(django_user_model):
    user = _user(django_user_model, 'rebuild-profile@example.com')
    category = Category.objects.create(name='Rebuild AI', slug='rebuild-ai')
    article = _article(category, 'rebuild-ai-article')
    occurred_at = timezone.now()
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.ARTICLE_OPEN,
        occurred_at=occurred_at,
        user=user,
        article=article,
        category=category,
        language='en',
    )
    UserInterestProfile.objects.create(
        user=user,
        category_weights={str(category.id): 99.0},
        total_events=99,
    )

    assert InterestProfileService.rebuild_profiles(since=occurred_at - timezone.timedelta(minutes=1)) == 1
    first = UserInterestProfile.objects.get(user=user)
    first_weights = first.category_weights.copy()
    assert first.total_events == 1

    assert InterestProfileService.rebuild_profiles(since=occurred_at - timezone.timedelta(minutes=1)) == 1
    first.refresh_from_db()
    assert first.total_events == 1
    assert first.category_weights == first_weights


@pytest.mark.django_db
def test_interest_profile_rebuild_limit_uses_latest_events(django_user_model):
    user = _user(django_user_model, 'limited-rebuild@example.com')
    older_category = Category.objects.create(name='Older Rebuild AI', slug='older-rebuild-ai')
    latest_category = Category.objects.create(name='Latest Rebuild AI', slug='latest-rebuild-ai')
    older_article = _article(older_category, 'older-rebuild-article')
    latest_article = _article(latest_category, 'latest-rebuild-article')
    now = timezone.now()
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.ARTICLE_OPEN,
        occurred_at=now - timezone.timedelta(hours=1),
        user=user,
        article=older_article,
        category=older_category,
    )
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.ARTICLE_OPEN,
        occurred_at=now,
        user=user,
        article=latest_article,
        category=latest_category,
    )

    assert InterestProfileService.rebuild_profiles(since=now - timezone.timedelta(days=1), limit=1) == 1
    profile = UserInterestProfile.objects.get(user=user)
    assert profile.total_events == 1
    assert str(latest_category.id) in profile.category_weights
    assert str(older_category.id) not in profile.category_weights


@pytest.mark.django_db
def test_ai_ranking_reorders_candidates_by_learned_category(django_user_model):
    user = _user(django_user_model, 'rank-user@example.com')
    sports = Category.objects.create(name='Rank Sports', slug='rank-sports')
    politics = Category.objects.create(name='Rank Politics', slug='rank-politics')
    preferred = _article(sports, 'rank-preferred-sports', views=1)
    popular = _article(politics, 'rank-popular-politics', views=1000)
    UserInterestProfile.objects.create(user=user, category_weights={str(sports.id): 5.0}, language_weights={'en': 1.0})

    ranked = AIPersonalizationRankingService.rank_articles([popular, preferred], user=user, base_scores={popular.id: 0, preferred.id: 0}, explain=True)

    assert ranked[0].article == preferred
    assert ranked[0].breakdown['category_affinity'] > ranked[1].breakdown['category_affinity']
    assert 'total_score' in ranked[0].breakdown


@pytest.mark.django_db
def test_recommendations_keep_guest_fallback():
    category = Category.objects.create(name='Guest AI', slug='guest-ai')
    _article(category, 'guest-ai-fallback', views=1)

    results = get_recommendations_for_user(None, limit=1)

    assert len(results) == 1
    assert results[0].slug == 'guest-ai-fallback'


@pytest.mark.django_db
def test_recommendations_apply_ai_layer_for_authenticated_user(django_user_model):
    user = _user(django_user_model, 'rec-ai@example.com')
    sports = Category.objects.create(name='Rec Sports', slug='rec-sports')
    politics = Category.objects.create(name='Rec Politics', slug='rec-politics')
    preferred = _article(sports, 'rec-preferred-sports', views=1)
    _article(politics, 'rec-popular-politics', views=1000)
    UserInterestProfile.objects.create(user=user, category_weights={str(sports.id): 10.0})

    results = get_recommendations_for_user(user, limit=2, max_per_category=2)

    assert results[0].id == preferred.id


@pytest.mark.django_db
def test_admin_ranking_debug_endpoint_is_protected_and_explainable(django_user_model):
    admin = _user(django_user_model, 'ai-admin@example.com', is_admin=True)
    user = _user(django_user_model, 'ai-debug-user@example.com')
    category = Category.objects.create(name='Debug AI', slug='debug-ai')
    article = _article(category, 'debug-ai-article')
    UserInterestProfile.objects.create(user=user, category_weights={str(category.id): 5.0})
    client = APIClient()

    anon = client.get('/admin/api/analytics/editorial/ranking-debug/')
    client.force_authenticate(admin)
    allowed = client.get(f'/admin/api/analytics/editorial/ranking-debug/?user_id={user.id}&limit=5')

    assert anon.status_code in {401, 403}
    assert allowed.status_code == 200, allowed.content
    assert allowed.json()['data']['results'][0]['article_id'] == str(article.id)
    assert 'category_affinity' in allowed.json()['data']['results'][0]['breakdown']
