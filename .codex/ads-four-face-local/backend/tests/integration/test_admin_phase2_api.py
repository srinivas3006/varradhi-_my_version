from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.ads.models import AdBanner, AdvertisementArea, AdvertisementBooking, AdvertisementPricing
from apps.ads.services import AdService
from apps.analytics.models import DailyArticleStats
from apps.articles.models import Article, EPaper
from apps.categories.models import Category
from apps.notifications.models import Notification
from apps.polls.models import Poll, PollOption, UserVote
from apps.search.models import SearchLog
from apps.ugc.models import UserNewsSubmission


User = get_user_model()


def _client_for(user):
    token = AccessToken.for_user(user)
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
    return client


def _payload(response):
    body = response.json()
    return body.get('data', body)


@pytest.fixture
def admin_user(db):
    return User.objects.create_user(
        email='phase2-admin@example.com',
        password='pass12345',
        full_name='Phase Two Admin',
        is_admin=True,
        is_staff=True,
    )


@pytest.fixture
def regular_user(db):
    return User.objects.create_user(
        email='phase2-user@example.com',
        password='pass12345',
        full_name='Phase Two User',
        is_admin=False,
        is_staff=False,
    )


@pytest.fixture
def category(db):
    return Category.objects.create(slug='admin-phase-two', name='Admin Phase Two')


def _article(category, author):
    return Article.objects.create(
        title='Phase Two Article',
        slug='phase-two-article',
        summary='summary',
        content='content',
        category=category,
        author=author,
        status=Article.StatusChoice.PUBLISHED,
        language='en',
        published_at=timezone.now(),
    )


@pytest.mark.django_db
def test_phase2_admin_permission_required(regular_user):
    response = _client_for(regular_user).get('/admin/api/search/logs/')

    assert response.status_code in {401, 403}


@pytest.mark.django_db
def test_admin_analytics_visibility(admin_user, regular_user, category):
    article = _article(category, admin_user)
    DailyArticleStats.objects.create(
        article=article,
        date=timezone.now().date(),
        views=12,
        bookmarks_added=3,
        poll_votes=2,
    )
    UserNewsSubmission.objects.create(
        user=regular_user,
        mobile='9876543210',
        title='UGC item',
        description='description',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385044',
        location_lon='78.486671',
        status=UserNewsSubmission.Status.PENDING_REVIEW,
        mobile_verified=True,
    )
    SearchLog.objects.create(keyword='roads', result_count=0, language='en', user=regular_user)
    Notification.objects.create(title='Notice', body='Body', target_type=Notification.TargetType.ALL, created_by=admin_user)

    client = _client_for(admin_user)
    dashboard = client.get('/admin/api/analytics/dashboard/')
    content = client.get('/admin/api/analytics/content/')
    ugc = client.get('/admin/api/analytics/ugc/')
    search = client.get('/admin/api/analytics/search/')
    notifications = client.get('/admin/api/analytics/notifications/')

    assert dashboard.status_code == 200, dashboard.content
    assert _payload(dashboard)['content']['views'] == 12
    assert content.status_code == 200, content.content
    assert _payload(content)['top_articles'][0]['total_views'] == 12
    assert ugc.status_code == 200, ugc.content
    assert _payload(ugc)['by_status'][UserNewsSubmission.Status.PENDING_REVIEW] == 1
    assert search.status_code == 200, search.content
    assert _payload(search)['zero_result_queries'] == 1
    assert notifications.status_code == 200, notifications.content
    assert _payload(notifications)['by_status'][Notification.StatusChoice.PENDING] == 1


@pytest.mark.django_db
def test_admin_search_logs_trending_zero_results_and_anonymize(admin_user, regular_user):
    old_log = SearchLog.objects.create(keyword='old private', result_count=2, language='en', user=regular_user)
    SearchLog.objects.filter(id=old_log.id).update(created_at=timezone.now() - timedelta(days=120))
    SearchLog.objects.create(keyword='roads', result_count=0, language='en')
    SearchLog.objects.create(keyword='cricket', result_count=5, language='en')
    SearchLog.objects.create(keyword='cricket', result_count=3, language='en')

    client = _client_for(admin_user)
    logs = client.get('/admin/api/search/logs/')
    trending = client.get('/admin/api/search/trending/')
    zero = client.get('/admin/api/search/zero-results/')
    anonymize = client.post('/admin/api/search/logs/anonymize/')

    assert logs.status_code == 200, logs.content
    assert trending.status_code == 200, trending.content
    assert _payload(trending)[0]['keyword'] == 'cricket'
    assert zero.status_code == 200, zero.content
    assert _payload(zero)[0]['keyword'] == 'roads'
    assert anonymize.status_code == 200, anonymize.content
    assert _payload(anonymize)['updated'] == 1
    old_log.refresh_from_db()
    assert old_log.user is None
    assert old_log.is_anonymized is True


@pytest.mark.django_db
def test_admin_notification_send_detail_and_retry(admin_user, monkeypatch, django_capture_on_commit_callbacks):
    dispatched = []

    def fake_send(notification):
        dispatched.append(str(notification.id))

    monkeypatch.setattr('apps.notifications.services.NotificationService.send_notification', fake_send)
    client = _client_for(admin_user)

    send = client.post(
        '/admin/api/notifications/send/',
        {'title': 'Breaking', 'body': 'Body', 'target_type': Notification.TargetType.ALL, 'target_data': {}},
        format='json',
    )
    assert send.status_code == 201, send.content
    notification_id = _payload(send)['id']
    assert dispatched == [notification_id]

    detail = client.get(f'/admin/api/notifications/{notification_id}/')
    assert detail.status_code == 200, detail.content
    assert _payload(detail)['notification']['id'] == notification_id

    notification = Notification.objects.get(id=notification_id)
    notification.status = Notification.StatusChoice.FAILED
    notification.save(update_fields=['status', 'updated_at'])
    with django_capture_on_commit_callbacks(execute=True):
        retry = client.post(f'/admin/api/notifications/{notification_id}/retry-failed/')
    assert retry.status_code == 200, retry.content
    assert dispatched == [notification_id, notification_id]


@pytest.mark.django_db
def test_admin_poll_close_and_results(admin_user, regular_user):
    poll = Poll.objects.create(question='Choose?', option_a='A', option_b='B')
    UserVote.objects.create(poll=poll, user=regular_user, choice=UserVote.VoteChoice.OPTION_A)
    poll.vote_a_count = 1
    poll.save(update_fields=['vote_a_count', 'updated_at'])
    client = _client_for(admin_user)

    results = client.get(f'/admin/api/polls/{poll.id}/results/')
    assert results.status_code == 200, results.content
    assert _payload(results)['total_votes'] == 1

    close = client.post(f'/admin/api/polls/{poll.id}/close/')
    assert close.status_code == 200, close.content
    poll.refresh_from_db()
    assert poll.is_active is False


@pytest.mark.django_db
def test_admin_poll_reopen(admin_user):
    poll = Poll.objects.create(question='Choose?', option_a='A', option_b='B', is_active=False)
    client = _client_for(admin_user)

    response = client.post(f'/admin/api/polls/{poll.id}/reopen/')

    assert response.status_code == 200, response.content
    poll.refresh_from_db()
    assert poll.is_active is True
    assert _payload(response)['is_active'] is True


@pytest.mark.django_db
def test_admin_poll_reset_votes_clears_legacy_and_multi_option_votes(admin_user, regular_user):
    poll = Poll.objects.create(
        question='Choose?',
        option_a='A',
        option_b='B',
        vote_a_count=1,
        vote_b_count=1,
    )
    option = PollOption.objects.create(poll=poll, label='C', sort_order=2, vote_count=1)
    UserVote.objects.create(poll=poll, user=regular_user, choice=str(option.id), option=option)
    client = _client_for(admin_user)

    response = client.post(f'/admin/api/polls/{poll.id}/reset-votes/')

    assert response.status_code == 200, response.content
    poll.refresh_from_db()
    option.refresh_from_db()
    assert poll.vote_a_count == 0
    assert poll.vote_b_count == 0
    assert option.vote_count == 0
    assert UserVote.objects.filter(poll=poll).count() == 0
    assert _payload(response)['total_votes'] == 0


@pytest.mark.django_db
def test_admin_ad_area_pricing_and_booking_detail_endpoints(admin_user):
    client = _client_for(admin_user)
    area = AdvertisementArea.objects.create(name='Local Area', state='Telangana', district='Hyderabad')
    deletable_area = AdvertisementArea.objects.create(name='Delete Area')
    pricing = AdvertisementPricing.objects.create(
        ad_type=AdvertisementPricing.AdType.LOCAL,
        area=area,
        duration_days=7,
        price='1500.00',
    )
    deletable_pricing = AdvertisementPricing.objects.create(
        ad_type=AdvertisementPricing.AdType.LOCAL,
        area=deletable_area,
        duration_days=7,
        price='1000.00',
    )
    booking = AdvertisementBooking.objects.create(
        advertiser_name='Ravi',
        phone='9999999999',
        business_name='Ravi Stores',
        ad_type=AdvertisementPricing.AdType.LOCAL,
        area=area,
        duration_days=7,
        quoted_price='1500.00',
    )

    area_detail = client.get(f'/admin/api/ads/areas/{area.id}/')
    pricing_detail = client.get(f'/admin/api/ads/pricing/{pricing.id}/')
    booking_detail = client.get(f'/admin/api/ads/bookings/{booking.id}/')

    assert area_detail.status_code == 200, area_detail.content
    assert pricing_detail.status_code == 200, pricing_detail.content
    assert booking_detail.status_code == 200, booking_detail.content
    assert _payload(area_detail)['name'] == 'Local Area'
    assert _payload(pricing_detail)['duration_days'] == 7
    assert _payload(booking_detail)['business_name'] == 'Ravi Stores'

    pricing_delete = client.delete(f'/admin/api/ads/pricing/{deletable_pricing.id}/')
    area_delete = client.delete(f'/admin/api/ads/areas/{deletable_area.id}/')

    assert pricing_delete.status_code == 204, pricing_delete.content
    assert area_delete.status_code == 204, area_delete.content
    assert AdvertisementPricing.objects.filter(id=deletable_pricing.id).count() == 0
    assert AdvertisementArea.objects.filter(id=deletable_area.id).count() == 0


@pytest.mark.django_db
def test_admin_ad_metric_action_endpoints(admin_user):
    client = _client_for(admin_user)
    ad = AdBanner.objects.create(
        title='Metric Ad',
        image_url='https://example.com/ad.jpg',
        impression_count=4,
        click_count=1,
    )
    AdService.record_impression(str(ad.id))
    AdService.record_click(str(ad.id))

    sync = client.post(f'/admin/api/ads/{ad.id}/sync-metrics/')

    assert sync.status_code == 200, sync.content
    ad.refresh_from_db()
    assert _payload(sync)['synced_impressions'] == 1
    assert _payload(sync)['synced_clicks'] == 1
    assert ad.impression_count == 5
    assert ad.click_count == 2

    cache.set(f'ad:{ad.id}:impressions', 3, timeout=None)
    reset = client.post(f'/admin/api/ads/{ad.id}/reset-metrics/')

    assert reset.status_code == 200, reset.content
    ad.refresh_from_db()
    assert ad.impression_count == 0
    assert ad.click_count == 0
    # Reset baselines legacy counters instead of deleting concurrent writers' data.
    assert cache.get(f'ad:{ad.id}:impressions') == 3
    assert cache.get(f'ad:{ad.id}:clicks') == 1
    assert ad.legacy_cache_impressions_imported == 3
    assert ad.legacy_cache_clicks_imported == 1
    assert ad.metrics_reset_at is not None
    metrics = AdService.live_metrics_for_ads([ad])[str(ad.id)]
    assert metrics['impression_count'] == metrics['click_count'] == 0

    repeated_sync = client.post(f'/admin/api/ads/{ad.id}/sync-metrics/')
    assert repeated_sync.status_code == 200, repeated_sync.content
    assert _payload(repeated_sync)['synced_impressions'] == 0
    assert _payload(repeated_sync)['synced_clicks'] == 0

    AdService.record_impression(str(ad.id))
    AdService.record_click(str(ad.id))
    fresh_sync = client.post(f'/admin/api/ads/{ad.id}/sync-metrics/')
    assert fresh_sync.status_code == 200, fresh_sync.content
    assert _payload(fresh_sync)['synced_impressions'] == 1
    assert _payload(fresh_sync)['synced_clicks'] == 1
    final_sync = client.post(f'/admin/api/ads/{ad.id}/sync-metrics/')
    assert final_sync.status_code == 200, final_sync.content
    assert _payload(final_sync)['synced_impressions'] == 0
    assert _payload(final_sync)['synced_clicks'] == 0
    ad.refresh_from_db()
    assert ad.impression_count == ad.click_count == 1


@pytest.mark.django_db
def test_admin_epaper_create_patch_activate_deactivate(admin_user):
    client = _client_for(admin_user)
    upload = SimpleUploadedFile('edition.pdf', b'%PDF-1.4 test', content_type='application/pdf')

    create = client.post(
        '/admin/api/epapers/',
        {
            'title': 'Morning Edition',
            'pdf_file': upload,
            'edition_date': str(timezone.now().date()),
            'publisher_name': 'VARADHI',
            'language': 'en',
            'page_count': 8,
        },
        format='multipart',
    )
    assert create.status_code == 201, create.content
    epaper_id = _payload(create)['id']

    patch = client.patch(f'/admin/api/epapers/{epaper_id}/', {'title': 'Updated Edition'}, format='json')
    assert patch.status_code == 200, patch.content
    assert _payload(patch)['title'] == 'Updated Edition'

    deactivate = client.post(f'/admin/api/epapers/{epaper_id}/deactivate/')
    assert deactivate.status_code == 200, deactivate.content
    assert _payload(deactivate)['is_active'] is False

    activate = client.post(f'/admin/api/epapers/{epaper_id}/activate/')
    assert activate.status_code == 200, activate.content
    assert _payload(activate)['is_active'] is True
    assert EPaper.all_objects.filter(id=epaper_id, deleted_at__isnull=True).exists()


@pytest.mark.django_db
def test_admin_system_operations(admin_user):
    client = _client_for(admin_user)

    health = client.get('/admin/api/system/health/')
    readiness = client.get('/admin/api/system/readiness/')
    release = client.get('/admin/api/system/release-audit/')

    assert health.status_code == 200, health.content
    assert _payload(health)['status'] in {'healthy', 'degraded', 'unhealthy'}
    assert readiness.status_code == 200, readiness.content
    assert _payload(readiness)['status'] in {'PASS', 'WARN', 'FAIL'}
    assert release.status_code == 200, release.content
    assert 'system_checks' in _payload(release)
