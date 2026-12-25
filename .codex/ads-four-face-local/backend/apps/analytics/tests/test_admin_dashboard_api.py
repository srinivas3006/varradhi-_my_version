from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.analytics.models import AnalyticsEvent
from apps.polls.models import Poll, UserVote


@pytest.mark.django_db
def test_admin_dashboard_returns_zero_filled_live_daily_trend(django_user_model):
    admin = django_user_model.objects.create_user(
        email='analytics-dashboard-admin@example.com',
        password='pass12345',
        full_name='Analytics Admin',
        is_admin=True,
    )
    now = timezone.now()
    yesterday = now - timedelta(days=1)
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.ARTICLE_OPEN,
        occurred_at=now,
    )
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.ARTICLE_OPEN,
        occurred_at=yesterday,
    )
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.BOOKMARK,
        occurred_at=now,
    )
    poll = Poll.objects.create(question='Daily analytics?', option_a='Yes', option_b='No')
    UserVote.objects.create(poll=poll, voter_key='analytics-dashboard-device', choice='a')

    client = APIClient()
    client.force_authenticate(admin)
    response = client.get('/admin/api/analytics/dashboard/?days=3')

    assert response.status_code == 200, response.content
    payload = response.json()['data']
    assert payload['period_days'] == 3
    assert len(payload['daily']) == 3
    assert [row['date'] for row in payload['daily']] == [
        (timezone.localdate() - timedelta(days=2)).isoformat(),
        (timezone.localdate() - timedelta(days=1)).isoformat(),
        timezone.localdate().isoformat(),
    ]
    assert payload['daily'][0] == {
        'date': (timezone.localdate() - timedelta(days=2)).isoformat(),
        'views': 0,
        'bookmarks': 0,
        'poll_votes': 0,
    }
    assert payload['content'] == {'views': None, 'bookmarks': None, 'poll_votes': None}
    assert payload['daily'][-1]['views'] == 1
    assert payload['daily'][-1]['bookmarks'] == 1
    assert payload['daily'][-1]['poll_votes'] == 1


@pytest.mark.django_db
def test_admin_dashboard_excludes_events_outside_requested_period(django_user_model):
    admin = django_user_model.objects.create_user(
        email='analytics-dashboard-range@example.com',
        password='pass12345',
        full_name='Analytics Admin',
        is_admin=True,
    )
    AnalyticsEvent.objects.create(
        event_type=AnalyticsEvent.EventType.ARTICLE_OPEN,
        occurred_at=timezone.now() - timedelta(days=3),
    )

    client = APIClient()
    client.force_authenticate(admin)
    response = client.get('/admin/api/analytics/dashboard/?days=3')

    assert response.status_code == 200, response.content
    payload = response.json()['data']
    assert all(row['views'] == 0 for row in payload['daily'])
