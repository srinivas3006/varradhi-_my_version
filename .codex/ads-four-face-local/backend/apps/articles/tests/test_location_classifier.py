import pytest

from apps.articles.location_classifier import classify_text


def test_english_district_detection():
    res = classify_text('Hyderabad man wins', 'Local event in Hyderabad', 'Details')
    assert res['district'] == 'Hyderabad'
    assert res['state'] in ('Telangana', 'Andhra Pradesh')
    assert res['is_regional']


def test_telugu_keyword_detection():
    # Telugu word for Telangana present
    res = classify_text('పోలీసుల ఇటువంటి ఘటన', 'తెలంగాణలో ఘటన', 'వివరాలు')
    assert res['is_regional']
    assert res['state'] == 'Telangana'


def test_andhra_detection_by_city():
    res = classify_text('Guntur farmer protest', 'Guntur district', 'content')
    assert res['district'] == 'Guntur'
    assert res['state'] == 'Andhra Pradesh'
