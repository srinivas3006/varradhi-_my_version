"""Host capability v1: real ORM/API tests, isolated fixtures only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4
import json
import os
from pathlib import Path

import pytest
from django.core.cache import cache
from django.db import close_old_connections, connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.ads.decision import AdDecisionEngine
from apps.ads.models import (AdBanner, AdCampaign, AdCampaignDailyDelivery, AdCreativeVariant,
                            AdDeliveryEvent, AdExposure, AdInvoice, AdPayment, Advertiser, AdvertisementArea)
from apps.ads.serializers import AdDecisionRequestSerializer
from apps.ads.services import AdService
from apps.ads.tracking import issue_exposures

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clean_cache():
    cache.clear()
    yield
    cache.clear()


def make(fmt='banner', **kwargs):
    return AdBanner.objects.create(title='Isolated host test', ad_type=fmt, placement_zone='video_feed',
        image_url='https://example.invalid/image.jpg', video_url='https://example.invalid/video.mp4',
        destination_url='https://example.invalid/base', display_frequency=kwargs.pop('display_frequency', 1), **kwargs)


def campaign(**changes):
    values=dict(advertiser=Advertiser.objects.create(name='Isolated fixture'), name='Capability test',
        status='active', approved_at=timezone.now(), start_date=timezone.now()-timedelta(days=1),
        end_date=timezone.now()+timedelta(days=1), require_payment=False, pacing='asap')
    return AdCampaign.objects.create(**(values | changes))


def decision(device='fixture-device', **changes):
    payload={'tracking_version':2, 'placement_zone':'video_feed', 'slot':'reels_inline',
             'content_index':6, 'supported_ad_types':['video','banner'], 'limit':1} | changes
    return APIClient().post('/api/v1/ads/decision/',payload,format='json',HTTP_X_DEVICE_ID=device)


@pytest.mark.parametrize('values', [['banner'], ['video','banner'], list(AdBanner.AdType.values), ['banner','banner','video']])
def test_valid_lists_are_deduplicated_in_first_seen_order(values):
    s=AdDecisionRequestSerializer(data={'supported_ad_types':values})
    assert s.is_valid(),s.errors
    assert s.validated_data['supported_ad_types']==list(dict.fromkeys(values))


@pytest.mark.parametrize('values', [None, [], 'banner', 1, True, {}, ['unknown'], ['VIDEO'], [None], [1], [['banner']], ['banner']*13])
def test_invalid_capabilities_return_standard_field_error_without_exposure(values):
    make()
    r=decision(supported_ad_types=values)
    assert r.status_code==400,r.content
    assert 'supported_ad_types' in r.json()['errors']['details']
    assert not AdExposure.objects.exists() and not AdDeliveryEvent.objects.exists()


@pytest.mark.parametrize('value', ['banner','video'])
def test_both_nonblank_selectors_are_rejected_even_if_they_overlap(value):
    r=decision(ad_type=value)
    assert r.status_code==400 and 'supported_ad_types' in r.json()['errors']['details']
    assert not AdExposure.objects.exists()


def test_blank_legacy_type_is_omission():
    make()
    assert decision(ad_type='').json()['data']['should_show'] is True


@pytest.mark.parametrize('version', [1,2])
@pytest.mark.parametrize('single', [False,True])
def test_unchanged_legacy_requests_without_capability_field(version,single):
    make('video');make('banner')
    payload={'tracking_version':version,'placement_zone':'video_feed','limit':10}
    if single:payload['ad_type']='banner'
    r=APIClient().post('/api/v1/ads/decision/',payload,format='json',HTTP_X_DEVICE_ID='legacy-fixture')
    assert r.status_code==200,r.content
    assert {a['ad_type'] for a in r.json()['data']['ads']}==({'banner'} if single else {'video','banner'})


def test_incompatible_high_rank_never_reaches_ranker_or_reserves_shared_capacity():
    c=campaign(impression_goal=1)
    bad=make('three_d',campaign=c,impression_count=100,click_count=100)
    good=make('banner',campaign=c)
    assert AdService.get_active_ads('video_feed',tracking_version=2)[0].pk==bad.pk
    with patch.object(AdDecisionEngine,'selected_ads',wraps=AdDecisionEngine.selected_ads) as rank:
        r=decision()
    assert r.status_code==200,r.content
    assert [a['id'] for a in r.json()['data']['ads']]==[str(good.pk)]
    assert {a.pk for a in rank.call_args.args[0]}=={good.pk}
    assert not AdExposure.objects.filter(ad=bad).exists()
    assert AdExposure.objects.filter(ad=good,campaign=c).count()==1
    assert not AdDeliveryEvent.objects.exists()
    c.refresh_from_db();assert c.delivered_impressions==0


@pytest.mark.parametrize('kind', ['no_inventory','incompatible','other_zone','expired','future','inactive','geography'])
def test_ineligible_candidates_produce_existing_empty_contract_without_offers(kind):
    if kind!='no_inventory':
        changes={}
        if kind=='other_zone':changes['placement_zone']='feed'
        if kind=='expired':changes['end_date']=timezone.now()-timedelta(seconds=1)
        if kind=='future':changes['start_date']=timezone.now()+timedelta(days=1)
        if kind=='inactive':changes['is_active']=False
        if kind=='geography':changes.update(target_scope='area',area=AdvertisementArea.objects.create(name='Other',state='Other'))
        # make() owns the default zone; override explicitly for this test.
        zone=changes.pop('placement_zone',None)
        ad=make('poster' if kind=='incompatible' else 'banner',**changes)
        if zone:AdBanner.objects.filter(pk=ad.pk).update(placement_zone=zone)
    r=decision(state='Telangana')
    assert r.status_code==200,r.content
    data=r.json()['data']
    assert data['should_show'] is False and data['ads']==[] and data['reason']=='no_eligible_ads'
    assert not AdExposure.objects.exists() and not AdDeliveryEvent.objects.exists()


@pytest.mark.parametrize('frequency',[1,2,3,5,7,10])
def test_frequency_convention_and_negative_reason_unchanged(frequency):
    ad=make(display_frequency=frequency)
    for i in [0,1,2,3,5,7,10,None]:
        r=decision(content_index=i)
        due=i is None or frequency==1 or i>0 and i%frequency==0
        assert r.json()['data']['should_show'] is due
        assert r.json()['data']['reason']==('matched' if due else 'frequency_not_due')
    assert not AdDeliveryEvent.objects.filter(ad=ad).exists()


@pytest.mark.parametrize('constraint',['language','category','excluded_category'])
def test_managed_content_constraints_still_reject_unknown_and_wrong_values(constraint):
    params={'languages':['te']} if constraint=='language' else {'categories':['sports']} if constraint=='category' else {'excluded_categories':['politics']}
    make(campaign=campaign(**params))
    assert decision().json()['data']['ads']==[]
    wrong={'language':'en'} if constraint=='language' else {'category':'politics'}
    assert decision(**wrong).json()['data']['ads']==[]
    right={'language':'te'} if constraint=='language' else {'category':'sports'}
    assert decision(**right).json()['data']['should_show'] is True


@pytest.mark.parametrize('state',['complimentary','funded','unfunded','paused','daily','lifetime','even','asap'])
def test_campaign_eligibility_and_capacity_unchanged(state):
    c=campaign(require_payment=state in ['funded','unfunded'],contracted_amount=Decimal('10'),
        impression_goal=10 if state=='even' else 0,pacing='even' if state=='even' else 'asap')
    make(campaign=c)
    if state=='funded':
        inv=AdInvoice.objects.create(campaign=c,number=str(uuid4()),amount=10)
        AdPayment.objects.create(invoice=inv,reference=str(uuid4()),amount=10)
    if state=='paused':c.status='paused';c.save(update_fields=['status'])
    if state=='daily':
        c.daily_impression_goal=1;c.save(update_fields=['daily_impression_goal'])
        AdCampaignDailyDelivery.objects.create(campaign=c,date=timezone.localdate(),impressions=1)
    if state=='lifetime':c.impression_goal=1;c.delivered_impressions=1;c.save(update_fields=['impression_goal','delivered_impressions'])
    r=decision()
    assert r.status_code==200,r.content
    assert r.json()['data']['should_show'] is (state in ['complimentary','funded','even','asap'])


@pytest.mark.parametrize('hourly',[True,False])
def test_actor_caps_use_durable_impressions_with_capability_filter(settings,hourly):
    settings.ADS_FREQUENCY_HOURLY_CAP=1 if hourly else 100
    ad=make(daily_max_impressions_per_user=100 if hourly else 1)
    row=decision().json()['data']['ads'][0]
    r=APIClient().post('/api/v1/ads/event/',{'ad_id':str(ad.pk),'exposure_id':row['tracking']['exposure_id'],'event_type':'impression'},format='json',HTTP_X_DEVICE_ID='fixture-device')
    assert r.status_code==200,r.content
    assert decision().json()['data']['ads']==[]
    assert decision(device='another-fixture').json()['data']['should_show'] is True


def test_cache_does_not_reuse_format_set_or_stale_format_status_zone_or_deleted_rows():
    a=make('banner');b=make('video')
    assert decision(supported_ad_types=['banner']).json()['data']['ads'][0]['id']==str(a.pk)
    assert decision(supported_ad_types=['video']).json()['data']['ads'][0]['id']==str(b.pk)
    # No cache invalidation signal: current DB filters must still protect hits.
    AdBanner.objects.filter(pk=a.pk).update(ad_type='poster')
    assert decision(supported_ad_types=['banner']).json()['data']['ads']==[]
    AdBanner.objects.filter(pk=b.pk).update(placement_zone='feed')
    assert decision(supported_ad_types=['video']).json()['data']['ads']==[]
    AdBanner.objects.filter(pk=a.pk).update(ad_type='banner',is_active=False)
    assert decision(supported_ad_types=['banner']).json()['data']['ads']==[]
    AdBanner.all_objects.filter(pk=a.pk).update(deleted_at=timezone.now())
    assert decision(supported_ad_types=['banner']).json()['data']['ads']==[]


@pytest.mark.parametrize('change',['format','zone'])
def test_concurrent_edit_rechecked_inside_issuance_lock(change):
    c=campaign(impression_goal=1)
    ad=make(campaign=c)
    changes={'ad_type':'poster'} if change=='format' else {'placement_zone':'feed'}
    AdBanner.objects.filter(pk=ad.pk).update(**changes)
    assert issue_exposures([ad],'actor',placement_zone='video_feed',ad_types=['banner'])=={}
    assert not AdExposure.objects.exists()


@pytest.mark.parametrize('change',['format','zone'])
def test_api_rechecks_capabilities_after_selection_before_reserving(change):
    ad=make(campaign=campaign(impression_goal=1))
    def edited(rows,actor,**kwargs):
        AdBanner.objects.filter(pk=ad.pk).update(**({'ad_type':'poster'} if change=='format' else {'placement_zone':'feed'}))
        return issue_exposures(rows,actor,**kwargs)
    with patch('apps.ads.tracking.issue_exposures',side_effect=edited):r=decision()
    assert r.status_code==200 and r.json()['data']['reason']=='capacity_unavailable'
    assert r.json()['data']['ads']==[] and not AdExposure.objects.exists()


def test_variant_and_duplicate_render_viewability_click_and_expiry_unchanged():
    c=campaign();ad=make(campaign=c)
    v=AdCreativeVariant.objects.create(ad=ad,name='Selected',status='approved',image_url='https://example.invalid/selected.jpg',destination_url='https://example.invalid/bound')
    row=decision().json()['data']['ads'][0];eid=row['tracking']['exposure_id']
    assert row['image_url']==v.image_url and row['destination_url']==v.destination_url
    assert row['tracking']['variant_id']==str(v.pk)
    assert AdExposure.objects.get(pk=eid).variant_id==v.pk
    client=APIClient()
    def event(kind,**extra):return client.post('/api/v1/ads/event/',{'ad_id':str(ad.pk),'exposure_id':eid,'event_type':kind,**extra},format='json',HTTP_X_DEVICE_ID='fixture-device')
    assert event('impression').json()['data']['recorded'] is True
    assert event('impression').json()['data']['recorded'] is False
    assert event('viewability',visible_fraction=.5,visible_duration_ms=1000).status_code==200
    r=client.post('/api/v1/ads/click-through/',{'exposure_id':eid},format='json',HTTP_X_DEVICE_ID='fixture-device')
    assert r.status_code==200 and r.json()['data']['destination_url']==v.destination_url
    ad.refresh_from_db();c.refresh_from_db()
    assert ad.impression_count==c.delivered_impressions==1
    AdExposure.objects.filter(pk=eid).update(expires_at=timezone.now()-timedelta(seconds=1))
    assert event('impression').status_code==400


def test_current_filtered_orm_query_and_query_plan_are_recorded():
    make();make('poster')
    with CaptureQueriesContext(connection) as q:
        AdService.decide_ads_for_slot(placement_zone='video_feed',supported_ad_types=['banner'],tracking_version=2)
    sql=[r['sql'] for r in q.captured_queries if '"ad_banners"' in r['sql']]
    assert any('"ad_type" IN' in s for s in sql)
    filtered=next(s for s in sql if '"ad_type" IN' in s)
    with connection.cursor() as cursor:
        prefix = 'EXPLAIN (FORMAT JSON) ' if connection.vendor == 'postgresql' else 'EXPLAIN QUERY PLAN '
        cursor.execute(prefix + filtered)
        plan=cursor.fetchall()
    if os.environ.get('AD_CAPABILITY_EVIDENCE_DIR'):
        filename = 'postgresql-query-plan.json' if connection.vendor == 'postgresql' else 'sqlite-query-plan.json'
        (Path(os.environ['AD_CAPABILITY_EVIDENCE_DIR'])/filename).write_text(json.dumps({
            'engine':connection.vendor,'scope':'isolated fixture workload, not production throughput',
            'captured_query_count':len(q.captured_queries),'filtered_sql':filtered,'plan':plan},indent=2))


def test_capture_actual_isolated_contract_responses():
    make()
    success=decision();empty=decision(supported_ad_types=['poster']);invalid=decision(supported_ad_types=[])
    assert [success.status_code,empty.status_code,invalid.status_code]==[200,200,400]
    assert not AdDeliveryEvent.objects.exists()
    if os.environ.get('AD_CAPABILITY_EVIDENCE_DIR'):
        (Path(os.environ['AD_CAPABILITY_EVIDENCE_DIR'])/'api-response-examples.json').write_text(json.dumps({
            'provenance':'Actual isolated in-process SQLite test responses; fixture IDs are NOT live delivery proof',
            'success':success.json(),'empty':empty.json(),'invalid_empty_list':invalid.json()},indent=2))


@pytest.mark.django_db(transaction=True)
def test_postgres_concurrent_compatible_offers_do_not_oversubscribe_shared_goal():
    if connection.vendor!='postgresql':pytest.skip('PostgreSQL row-lock acceptance required; SQLite cannot establish concurrency guarantees')
    c=campaign(impression_goal=1)
    make('poster',campaign=c,impression_count=100,click_count=100);make('banner',campaign=c);make('video',campaign=c)
    def worker(i):
        close_old_connections()
        try:return decision(device=f'concurrent-fixture-{i}').status_code
        finally:close_old_connections()
    with ThreadPoolExecutor(max_workers=2) as pool:assert list(pool.map(worker,range(2)))==[200,200]
    rows=AdExposure.objects.filter(campaign=c)
    assert rows.count()==1 and rows.get().ad.ad_type in ['banner','video']
