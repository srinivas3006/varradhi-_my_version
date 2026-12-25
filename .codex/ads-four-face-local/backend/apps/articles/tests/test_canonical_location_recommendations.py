import pytest
from django.core.cache import cache
from django.utils import timezone

from apps.articles.models import Article
from apps.articles.services.recommendation import get_recommendations_for_user
from apps.locations.models import District, State, Subdistrict, Village


def _location_tree(prefix='rec'):
    state = State.objects.create(name_en='Telangana', slug=f'telangana-{prefix}', code=f'TS-{prefix}')
    district = District.objects.create(state=state, name_en='Suryapet', slug=f'suryapet-{prefix}', code=f'SP-{prefix}')
    subdistrict = Subdistrict.objects.create(district=district, name_en='Mothey', slug=f'mothey-{prefix}', code=f'MT-{prefix}')
    village = Village.objects.create(subdistrict=subdistrict, name_en='Kesaram', slug=f'kesaram-{prefix}', lgd_village_code=f'VG-{prefix}')
    return state, district, subdistrict, village


@pytest.mark.django_db
def test_recommendations_prefer_canonical_village_for_cold_start_user(django_user_model, default_category):
    cache.clear()
    state, district, subdistrict, village = _location_tree('recommendations')
    user = django_user_model.objects.create_user(
        email='canonical-rec@example.com',
        password='pass12345',
        location_state=state.name_en,
        location_district=district.name_en,
        location_subdistrict=subdistrict.name_en,
        location_village=village.name_en,
    )
    local_article = Article.objects.create(
        title='Canonical local recommendation',
        slug='canonical-local-recommendation',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        canonical_village=village,
        view_count=1,
    )
    Article.objects.create(
        title='Popular remote recommendation',
        slug='popular-remote-recommendation',
        content='x',
        category=default_category,
        status=Article.StatusChoice.PUBLISHED,
        published_at=timezone.now(),
        language='en',
        view_count=1000,
    )

    results = get_recommendations_for_user(user, limit=2)

    assert results[0].id == local_article.id
