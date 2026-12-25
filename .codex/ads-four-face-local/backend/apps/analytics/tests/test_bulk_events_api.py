import pytest
from rest_framework.test import APIClient


@pytest.mark.django_db
def test_bulk_analytics_event_ingest_accepts_offline_batches(monkeypatch):
    calls = []

    def fake_enqueue(*, data, user=None):
        calls.append((data, user))

    monkeypatch.setattr('apps.analytics.services.AnalyticsEventService.enqueue_event', fake_enqueue)

    response = APIClient().post(
        '/api/v1/analytics/events/bulk/',
        {
            'events': [
                {'event_type': 'feed_refresh', 'session_id': 'offline-session', 'metadata': {'mode': 'lite'}},
                {'event_type': 'search_query', 'session_id': 'offline-session', 'metadata': {'q': 'suryapet'}},
            ]
        },
        format='json',
    )

    assert response.status_code == 202, response.content
    assert response.json()['data']['accepted_count'] == 2
    assert len(calls) == 2
