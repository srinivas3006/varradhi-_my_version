from unittest.mock import Mock
from uuid import uuid4

import pytest
from rest_framework.test import APIClient

from apps.analytics.models import AnalyticsEvent, UserInterestProfile
from apps.analytics.personalization import InterestProfileService
from apps.analytics.services import AnalyticsEventService
from apps.analytics.tasks import ingest_analytics_event

pytestmark = pytest.mark.django_db


def payload(**attrs):
    return AnalyticsEventService._serialize_payload(
        {'event_type': 'article_open', 'guest_id': 'retry-guest', **attrs})


def test_retry_after_profile_failure_keeps_one_event_and_one_profile_update(monkeypatch):
    data = payload()
    update = InterestProfileService.update_from_event
    def fail_after_profile_write(event):
        update(event)
        raise RuntimeError('simulated profile failure')
    monkeypatch.setattr(InterestProfileService, 'update_from_event', fail_after_profile_write)
    monkeypatch.setattr(ingest_analytics_event, 'retry', Mock(side_effect=RuntimeError('retry requested')))
    with pytest.raises(RuntimeError, match='retry requested'):
        ingest_analytics_event.run(data)
    assert AnalyticsEvent.objects.count() == 1
    assert AnalyticsEvent.objects.get().profile_processed_at is None
    assert not UserInterestProfile.objects.exists()
    monkeypatch.setattr(InterestProfileService, 'update_from_event', update)
    ingest_analytics_event.run(data)
    ingest_analytics_event.run(data)
    assert AnalyticsEvent.objects.count() == 1
    assert AnalyticsEvent.objects.get().profile_processed_at is not None
    assert UserInterestProfile.objects.get().total_events == 1


def test_old_queued_payload_gets_a_stable_key_for_repeated_attempts():
    data = {'event_type': 'article_open', 'guest_id': 'old-message'}
    ingest_analytics_event.run(data)
    ingest_analytics_event.run(data)
    assert AnalyticsEvent.objects.count() == 1


def test_separate_opens_are_not_collapsed():
    for _ in range(2):
        AnalyticsEventService.process_event(payload())
    assert AnalyticsEvent.objects.count() == 2
    assert UserInterestProfile.objects.get().total_events == 2


def test_optional_client_event_id_deduplicates_only_within_actor():
    client = APIClient()
    data = {'event_id': str(uuid4()), 'event_type': 'article_open', 'guest_id': 'guest-one'}
    for _ in range(2):
        response = client.post('/api/v1/analytics/events/', data, format='json')
        assert response.status_code == 202, response.content
    assert AnalyticsEvent.objects.count() == 1
    data['guest_id'] = 'guest-two'
    assert client.post('/api/v1/analytics/events/', data, format='json').status_code == 202
    assert AnalyticsEvent.objects.count() == 2


def test_publish_accepted_then_exception_and_sync_fallback_cannot_double_count(monkeypatch):
    queued = []
    def ambiguous_publish(data):
        queued.append(data)
        raise RuntimeError('broker acknowledgement lost')
    monkeypatch.setattr(ingest_analytics_event, 'delay', ambiguous_publish)
    AnalyticsEventService.enqueue_event(data={'event_type': 'article_open', 'guest_id': 'ambiguous'})
    ingest_analytics_event.run(queued[0])
    assert AnalyticsEvent.objects.count() == 1
    assert UserInterestProfile.objects.get().total_events == 1


def test_invalid_client_event_id_is_rejected():
    response = APIClient().post('/api/v1/analytics/events/',
        {'event_id': 'invalid', 'event_type': 'article_open', 'guest_id': 'guest'}, format='json')
    assert response.status_code == 400
    assert not AnalyticsEvent.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_parallel_duplicate_deliveries_apply_once():
    from concurrent.futures import ThreadPoolExecutor
    from django.db import close_old_connections, connection
    if connection.vendor != 'postgresql':
        pytest.skip('Requires PostgreSQL row-lock semantics.')
    data = payload()
    def process(_):
        close_old_connections()
        try:
            return AnalyticsEventService.process_event(dict(data)).pk
        finally:
            close_old_connections()
    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(process, range(2)))
    assert ids[0] == ids[1]
    assert AnalyticsEvent.objects.count() == 1
    assert UserInterestProfile.objects.get().total_events == 1
