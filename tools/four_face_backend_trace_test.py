"""Synthetic PostgreSQL/APIClient evidence; never a production delivery test."""
from datetime import timedelta
import json
import os
from pathlib import Path
import pytest
from django.utils import timezone
from rest_framework.test import APIClient
from apps.ads.models import AdCampaign, Advertiser, AdDeliveryEvent, AdExposure
from apps.ads.tests.test_four_faces import cube, operator, decision  # noqa: F401

pytestmark = pytest.mark.django_db

def test_isolated_four_face_ledger_trace(cube, operator):
    campaign = AdCampaign.objects.create(advertiser=Advertiser.objects.create(name='SYNTHETIC FOUR FACE'),
        name='NON BILLABLE LOCAL ACCEPTANCE', status='active', approved_at=timezone.now(),
        start_date=timezone.now()-timedelta(days=1), end_date=timezone.now()+timedelta(days=1),
        require_payment=False, pacing='asap', impression_goal=2)
    cube.campaign = campaign
    cube.save()
    trace = []
    def record(path, payload, response):
        trace.append({'timestamp': timezone.localtime().isoformat(), 'method': 'POST',
            'path': path, 'request': payload, 'status': response.status_code, 'response': response.json()})
        return response
    payload = {'placement_zone':'feed', 'tracking_version':2, 'ad_type':'three_d',
               'supports_four_face_3d':True, 'content_index':1, 'limit':1}
    client = APIClient()
    response = record('/api/v1/ads/decision/', payload,
        client.post('/api/v1/ads/decision/', payload, format='json', HTTP_X_DEVICE_ID='four-face-phone'))
    assert response.status_code == 200
    row = response.json()['data']['ads'][0]
    exposure = row['tracking']['exposure_id']
    assert AdDeliveryEvent.objects.count() == 0
    event = {'ad_id':str(cube.pk), 'exposure_id':exposure, 'tracking_version':2,
             'placement_zone':'feed', 'event_type':'impression'}
    def send(values):
        return record('/api/v1/ads/event/', values, client.post('/api/v1/ads/event/', values,
            format='json', HTTP_X_DEVICE_ID='four-face-phone'))
    assert send(event).json()['data']['recorded'] is True
    assert send(event).json()['data']['recorded'] is False
    assert send({**event,'event_type':'viewability','visible_fraction':.5,'visible_duration_ms':1000}).status_code == 200
    assert send({**event,'event_type':'click'}).status_code == 200
    assert send({**event,'event_type':'click'}).json()['data']['recorded'] is False
    campaign.refresh_from_db(); cube.refresh_from_db()
    counts = list(AdDeliveryEvent.objects.filter(exposure_id=exposure).values_list('event_type', flat=True))
    assert sorted(counts) == ['click','impression','viewability']
    assert campaign.delivered_impressions == campaign.daily_delivery.get().impressions == 1
    assert cube.impression_count == cube.verified_impression_count == cube.click_count == 1
    assert not campaign.invoices.exists()
    changed = operator.patch(f'/admin/api/ads/{cube.pk}/faces/right/',
        {'image_url':'https://example.com/new-right.png'}, format='json')
    assert changed.status_code == 200
    assert send(event).status_code == 400
    expired = AdExposure.objects.get(pk=exposure)
    expired.expires_at = timezone.now()-timedelta(seconds=1)
    expired.save(update_fields=['expires_at'])
    assert send(event).status_code == 400
    report = Path(os.environ['FOUR_FACE_REPORT'])
    (report/'isolated-api-ledger-trace.json').write_text(json.dumps({
        'transport':'Django APIClient against real isolated PostgreSQL; not TCP/native end-to-end',
        'campaign_id':str(campaign.pk),'ad_id':str(cube.pk),'exposure_id':str(exposure),
        'trace':trace,'ledger_events':counts,'campaign_impressions':campaign.delivered_impressions,
        'daily_impressions':campaign.daily_delivery.get().impressions,'invoices':0,
        'creative_change_rejected':True,'expired_rejected':True},indent=2))
