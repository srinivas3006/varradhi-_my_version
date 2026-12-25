from unittest.mock import patch

from apps.accounts.geo_service import reverse_geocode


class DummyResult:
    def __init__(self, addr):
        self.raw = {'address': addr}


class DummyNominatim:
    def __init__(self, *args, **kwargs):
        pass

    def reverse(self, *args, **kwargs):
        # this will be monkeypatched per test
        return DummyResult({})


def _make_nominatim(addr):
    class Local(DummyNominatim):
        def reverse(self, *args, **kwargs):
            return DummyResult(addr)

    return Local


@patch('apps.accounts.geo_service._safe_import_geopy')
def test_case_1_telangana_village_hierarchy(mock_safe):
    addr = {
        'village': 'Kesaram',
        'county': 'Jajireddigudem',
        'state_district': 'Suryapet',
        'state': 'Telangana',
        'country': 'India',
    }
    mock_safe.return_value = _make_nominatim(addr)
    out = reverse_geocode(17.0, 79.0)
    assert out['village'] == 'Kesaram'
    assert out['subdistrict'] == 'Jajireddigudem'
    assert out['district'] == 'Suryapet'
    assert out['state'] == 'Telangana'


@patch('apps.accounts.geo_service._safe_import_geopy')
def test_case_2_thungagudem_hierarchy(mock_safe):
    addr = {
        'village': 'Thungagudem',
        'county': 'Jajireddigudem',
        'state_district': 'Suryapet',
        'state': 'Telangana',
    }
    mock_safe.return_value = _make_nominatim(addr)
    out = reverse_geocode(17.0, 79.0)
    assert out['village'] == 'Thungagudem'
    assert out['subdistrict'] == 'Jajireddigudem'
    assert out['district'] == 'Suryapet'


@patch('apps.accounts.geo_service._safe_import_geopy')
def test_case_3_hyderabad_urban(mock_safe):
    addr = {
        'city': 'Hyderabad',
        'state_district': 'Hyderabad',
        'state': 'Telangana',
    }
    mock_safe.return_value = _make_nominatim(addr)
    out = reverse_geocode(17.0, 78.4)
    assert out['city'] == 'Hyderabad'
    assert out['district'] == 'Hyderabad'
    assert out['state'] == 'Telangana'


@patch('apps.accounts.geo_service._safe_import_geopy')
def test_case_4_suffix_cleanup(mock_safe):
    addr = {
        'county': 'Jajireddigudem mandal',
        'state_district': 'Suryapet district',
    }
    mock_safe.return_value = _make_nominatim(addr)
    out = reverse_geocode(17.0, 79.0)
    assert out['subdistrict'] == 'Jajireddigudem'
    assert out['district'] == 'Suryapet'
