import csv

import pytest
from django.contrib import admin
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError
from rest_framework.test import APIClient
from urllib.parse import urlsplit

from apps.locations.admin import DistrictAdmin, StateAdmin, SubdistrictAdmin, VillageAdmin
from apps.locations.models import District, LocationAlias, LocationImportBatch, State, Subdistrict, Village, normalize_location_text
from apps.locations.serializers import VillageSerializer
from apps.locations.services.import_service import LocationImportService
from scripts.transform_lgd import transform_lgd

TELANGANA_TE = ''.join(chr(code) for code in [0x0C24, 0x0C46, 0x0C32, 0x0C02, 0x0C17, 0x0C3E, 0x0C23])
ADILABAD_TE = ''.join(chr(code) for code in [0x0C06, 0x0C26, 0x0C3F, 0x0C32, 0x0C3E, 0x0C2C, 0x0C3E, 0x0C26, 0x0C4D])
BOATH_TE = ''.join(chr(code) for code in [0x0C2C, 0x0C4B, 0x0C25, 0x0C4D])
PARDI_TE = ''.join(chr(code) for code in [0x0C2A, 0x0C3E, 0x0C30, 0x0C4D, 0x0C21, 0x0C3F])


@pytest.fixture
def location_tree(db):
    state = State.objects.create(name_en='Telangana', name_te='', slug='telangana', code='TS', sort_order=1)
    district = District.objects.create(state=state, name_en='Suryapet', name_te='', slug='suryapet')
    subdistrict = Subdistrict.objects.create(district=district, name_en='Mothey', name_te='', slug='mothey')
    village = Village.objects.create(
        subdistrict=subdistrict,
        name_en='Kesaram',
        name_te='',
        slug='kesaram',
        pincode='508213',
        latitude='17.140000',
        longitude='79.620000',
    )
    return state, district, subdistrict, village


def test_normalize_location_text():
    assert normalize_location_text('  Surya-Pet  ') == 'surya pet'


@pytest.mark.django_db
def test_hierarchical_location_models(location_tree):
    state, district, subdistrict, village = location_tree

    assert district.state == state
    assert subdistrict.district == district
    assert village.subdistrict == subdistrict
    assert str(village) == 'Kesaram, Mothey'


@pytest.mark.django_db
def test_nearest_location_returns_full_hierarchy(location_tree):
    state, district, subdistrict, village = location_tree
    response = APIClient().get('/api/v1/locations/nearest/?lat=17.141&lng=79.621')

    assert response.status_code == 200, response.content
    data = response.json()['data']
    assert data['village']['id'] == str(village.id)
    assert data['subdistrict']['id'] == str(subdistrict.id)
    assert data['district']['id'] == str(district.id)
    assert data['state']['id'] == str(state.id)
    assert data['distance_km'] < 1


@pytest.mark.django_db
@pytest.mark.parametrize('query', [
    'lng=79.621',
    'lat=17.141',
    'lat=invalid&lng=79.621',
    'lat=91&lng=79.621',
])
def test_nearest_location_validates_coordinates(query):
    response = APIClient().get(f'/api/v1/locations/nearest/?{query}')
    assert response.status_code == 400


@pytest.mark.django_db
def test_location_alias_requires_exactly_one_target(location_tree):
    state, district, _subdistrict, _village = location_tree

    alias = LocationAlias(alias='TS', language=LocationAlias.Language.ENGLISH, state=state, district=district)
    with pytest.raises(Exception):
        alias.full_clean()


@pytest.mark.django_db
def test_duplicate_district_slug_is_blocked(location_tree):
    state, _district, _subdistrict, _village = location_tree

    with pytest.raises(IntegrityError):
        District.objects.create(state=state, name_en='Suryapet Duplicate', slug='suryapet')


@pytest.mark.django_db
def test_village_serializer_returns_canonical_hierarchy(location_tree):
    _state, _district, _subdistrict, village = location_tree

    data = VillageSerializer(village).data

    assert data['name_en'] == 'Kesaram'
    assert data['subdistrict']['name_en'] == 'Mothey'
    assert data['subdistrict']['district']['state']['name_en'] == 'Telangana'


@pytest.mark.django_db
def test_public_location_apis_are_read_only_and_enveloped(location_tree):
    client = APIClient()

    states = client.get('/api/v1/locations/states/')
    districts = client.get('/api/v1/locations/districts/?state=telangana')
    subdistricts = client.get('/api/v1/locations/subdistricts/?state=telangana&district=suryapet')
    villages = client.get('/api/v1/locations/villages/?state=telangana&district=suryapet&subdistrict=mothey')

    for response in [states, districts, subdistricts, villages]:
        assert response.status_code == 200, response.content
        body = response.json()
        assert set(body.keys()) == {'data', 'meta', 'errors'}
        assert body['errors'] is None
        assert len(body['data']) == 1

    assert villages.json()['data'][0]['name_en'] == 'Kesaram'


@pytest.mark.django_db
def test_location_search_supports_aliases(location_tree):
    _state, _district, _subdistrict, village = location_tree
    LocationAlias.objects.create(village=village, alias='Kesar Village', language=LocationAlias.Language.ENGLISH)

    response = APIClient().get('/api/v1/locations/search/?q=kesar')

    assert response.status_code == 200, response.content
    rows = response.json()['data']
    assert any(row['type'] == 'village' and row['name_en'] == 'Kesaram' for row in rows)


@pytest.mark.django_db
def test_inactive_locations_are_hidden(location_tree):
    state, _district, _subdistrict, _village = location_tree
    state.is_active = False
    state.save(update_fields=['is_active', 'updated_at'])

    response = APIClient().get('/api/v1/locations/states/')

    assert response.status_code == 200
    assert response.json()['data'] == []


@pytest.mark.django_db
def test_public_location_lists_honor_page_size_and_cursor_pagination():
    state = State.objects.create(name_en='Page State', slug='page-state', sort_order=1)
    district = District.objects.create(state=state, name_en='Page District', slug='page-district')
    subdistrict = Subdistrict.objects.create(district=district, name_en='Page Mandal', slug='page-mandal')
    villages = [
        Village.objects.create(subdistrict=subdistrict, name_en=f'Page Village {idx:02d}', slug=f'page-village-{idx:02d}')
        for idx in range(5)
    ]

    response = APIClient().get('/api/v1/locations/villages/?state=page-state&page_size=2')

    assert response.status_code == 200, response.content
    body = response.json()
    assert len(body['data']) == 2
    assert body['meta']['next']

    next_url = urlsplit(body['meta']['next'])
    next_response = APIClient().get(f'{next_url.path}?{next_url.query}')
    assert next_response.status_code == 200, next_response.content

    first_ids = {item['id'] for item in body['data']}
    second_ids = {item['id'] for item in next_response.json()['data']}
    assert first_ids.isdisjoint(second_ids)
    assert first_ids | second_ids <= {str(village.id) for village in villages}


@pytest.mark.django_db
def test_public_location_lists_cap_large_page_size_and_default_invalid_values():
    for idx in range(105):
        State.objects.create(name_en=f'Cap State {idx:03d}', slug=f'cap-state-{idx:03d}', sort_order=idx)

    large = APIClient().get('/api/v1/locations/states/?page_size=9999')
    zero = APIClient().get('/api/v1/locations/states/?page_size=0')
    negative = APIClient().get('/api/v1/locations/states/?page_size=-1')
    invalid = APIClient().get('/api/v1/locations/states/?page_size=abc')

    assert large.status_code == 200, large.content
    assert len(large.json()['data']) == 100
    for response in [zero, negative, invalid]:
        assert response.status_code == 200, response.content
        assert len(response.json()['data']) == 20


@pytest.mark.django_db
def test_public_location_pagination_applies_to_each_hierarchy_level():
    state = State.objects.create(name_en='Hierarchy State', slug='hierarchy-state', sort_order=1)
    State.objects.create(name_en='Hierarchy Other State', slug='hierarchy-other-state', sort_order=2)
    districts = [
        District.objects.create(state=state, name_en=f'Hierarchy District {idx:02d}', slug=f'hierarchy-district-{idx:02d}')
        for idx in range(3)
    ]
    subdistricts = [
        Subdistrict.objects.create(district=districts[0], name_en=f'Hierarchy Mandal {idx:02d}', slug=f'hierarchy-mandal-{idx:02d}')
        for idx in range(3)
    ]
    for idx in range(3):
        Village.objects.create(subdistrict=subdistricts[0], name_en=f'Hierarchy Village {idx:02d}', slug=f'hierarchy-village-{idx:02d}')

    client = APIClient()
    endpoints = [
        '/api/v1/locations/states/?page_size=1',
        '/api/v1/locations/districts/?state=hierarchy-state&page_size=1',
        '/api/v1/locations/subdistricts/?district=hierarchy-district-00&page_size=1',
        '/api/v1/locations/villages/?subdistrict=hierarchy-mandal-00&page_size=1',
    ]

    for endpoint in endpoints:
        response = client.get(endpoint)
        assert response.status_code == 200, response.content
        assert len(response.json()['data']) == 1
        assert set(response.json().keys()) == {'data', 'meta', 'errors'}
        assert response.json()['meta']['next']


@pytest.mark.django_db
def test_public_location_filters_return_empty_pages_for_unknown_parent(location_tree):
    response = APIClient().get('/api/v1/locations/villages/?state=unknown-state&page_size=2')

    assert response.status_code == 200, response.content
    assert response.json()['data'] == []
    assert response.json()['meta']['next'] is None
    assert response.json()['meta']['previous'] is None


def test_location_admin_classes_registered():
    assert isinstance(admin.site._registry[State], StateAdmin)
    assert isinstance(admin.site._registry[District], DistrictAdmin)
    assert isinstance(admin.site._registry[Subdistrict], SubdistrictAdmin)
    assert isinstance(admin.site._registry[Village], VillageAdmin)


@pytest.mark.django_db
def test_location_import_service_imports_csv(tmp_path):
    csv_path = tmp_path / 'locations.csv'
    csv_path.write_text(
        'state_name_en,state_name_te,state_code,district_name_en,subdistrict_name_en,village_name_en,pincode,village_aliases\n'
        'Telangana,,TS,Suryapet,Mothey,Kesaram,508213,Kesar Village\n',
        encoding='utf-8',
    )

    result = LocationImportService().import_csv(str(csv_path), source_name='unit-test')

    assert result.batch.status == LocationImportBatch.Status.COMPLETED
    assert result.batch.total_rows == 1
    assert Village.objects.filter(name_en='Kesaram', pincode='508213').exists()
    assert LocationAlias.objects.filter(alias='Kesar Village').exists()


@pytest.mark.django_db
def test_location_import_backfills_missing_existing_village_coordinates(tmp_path, location_tree):
    _state, _district, _subdistrict, village = location_tree
    village.latitude = None
    village.longitude = None
    village.save(update_fields=['latitude', 'longitude'])
    csv_path = tmp_path / 'coordinate-backfill.csv'
    csv_path.write_text(
        'state_name_en,district_name_en,subdistrict_name_en,village_name_en,latitude,longitude\n'
        'Telangana,Suryapet,Mothey,Kesaram,17.140000,79.620000\n',
        encoding='utf-8',
    )

    result = LocationImportService().import_csv(str(csv_path), source_name='coordinate-backfill')

    village.refresh_from_db()
    assert result.batch.metadata['updated']['villages'] == 1
    assert str(village.latitude) == '17.140000'
    assert str(village.longitude) == '79.620000'


@pytest.mark.django_db
def test_location_import_dry_run_does_not_create_locations(tmp_path):
    csv_path = tmp_path / 'locations.csv'
    csv_path.write_text(
        'state_name_en,district_name_en,subdistrict_name_en,village_name_en\n'
        'Telangana,Suryapet,Mothey,Kesaram\n',
        encoding='utf-8',
    )

    result = LocationImportService().import_csv(str(csv_path), source_name='dry-run', dry_run=True)

    assert result.batch.status == LocationImportBatch.Status.DRY_RUN
    assert not Village.objects.exists()


@pytest.mark.django_db
def test_import_locations_management_command(tmp_path):
    csv_path = tmp_path / 'locations.csv'
    csv_path.write_text(
        'state_name_en,district_name_en,subdistrict_name_en,village_name_en\n'
        'Telangana,Suryapet,Mothey,Kesaram\n',
        encoding='utf-8',
    )

    call_command('import_locations', str(csv_path), source_name='command-test')

    assert Village.objects.filter(name_en='Kesaram').exists()



@pytest.mark.django_db
def test_location_import_preserves_lgd_codes_and_unicode(tmp_path):
    csv_path = tmp_path / 'locations.csv'
    csv_path.write_text(
        'lgd_state_code,state_name_en,state_name_te,lgd_district_code,district_name_en,district_name_te,'
        'lgd_subdistrict_code,subdistrict_name_en,subdistrict_name_te,lgd_village_code,village_name_en,village_name_te\n'
        f'36,Telangana,{TELANGANA_TE},501,Adilabad,{ADILABAD_TE},4324,Boath,{BOATH_TE},569681,Pardi,{PARDI_TE}\n',
        encoding='utf-8',
    )

    result = LocationImportService().import_csv(str(csv_path), source_name='lgd-test')

    assert result.batch.status == LocationImportBatch.Status.COMPLETED
    assert State.objects.get(lgd_state_code='36').name_te == TELANGANA_TE
    assert District.objects.get(lgd_district_code='501').name_te == ADILABAD_TE
    assert Subdistrict.objects.get(lgd_subdistrict_code='4324').name_te == BOATH_TE
    assert Village.objects.get(lgd_village_code='569681').name_te == PARDI_TE


@pytest.mark.django_db
def test_location_import_skips_exact_duplicate_rows(tmp_path):
    csv_path = tmp_path / 'locations.csv'
    row = '36,Telangana,501,Adilabad,4324,Boath,569681,Pardi\n'
    csv_path.write_text(
        'lgd_state_code,state_name_en,lgd_district_code,district_name_en,lgd_subdistrict_code,subdistrict_name_en,lgd_village_code,village_name_en\n'
        + row
        + row,
        encoding='utf-8',
    )

    result = LocationImportService().import_csv(str(csv_path), source_name='duplicate-test')

    assert result.batch.status == LocationImportBatch.Status.COMPLETED
    assert result.batch.metadata['duplicates_skipped'] == 1
    assert Village.objects.count() == 1


@pytest.mark.django_db
def test_location_import_validation_failure_rolls_back_locations(tmp_path):
    csv_path = tmp_path / 'locations.csv'
    csv_path.write_text(
        'lgd_state_code,state_name_en,lgd_district_code,district_name_en,lgd_subdistrict_code,subdistrict_name_en,lgd_village_code,village_name_en\n'
        ',Telangana,501,Adilabad,4324,Boath,569681,Pardi\n',
        encoding='utf-8',
    )

    result = LocationImportService().import_csv(str(csv_path), source_name='invalid-test')

    assert result.batch.status == LocationImportBatch.Status.FAILED
    assert result.batch.failed_rows == 1
    assert 'state_lgd_code is required for LGD imports' in result.batch.failed_row_details[0]['errors']
    assert not State.objects.exists()
    assert not Village.objects.exists()


@pytest.mark.django_db
def test_location_import_blank_values_stop_import(tmp_path):
    csv_path = tmp_path / 'locations.csv'
    csv_path.write_text(
        'lgd_state_code,state_name_en,lgd_district_code,district_name_en,lgd_subdistrict_code,subdistrict_name_en,lgd_village_code,village_name_en\n'
        '36,Telangana,501,,4324,Boath,569681,Pardi\n',
        encoding='utf-8',
    )

    result = LocationImportService().import_csv(str(csv_path), source_name='blank-test')

    assert result.batch.status == LocationImportBatch.Status.FAILED
    assert 'district_name_en is required' in result.batch.failed_row_details[0]['errors']
    assert not Village.objects.exists()


@pytest.mark.django_db
def test_location_import_dry_run_writes_no_database_rows(tmp_path):
    csv_path = tmp_path / 'locations.csv'
    csv_path.write_text(
        'lgd_state_code,state_name_en,lgd_district_code,district_name_en,lgd_subdistrict_code,subdistrict_name_en,lgd_village_code,village_name_en\n'
        '36,Telangana,501,Adilabad,4324,Boath,569681,Pardi\n',
        encoding='utf-8',
    )

    result = LocationImportService().import_csv(str(csv_path), source_name='dry-run-lgd', dry_run=True)

    assert result.batch._state.adding is True
    assert result.batch.status == LocationImportBatch.Status.DRY_RUN
    assert not LocationImportBatch.objects.exists()
    assert not Village.objects.exists()


@pytest.mark.django_db
def test_location_import_is_idempotent_by_lgd_codes(tmp_path):
    csv_path = tmp_path / 'locations.csv'
    csv_path.write_text(
        'lgd_state_code,state_name_en,lgd_district_code,district_name_en,lgd_subdistrict_code,subdistrict_name_en,lgd_village_code,village_name_en\n'
        '36,Telangana,501,Adilabad,4324,Boath,569681,Pardi\n',
        encoding='utf-8',
    )

    first = LocationImportService().import_csv(str(csv_path), source_name='idempotent-test')
    second = LocationImportService().import_csv(str(csv_path), source_name='idempotent-test')

    assert first.created['villages'] == 1
    assert second.created == {'states': 0, 'districts': 0, 'subdistricts': 0, 'villages': 0, 'aliases': 0}
    assert Village.objects.count() == 1


@pytest.mark.django_db
def test_import_locations_command_fails_on_validation_errors(tmp_path):
    csv_path = tmp_path / 'locations.csv'
    csv_path.write_text(
        'lgd_state_code,state_name_en,lgd_district_code,district_name_en,lgd_subdistrict_code,subdistrict_name_en,lgd_village_code,village_name_en\n'
        '36,Telangana,501,Adilabad,4324,Boath,,Pardi\n',
        encoding='utf-8',
    )

    with pytest.raises(CommandError):
        call_command('import_locations', str(csv_path), source_name='invalid-command-test')

    assert not Village.objects.exists()


def test_transform_lgd_generates_importer_compatible_csv(tmp_path):
    input_dir = tmp_path / 'lgd'
    input_dir.mkdir()
    (input_dir / 'states.csv').write_text(
        'state_code,state_name_english,state_name_local,state_census2011_code,state_or_ut,last_updated\n'
        f'36,Telangana,{TELANGANA_TE},00,S,2025-07-17\n',
        encoding='utf-8',
    )
    (input_dir / 'Districts.csv').write_text(
        'state_code,state_name_english,state_name_local,state_census2011_code,district_code,district_name_english,district_name_local,district_census2011_code\n'
        f'36,Telangana,{TELANGANA_TE},00,501,Adilabad,{ADILABAD_TE},532\n',
        encoding='utf-8',
    )
    (input_dir / 'subdistricts.csv').write_text(
        'state_code,state_name_english,state_name_local,state_census2011_code,district_code,district_name_english,district_name_local,district_census2011_code,subdistrict_code,subdistrict_name_english,subdistrict_name_local,subdistrict_census2011_code,last_updated\n'
        f'36,Telangana,{TELANGANA_TE},00,501,Adilabad,{ADILABAD_TE},532,4324,Boath,{BOATH_TE},04324,2025-07-17\n',
        encoding='utf-8',
    )
    (input_dir / 'villages.csv').write_text(
        'villageCode,villageNameEnglish,villageNameLocal,villageCensus2011Code,subdistrictCode,subdistrictNameEnglish,subdistrictNameLocal,subdistrictCensus2011Code,districtCode,districtNameEnglish,districtNameLocal,districtCensus2011Code,stateCode,stateNameEnglish,stateNameLocal,stateCensus2011Code,data_gov_update_date\n'
        f'569681,Pardi,{PARDI_TE},569681,4324,Boath,{BOATH_TE},04324,501,Adilabad,{ADILABAD_TE},532,36,Telangana,{TELANGANA_TE},00,2025-07-17\n',
        encoding='utf-8',
    )
    output_path = tmp_path / 'varadhi_locations.csv'
    report_path = tmp_path / 'report.json'

    report = transform_lgd(input_dir, output_path, report_path)

    assert report.is_valid
    assert report.rows_written == 1
    generated = output_path.read_text(encoding='utf-8')
    assert 'lgd_village_code' in generated
    assert TELANGANA_TE in generated
    assert report_path.exists()


def test_transform_lgd_repairs_mojibake_local_names(tmp_path):
    input_dir = tmp_path / 'lgd'
    input_dir.mkdir()
    mojibake_telangana = TELANGANA_TE.encode('utf-8').decode('latin-1')
    (input_dir / 'states.csv').write_text(
        'state_code,state_name_english,state_name_local,state_census2011_code,state_or_ut,last_updated\n'
        f'36,Telangana,{mojibake_telangana},00,S,2025-07-17\n',
        encoding='utf-8',
    )
    (input_dir / 'Districts.csv').write_text(
        'state_code,state_name_english,state_name_local,state_census2011_code,district_code,district_name_english,district_name_local,district_census2011_code\n'
        f'36,Telangana,{mojibake_telangana},00,501,Adilabad,{mojibake_telangana},532\n',
        encoding='utf-8',
    )
    (input_dir / 'subdistricts.csv').write_text(
        'state_code,state_name_english,state_name_local,state_census2011_code,district_code,district_name_english,district_name_local,district_census2011_code,subdistrict_code,subdistrict_name_english,subdistrict_name_local,subdistrict_census2011_code,last_updated\n'
        f'36,Telangana,{mojibake_telangana},00,501,Adilabad,{mojibake_telangana},532,4324,Boath,{mojibake_telangana},04324,2025-07-17\n',
        encoding='utf-8',
    )
    (input_dir / 'villages.csv').write_text(
        'villageCode,villageNameEnglish,villageNameLocal,villageCensus2011Code,subdistrictCode,subdistrictNameEnglish,subdistrictNameLocal,subdistrictCensus2011Code,districtCode,districtNameEnglish,districtNameLocal,districtCensus2011Code,stateCode,stateNameEnglish,stateNameLocal,stateCensus2011Code,data_gov_update_date\n'
        f'569681,Pardi,{mojibake_telangana},569681,4324,Boath,{mojibake_telangana},04324,501,Adilabad,{mojibake_telangana},532,36,Telangana,{mojibake_telangana},00,2025-07-17\n',
        encoding='utf-8',
    )
    output_path = tmp_path / 'varadhi_locations.csv'

    report = transform_lgd(input_dir, output_path)

    assert report.is_valid
    assert TELANGANA_TE in output_path.read_text(encoding='utf-8')
    assert mojibake_telangana not in output_path.read_text(encoding='utf-8')


def test_transform_lgd_canonicalizes_conflicting_district_codes_by_majority(tmp_path):
    input_dir = tmp_path / 'lgd'
    input_dir.mkdir()
    (input_dir / 'states.csv').write_text(
        'state_code,state_name_english,state_name_local,state_census2011_code,state_or_ut,last_updated\n'
        f'36,Telangana,{TELANGANA_TE},00,S,2025-07-17\n',
        encoding='utf-8',
    )
    (input_dir / 'Districts.csv').write_text(
        'state_code,state_name_english,state_name_local,state_census2011_code,district_code,district_name_english,district_name_local,district_census2011_code\n'
        f'36,Telangana,{TELANGANA_TE},00,681,Jagitial,{ADILABAD_TE},532\n',
        encoding='utf-8',
    )
    (input_dir / 'subdistricts.csv').write_text(
        'state_code,state_name_english,state_name_local,state_census2011_code,district_code,district_name_english,district_name_local,district_census2011_code,subdistrict_code,subdistrict_name_english,subdistrict_name_local,subdistrict_census2011_code,last_updated\n'
        f'36,Telangana,{TELANGANA_TE},00,681,Jagitial,{ADILABAD_TE},532,4394,Mallapur,{BOATH_TE},04394,2025-07-17\n',
        encoding='utf-8',
    )
    (input_dir / 'villages.csv').write_text(
        'villageCode,villageNameEnglish,villageNameLocal,villageCensus2011Code,subdistrictCode,subdistrictNameEnglish,subdistrictNameLocal,subdistrictCensus2011Code,districtCode,districtNameEnglish,districtNameLocal,districtCensus2011Code,stateCode,stateNameEnglish,stateNameLocal,stateCensus2011Code,data_gov_update_date\n'
        f'1,One,{PARDI_TE},1,4394,Mallapur,{BOATH_TE},04394,681,Jagitial,{ADILABAD_TE},532,36,Telangana,{TELANGANA_TE},00,2025-07-17\n'
        f'2,Two,{PARDI_TE},2,4394,Mallapur,{BOATH_TE},04394,681,Jagitial,{ADILABAD_TE},532,36,Telangana,{TELANGANA_TE},00,2025-07-17\n'
        f'3,Three,{PARDI_TE},3,9999,Mallapur,{BOATH_TE},09999,508,Jagitial,{ADILABAD_TE},532,36,Telangana,{TELANGANA_TE},00,2025-07-17\n',
        encoding='utf-8',
    )
    output_path = tmp_path / 'varadhi_locations.csv'

    report = transform_lgd(input_dir, output_path)
    rows = list(csv.DictReader(output_path.open(encoding='utf-8')))

    assert report.is_valid
    assert report.hierarchy_rewrites == 2
    assert {row['lgd_district_code'] for row in rows} == {'681'}
    assert {row['lgd_subdistrict_code'] for row in rows} == {'4394'}


@pytest.fixture
def admin_api_client(db):
    from django.contrib.auth import get_user_model
    from rest_framework_simplejwt.tokens import AccessToken

    user = get_user_model().objects.create_user(
        email='location-admin@example.com',
        password='pass12345',
        full_name='Location Admin',
        is_staff=True,
        is_superuser=True,
        is_admin=True,
    )
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(user)}')
    return client


@pytest.mark.django_db
def test_admin_location_state_crud_and_disable(admin_api_client):
    create = admin_api_client.post(
        '/admin/api/locations/states/',
        {'name_en': 'Andhra Pradesh', 'slug': 'andhra-pradesh', 'code': 'AP', 'is_active': True},
        format='json',
    )
    assert create.status_code == 201, create.content
    state_id = create.json()['data']['id']

    patch = admin_api_client.patch(
        f'/admin/api/locations/states/{state_id}/',
        {'name_te': 'AP'},
        format='json',
    )
    assert patch.status_code == 200, patch.content
    assert patch.json()['data']['name_te'] == 'AP'

    disable = admin_api_client.post(f'/admin/api/locations/states/{state_id}/disable/')
    assert disable.status_code == 200, disable.content
    assert disable.json()['data']['is_active'] is False


@pytest.mark.django_db
def test_admin_location_import_validate(admin_api_client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    uploaded = SimpleUploadedFile(
        'locations.csv',
        b'state_name_en,district_name_en,subdistrict_name_en,village_name_en\nTelangana,Suryapet,Mothey,Kesaram\n',
        content_type='text/csv',
    )
    response = admin_api_client.post('/admin/api/locations/imports/validate/', {'file': uploaded}, format='multipart')
    assert response.status_code == 200, response.content
    assert response.json()['data']['total_rows'] == 1


@pytest.mark.django_db
def test_admin_location_aliases_list_returns_target_fields(admin_api_client):
    state = State.objects.create(name_en='Telangana', slug='telangana-alias-api')
    district = District.objects.create(state=state, name_en='Hyderabad', slug='hyderabad-alias-api')
    alias = LocationAlias.objects.create(
        district=district,
        alias='Hyd',
        language=LocationAlias.Language.ENGLISH,
    )

    response = admin_api_client.get('/admin/api/locations/aliases/')

    assert response.status_code == 200, response.content
    rows = response.json()['data']
    assert len(rows) == 1
    assert rows[0]['id'] == str(alias.id)
    assert rows[0]['alias'] == 'Hyd'
    assert rows[0]['target_type'] == 'district'
    assert rows[0]['target_id'] == str(district.id)
    assert rows[0]['target_name'] == 'Hyderabad'


@pytest.mark.django_db
def test_admin_location_aliases_empty_list_does_not_crash(admin_api_client):
    response = admin_api_client.get('/admin/api/locations/aliases/')

    assert response.status_code == 200, response.content
    assert response.json()['data'] == []
