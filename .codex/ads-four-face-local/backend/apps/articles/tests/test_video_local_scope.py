import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.articles.models import NewsVideo


pytestmark = pytest.mark.django_db


def _video(title, *, video_id, is_short=False, state='', district='', city='', subdistrict='', village='', published_at=None, video_priority=0, coverage_level=NewsVideo.CoverageLevel.GLOBAL):
    return NewsVideo.objects.create(
        title=title,
        youtube_video_id=video_id,
        youtube_url=f'https://youtube.com/watch?v={video_id}',
        thumbnail_url='https://cdn.varadhi.example.com/thumb.jpg',
        channel_name='VARADHI',
        published_at=published_at or timezone.now(),
        is_short=is_short,
        video_priority=video_priority,
        state=state,
        district=district,
        city=city,
        subdistrict=subdistrict,
        village=village,
        coverage_level=coverage_level,
        language='te',
    )


def _items(response):
    assert response.status_code == 200
    data = response.json()['data']
    return data.get('results') if isinstance(data, dict) else data


def test_video_feed_main_includes_legacy_no_location_video():
    _video('Legacy video', video_id='legacy00001')

    items = _items(APIClient().get('/api/v1/articles/video-feed/'))

    assert any(item['youtube_video_id'] == 'legacy00001' for item in items)


def test_video_feed_local_returns_only_matching_location():
    _video('Suryapet video', video_id='suryapet001', state='Telangana', district='Suryapet')
    _video('Hyderabad video', video_id='hyderabad01', state='Telangana', district='Hyderabad')
    _video('Legacy video', video_id='legacy00002')

    items = _items(APIClient().get('/api/v1/articles/video-feed/', {
        'scope': 'local',
        'state': ' telangana ',
        'district': 'SURYAPET',
    }))

    assert [item['youtube_video_id'] for item in items] == ['suryapet001']


def test_video_feed_local_empty_when_no_location_match():
    _video('Suryapet video', video_id='suryapet002', state='Telangana', district='Suryapet')

    items = _items(APIClient().get('/api/v1/articles/video-feed/', {
        'scope': 'local',
        'state': 'Telangana',
        'district': 'Kodad',
    }))

    assert items == []


def test_shorts_feed_local_uses_same_location_rule():
    _video('Suryapet short', video_id='suryshort01', is_short=True, state='Telangana', district='Suryapet')
    _video('Hyderabad short', video_id='hydshort001', is_short=True, state='Telangana', district='Hyderabad')
    _video('Legacy short', video_id='legacyshort', is_short=True)

    items = _items(APIClient().get('/api/v1/articles/shorts-feed/', {
        'scope': 'local',
        'state': 'Telangana',
        'district': 'Suryapet',
    }))

    assert [item['youtube_video_id'] for item in items] == ['suryshort01']


def test_shorts_feed_orders_latest_published_first_even_when_old_item_has_higher_priority():
    now = timezone.now()
    _video(
        'Old high priority short',
        video_id='oldpriority1',
        is_short=True,
        published_at=now - timezone.timedelta(days=2),
        video_priority=5500,
    )
    _video(
        'Today lower priority short',
        video_id='todayshort01',
        is_short=True,
        published_at=now,
        video_priority=500,
    )

    items = _items(APIClient().get('/api/v1/articles/shorts-feed/'))

    assert [item['youtube_video_id'] for item in items[:2]] == ['todayshort01', 'oldpriority1']


def test_video_feed_main_respects_coverage_level_audience():
    _video('Global video', video_id='globalvid01', coverage_level=NewsVideo.CoverageLevel.GLOBAL)
    _video('Telangana video', video_id='statevid001', state='Telangana', coverage_level=NewsVideo.CoverageLevel.STATE)
    _video('Suryapet district video', video_id='district001', state='Telangana', district='Suryapet', coverage_level=NewsVideo.CoverageLevel.DISTRICT)
    _video('Kesaram local video', video_id='localvid001', state='Telangana', district='Suryapet', village='Kesaram', coverage_level=NewsVideo.CoverageLevel.LOCAL)
    _video('Hidden Hyderabad video', video_id='hiddenhyd01', state='Telangana', district='Hyderabad', coverage_level=NewsVideo.CoverageLevel.DISTRICT)

    items = _items(APIClient().get('/api/v1/articles/video-feed/', {
        'state': 'Telangana',
        'district': 'Suryapet',
        'village': 'Kesaram',
        'page_size': 20,
    }))

    ids = {item['youtube_video_id'] for item in items}
    assert {'globalvid01', 'statevid001', 'district001', 'localvid001'} <= ids
    assert 'hiddenhyd01' not in ids


def test_video_feed_main_without_location_hides_regional_coverage():
    _video('Global video', video_id='globalvid02', coverage_level=NewsVideo.CoverageLevel.GLOBAL)
    _video('Telangana video', video_id='statevid002', state='Telangana', coverage_level=NewsVideo.CoverageLevel.STATE)
    _video('Suryapet district video', video_id='district002', state='Telangana', district='Suryapet', coverage_level=NewsVideo.CoverageLevel.DISTRICT)

    items = _items(APIClient().get('/api/v1/articles/video-feed/', {'page_size': 20}))

    assert [item['youtube_video_id'] for item in items] == ['globalvid02']


def test_shorts_feed_main_respects_coverage_level_audience():
    _video('Global short', video_id='globalsho1', is_short=True, coverage_level=NewsVideo.CoverageLevel.GLOBAL)
    _video('Suryapet short', video_id='districtsh', is_short=True, state='Telangana', district='Suryapet', coverage_level=NewsVideo.CoverageLevel.DISTRICT)
    _video('Hyderabad short', video_id='hiddensh01', is_short=True, state='Telangana', district='Hyderabad', coverage_level=NewsVideo.CoverageLevel.DISTRICT)

    items = _items(APIClient().get('/api/v1/articles/shorts-feed/', {
        'state': 'Telangana',
        'district': 'Suryapet',
        'page_size': 20,
    }))

    ids = {item['youtube_video_id'] for item in items}
    assert {'globalsho1', 'districtsh'} <= ids
    assert 'hiddensh01' not in ids
