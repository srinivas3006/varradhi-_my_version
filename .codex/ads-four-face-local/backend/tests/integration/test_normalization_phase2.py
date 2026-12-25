from datetime import datetime

import pytest

from apps.articles.normalization import (
    normalize_feed_entry,
    normalize_gnews_item,
    normalize_newsapi_item,
    normalize_youtube_live_item,
    parse_article_datetime,
    parse_rss_published,
)


def test_newsapi_normalization_matches_legacy_shape():
    payload = {
        'title': 'NewsAPI Headline',
        'description': 'Short summary',
        'content': 'Full content',
        'urlToImage': 'https://img.example/news.jpg',
        'url': 'https://example.com/news',
        'source': {'name': 'Example News'},
        'publishedAt': '2026-05-30T10:00:00Z',
    }

    expected = {
        'title': 'NewsAPI Headline',
        'description': 'Short summary',
        'content': 'Full content',
        'urlToImage': 'https://img.example/news.jpg',
        'url': 'https://example.com/news',
        'source': {'name': 'Example News'},
        'publishedAt': '2026-05-30T10:00:00Z',
    }

    from apps.articles.tasks import _normalize_newsapi_item

    assert normalize_newsapi_item(payload) == expected
    assert _normalize_newsapi_item(payload) == expected


def test_gnews_normalization_matches_legacy_shape():
    payload = {
        'title': 'GNews Headline',
        'description': 'GNews summary',
        'content': 'GNews content',
        'image': 'https://img.example/gnews.jpg',
        'url': 'https://example.com/gnews',
        'source': {'name': 'GNews Source'},
        'published_at': '2026-05-30T11:00:00Z',
    }

    expected = {
        'title': 'GNews Headline',
        'description': 'GNews summary',
        'content': 'GNews content',
        'urlToImage': 'https://img.example/gnews.jpg',
        'url': 'https://example.com/gnews',
        'source': {'name': 'GNews Source'},
        'publishedAt': '2026-05-30T11:00:00Z',
    }

    from apps.articles.tasks import _normalize_gnews_item

    assert normalize_gnews_item(payload) == expected
    assert _normalize_gnews_item(payload) == expected


def test_rss_normalization_matches_legacy_shape_with_thumbnail():
    class Entry(dict):
        __getattr__ = dict.get

    entry = Entry({
        'title': ' RSS Title ',
        'summary': 'RSS summary',
        'content': [{'value': 'RSS content'}],
        'link': 'https://example.com/rss-item',
        'published': '2026-05-30T12:00:00',
        'media_thumbnail': [{'url': 'https://img.example/rss.jpg'}],
    })

    from apps.articles.rss_service import _normalize_feed_entry

    normalized = normalize_feed_entry(entry, source_name='RSS Source', language='te')

    assert normalized == _normalize_feed_entry(entry, source_name='RSS Source', language='te')
    assert normalized['title'] == 'RSS Title'
    assert normalized['summary'] == 'RSS summary'
    assert normalized['content'] == 'RSS content'
    assert normalized['thumbnail_url'] == 'https://img.example/rss.jpg'
    assert normalized['source_url'] == 'https://example.com/rss-item'
    assert normalized['source_name'] == 'RSS Source'
    assert normalized['language'] == 'te'
    assert normalized['published_at'] == datetime(2026, 5, 30, 12, 0, 0)


def test_youtube_normalization_matches_live_news_legacy_defaults():
    item = {
        'id': {'videoId': 'ci_vid_abc'},
        'snippet': {
            'title': '<b>LIVE</b> politics update https://example.com #tag',
            'description': 'First paragraph\n\nSecond paragraph',
            'channelTitle': '',
            'publishedAt': '2026-05-30T13:00:00Z',
            'thumbnails': {},
        },
    }

    normalized = normalize_youtube_live_item(item)

    assert normalized['youtube_video_id'] == 'ci_vid_abc'
    assert normalized['title'] == 'LIVE politics update'
    assert normalized['description'] == 'First paragraph'
    assert normalized['thumbnail_url'] == 'https://img.youtube.com/vi/ci_vid_abc/hqdefault.jpg'
    assert normalized['channel_name'] == 'Unknown'
    assert normalized['is_live'] is True
    assert normalized['published_at'] == '2026-05-30T13:00:00Z'
    assert normalized['provider'] == 'youtube'
    assert normalized['youtube_url'] == 'https://www.youtube.com/watch?v=ci_vid_abc'
    assert normalized['sort_order'] == 7


@pytest.mark.parametrize(
    ('raw', 'expected'),
    [
        ('2026-05-30T10:00:00Z', True),
        ('2026-05-30T10:00:00+05:30', True),
        ('not-a-date', False),
        ('', False),
        (None, False),
    ],
)
def test_date_parsing_edge_cases(raw, expected):
    parsed = parse_article_datetime(raw)
    assert bool(parsed) is expected


def test_rss_date_parsing_prefers_struct_time():
    class Entry(dict):
        __getattr__ = dict.get

    entry = Entry({'published_parsed': (2026, 5, 30, 14, 15, 16, 0, 0, 0)})

    assert parse_rss_published(entry) == datetime(2026, 5, 30, 14, 15, 16)


def test_missing_author_provider_and_malformed_payload_resilience():
    assert normalize_newsapi_item(None) == {}
    assert normalize_gnews_item('bad') == {}

    news = normalize_newsapi_item({'title': None, 'source': None})
    assert news['title'] == ''
    assert news['source'] == {'name': ''}
    assert news['urlToImage'] == ''

    rss = normalize_feed_entry({'title': '', 'link': ''}, source_name='', language=None)
    assert rss['title'] == 'Untitled'
    assert rss['source_name'] == ''
    assert rss['language'] == 'te'

    video = normalize_youtube_live_item({'id': {}, 'snippet': None})
    assert video['youtube_video_id'] == ''
    assert video['title'] == ''
    assert video['channel_name'] == 'Unknown'
    assert video['thumbnail_url'] == ''
