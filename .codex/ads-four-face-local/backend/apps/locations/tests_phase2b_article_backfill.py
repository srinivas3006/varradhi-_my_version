import json
import uuid

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.articles.models import Article
from apps.categories.models import Category
from apps.locations.models import District, LocationAlias, State, Subdistrict, Village
from apps.locations.services.location_resolver_service import LocationResolverService, MatchType


pytestmark = pytest.mark.django_db


def _category():
    return Category.objects.create(name='Local', slug='local-phase2b')


def _hierarchy(*, suffix='', village_name='Kesaram', village_te='??????'):
    suffix = suffix or 'default'
    state = State.objects.create(name_en='Telangana', name_te='???????', slug=f'telangana-{suffix}', lgd_state_code=f'TS-{suffix}')
    district = District.objects.create(state=state, name_en='Suryapet', name_te='?????????', slug=f'suryapet-{suffix}', lgd_district_code=f'D-{suffix}')
    subdistrict = Subdistrict.objects.create(district=district, name_en='Mothey', name_te='????', slug=f'mothey-{suffix}', lgd_subdistrict_code=f'SD-{suffix}')
    village = Village.objects.create(subdistrict=subdistrict, name_en=village_name, name_te=village_te, slug=f'{village_name.lower()}-{suffix}', lgd_village_code=f'V-{suffix}')
    return state, district, subdistrict, village


def _article(category, **overrides):
    data = {
        'title': overrides.pop('title', 'Legacy local article'),
        'slug': overrides.pop('slug', 'legacy-local-article'),
        'summary': 'Summary',
        'content': 'Kesaram story content',
        'category': category,
        'language': 'en',
        'status': Article.StatusChoice.PUBLISHED,
        'published_at': timezone.now(),
        'state': 'Telangana',
        'district': 'Suryapet',
        'metadata': {'subdistrict': 'Mothey', 'village': 'Kesaram'},
        'location_tags': ['Telangana', 'Suryapet', 'Mothey', 'Kesaram'],
    }
    data.update(overrides)
    return Article.objects.create(**data)


def test_resolver_exact_english_match():
    _state, _district, _subdistrict, village = _hierarchy(suffix='english')

    result = LocationResolverService().resolve_legacy({
        'state': 'Telangana',
        'district': 'Suryapet',
        'subdistrict': 'Mothey',
        'village': 'Kesaram',
    })

    assert result.resolved is True
    assert result.match_type == MatchType.EXACT_NAME
    assert result.village == village
    assert result.confidence >= 0.9


def test_resolver_exact_telugu_match():
    _state, _district, _subdistrict, village = _hierarchy(suffix='telugu')

    result = LocationResolverService().resolve_legacy({
        'state': '???????',
        'district': '?????????',
        'subdistrict': '????',
        'village': '??????',
    })

    assert result.resolved is True
    assert result.village == village
    assert result.match_type == MatchType.EXACT_NAME


def test_resolver_alias_match():
    _state, _district, _subdistrict, village = _hierarchy(suffix='alias')
    LocationAlias.objects.create(village=village, alias='Kesaram Village', language=LocationAlias.Language.ENGLISH)

    result = LocationResolverService().resolve_legacy({'village': 'kesaram village'})

    assert result.resolved is True
    assert result.village == village
    assert result.match_type == MatchType.EXACT_ALIAS


def test_resolver_whitespace_case_and_punctuation_match():
    _state, _district, _subdistrict, village = _hierarchy(suffix='normalized', village_name='Kesaram Road')

    result = LocationResolverService().resolve_legacy({
        'state': ' TELANGANA ',
        'district': ' suryapet ',
        'subdistrict': ' mothey ',
        'village': 'kesaram-road',
    })

    assert result.resolved is True
    assert result.village == village
    assert result.match_type == MatchType.NORMALIZED_NAME


def test_resolver_ambiguous_name_is_not_resolved():
    _hierarchy(suffix='ambiguous-1', village_name='Rampur')
    _hierarchy(suffix='ambiguous-2', village_name='Rampur')

    result = LocationResolverService().resolve_legacy({'village': 'Rampur'})

    assert result.resolved is False
    assert result.match_type == MatchType.AMBIGUOUS


def test_resolver_unknown_location_is_not_resolved():
    _hierarchy(suffix='unknown')

    result = LocationResolverService().resolve_legacy({'village': 'Neverland'})

    assert result.resolved is False
    assert result.match_type == MatchType.NOT_FOUND


def test_backfill_dry_run_does_not_update_article(tmp_path):
    _state, _district, _subdistrict, village = _hierarchy(suffix='dryrun')
    article = _article(_category(), slug='dryrun-article')
    report_prefix = tmp_path / 'dryrun-report'

    call_command('backfill_article_locations', '--dry-run', '--report', str(report_prefix), verbosity=0)

    article.refresh_from_db()
    assert article.canonical_village_id is None
    report = json.loads(report_prefix.with_suffix('.json').read_text(encoding='utf-8'))
    assert report['summary']['resolved'] == 1
    assert report['summary']['updated'] == 0
    assert report['rows'][0]['action'] == 'would_update'
    assert report['rows'][0]['matched_id'] == str(village.id)
    assert report_prefix.with_suffix('.csv').exists()


def test_backfill_updates_article_and_is_idempotent():
    _state, _district, _subdistrict, village = _hierarchy(suffix='update')
    article = _article(_category(), slug='update-article')

    call_command('backfill_article_locations', '--batch-size', '1', verbosity=0)
    article.refresh_from_db()

    assert article.canonical_village == village
    assert article.canonical_state_id is None
    assert article.state == 'Telangana'
    assert article.district == 'Suryapet'
    assert article.metadata['subdistrict'] == 'Mothey'
    assert article.metadata['village'] == 'Kesaram'

    call_command('backfill_article_locations', verbosity=0)
    article.refresh_from_db()
    assert article.canonical_village == village


def test_backfill_resume_and_only_unresolved():
    _hierarchy(suffix='resume')
    category = _category()
    first = _article(category, slug='resume-first')
    second = _article(category, slug='resume-second', title='Second legacy article')

    call_command('backfill_article_locations', '--resume', str(first.id), '--only-unresolved', verbosity=0)

    first.refresh_from_db()
    second.refresh_from_db()
    assert first.canonical_village_id is None
    assert second.canonical_village_id is not None


def test_backfill_article_id_limits_work_to_single_article():
    _hierarchy(suffix='single')
    category = _category()
    first = _article(category, slug='single-first')
    second = _article(category, slug='single-second', title='Single second')

    call_command('backfill_article_locations', '--article-id', str(first.id), verbosity=0)

    first.refresh_from_db()
    second.refresh_from_db()
    assert first.canonical_village_id is not None
    assert second.canonical_village_id is None