"""Synthetic actor-cap incident reproduction; isolated test PostgreSQL only."""
from datetime import timedelta
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient
from apps.ads.models import AdBanner, AdDeliveryEvent

pytestmark = pytest.mark.django_db


def test_four_impressions_then_restart_suppression_and_hour_window_recovery(settings):
    assert connection.vendor == 'postgresql'
    assert connection.settings_dict['HOST'] == '127.0.0.1'
    assert connection.settings_dict['NAME'] == 'test_ads_four_face_acceptance'
    settings.ADS_FREQUENCY_HOURLY_CAP = 4
    settings.ADS_FREQUENCY_DAILY_CAP = 20
    cache.clear()
    now = timezone.now()
    ad = AdBanner.objects.create(title='Isolated cap reproduction', ad_type='banner',
        placement_zone='feed', image_url='https://synthetic.invalid/banner.png',
        destination_url='https://synthetic.invalid/shop', display_frequency=5)
    trace = []
    payload = dict(tracking_version=2, placement_zone='feed', ad_type='banner',
                   content_index=5, limit=1, slot='home_inline')
    def decide(label):
        # Every call uses a reconstructed client and the same installation header.
        response = APIClient().post('/api/v1/ads/decision/', payload, format='json',
            HTTP_X_DEVICE_ID='isolated-stable-incident-installation')
        assert response.status_code == 200, response.content
        trace.append(dict(label=label, timestamp=timezone.now().isoformat(),
            request=payload, response=response.json(), status=response.status_code))
        return response.json()['data']
    for cycle in range(4):
        offer = decide(f'eligible-refresh-{cycle+1}')['ads'][0]
        body = dict(ad_id=str(ad.pk), exposure_id=offer['tracking']['exposure_id'],
                    tracking_version=2, event_type='impression', placement_zone='feed')
        for duplicate in [False, True]:
            response = APIClient().post('/api/v1/ads/event/', body, format='json',
                HTTP_X_DEVICE_ID='isolated-stable-incident-installation')
            assert response.status_code == 200, response.content
            assert response.json()['data']['recorded'] is (not duplicate)
            trace.append(dict(timestamp=timezone.now().isoformat(), request=body,
                response=response.json(), status=200, duplicate=duplicate))
    assert AdDeliveryEvent.objects.filter(ad=ad, counts_impression=True).count() == 4
    for label in ['refresh-after-four', 'application-restart-same-installation']:
        suppressed = decide(label)
        assert suppressed['should_show'] is False and suppressed['ads'] == []
    # Controlled clock advancement, not a cap bypass or data/identity reset.
    with patch('apps.ads.decision.timezone.now', return_value=now+timedelta(hours=2)):
        assert decide('same-installation-after-hour-window')['should_show'] is True
    Path(os.environ['AD_INCIDENT_REPORT'], 'isolated-actor-cap-trace.json').write_text(json.dumps(dict(
        scope='Synthetic isolated PostgreSQL/APIClient; not production evidence',
        configured_hourly_cap=4, configured_daily_cap=20, ad_id=str(ad.pk),
        counted_impressions=4, duplicate_impressions_counted=0,
        same_identity_restart_remains_suppressed=True, recovers_after_hour_window=True,
        data_reset_used_for_recovery=False, trace=trace), indent=2))
    cache.clear()
