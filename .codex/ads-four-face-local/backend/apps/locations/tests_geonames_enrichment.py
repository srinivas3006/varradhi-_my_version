from io import StringIO

import pytest
from django.core.management import call_command

from apps.locations.models import District, State, Subdistrict, Village
from apps.locations.services.geonames_enrichment_service import GeoNamesVillageEnrichmentService


def _location_tree(village_name='Ankapur'):
    state = State.objects.create(name_en='Telangana', slug='telangana')
    district = District.objects.create(state=state, name_en='Adilabad', slug='adilabad')
    subdistrict = Subdistrict.objects.create(district=district, name_en='Adilabad Rural', slug='adilabad-rural')
    return Village.objects.create(subdistrict=subdistrict, name_en=village_name, slug=village_name.lower())


def _row(place='Ankapur', *, latitude='19.664321', longitude='78.532145', accuracy='4'):
    return (
        f'IN\t504001\t{place}\tTelangana\t40\tAdilabad\t532\t'
        f'Adilabad Rural\t\t{latitude}\t{longitude}\t{accuracy}\n'
    )


@pytest.mark.django_db
def test_geonames_enrichment_dry_run_does_not_update(tmp_path):
    village = _location_tree()
    source = tmp_path / 'IN.txt'
    source.write_text(_row(), encoding='utf-8')

    result = GeoNamesVillageEnrichmentService().enrich(source, states=['Telangana'])

    village.refresh_from_db()
    assert result.matched == 1
    assert result.update_candidates == 1
    assert result.updated == 0
    assert village.latitude is None


@pytest.mark.django_db
def test_geonames_enrichment_updates_only_exact_hierarchy_match(tmp_path):
    village = _location_tree()
    source = tmp_path / 'IN.txt'
    source.write_text(_row(), encoding='utf-8')

    result = GeoNamesVillageEnrichmentService().enrich(source, apply=True, states=['Telangana'])

    village.refresh_from_db()
    assert result.updated == 1
    assert str(village.latitude) == '19.664321'
    assert str(village.longitude) == '78.532145'


@pytest.mark.django_db
def test_geonames_enrichment_uses_unique_district_village_fallback(tmp_path):
    village = _location_tree()
    source = tmp_path / 'IN.txt'
    source.write_text(_row().replace('Adilabad Rural', 'Adilabad'), encoding='utf-8')

    result = GeoNamesVillageEnrichmentService().enrich(source, apply=True)

    village.refresh_from_db()
    assert result.hierarchy_matches == 0
    assert result.district_fallback_matches == 1
    assert str(village.latitude) == '19.664321'


@pytest.mark.django_db
def test_geonames_enrichment_rejects_fallback_for_duplicate_village_name(tmp_path):
    village = _location_tree()
    other_subdistrict = Subdistrict.objects.create(
        district=village.subdistrict.district,
        name_en='Adilabad Urban',
        slug='adilabad-urban',
    )
    Village.objects.create(subdistrict=other_subdistrict, name_en='Ankapur', slug='ankapur')
    source = tmp_path / 'IN.txt'
    source.write_text(_row().replace('Adilabad Rural', 'Adilabad'), encoding='utf-8')

    result = GeoNamesVillageEnrichmentService().enrich(source, apply=True)

    assert result.updated == 0
    assert result.unmatched == 2


@pytest.mark.django_db
def test_geonames_enrichment_rejects_low_accuracy_and_ambiguous_points(tmp_path):
    village = _location_tree()
    source = tmp_path / 'IN.txt'
    source.write_text(
        _row(accuracy='1')
        + _row(latitude='19.600000', longitude='78.500000')
        + _row(latitude='19.700000', longitude='78.600000'),
        encoding='utf-8',
    )

    result = GeoNamesVillageEnrichmentService().enrich(source, apply=True)

    village.refresh_from_db()
    assert result.eligible_rows == 2
    assert result.ambiguous == 1
    assert result.updated == 0
    assert village.latitude is None


@pytest.mark.django_db
def test_geonames_enrichment_preserves_existing_coordinates(tmp_path):
    village = _location_tree()
    village.latitude = '19.100000'
    village.longitude = '78.100000'
    village.save(update_fields=['latitude', 'longitude'])
    source = tmp_path / 'IN.txt'
    source.write_text(_row(), encoding='utf-8')

    result = GeoNamesVillageEnrichmentService().enrich(source, apply=True)

    village.refresh_from_db()
    assert result.existing_coordinates == 1
    assert result.updated == 0
    assert str(village.latitude) == '19.100000'


@pytest.mark.django_db
def test_enrich_village_coordinates_command_defaults_to_dry_run(tmp_path):
    village = _location_tree()
    source = tmp_path / 'IN.txt'
    source.write_text(_row(), encoding='utf-8')
    output = StringIO()

    call_command('enrich_village_coordinates', str(source), stdout=output)

    village.refresh_from_db()
    assert 'DRY RUN' in output.getvalue()
    assert village.latitude is None
