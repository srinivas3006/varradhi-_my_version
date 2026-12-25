from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.contrib import admin
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory

from apps.ads.admin import AdBannerAdminForm
from apps.ads.models import AdBanner
from apps.articles.admin import ArticleAdmin
from apps.articles.models import Article
from apps.categories.models import Category
from apps.polls.admin import PollAdmin, UserVoteAdmin
from apps.polls.models import Poll, PollOption, UserVote
from apps.rewards.admin import RewardPayoutRequestAdmin
from apps.rewards.models import RewardPayoutRequest, RewardSetting, RewardWallet


def _staff_user(django_user_model, email='admin-hardening@example.com'):
    return django_user_model.objects.create_user(
        email=email,
        password='pass12345',
        is_staff=True,
        is_superuser=True,
        is_admin=True,
    )


@pytest.mark.django_db
def test_article_admin_sets_published_at_when_publishing_without_date(django_user_model):
    category = Category.objects.create(name='Admin News', slug='admin-news')
    user = _staff_user(django_user_model)
    article = Article(
        title='Admin Published Article',
        slug='admin-published-article',
        summary='Summary',
        content='Full article body',
        category=category,
        author=user,
        status=Article.StatusChoice.PUBLISHED,
    )
    request = RequestFactory().post('/admin/articles/article/add/')
    request.user = user
    form = SimpleNamespace(cleaned_data={'thumbnail_upload': None})

    ArticleAdmin(Article, admin.site).save_model(request, article, form, change=False)

    article.refresh_from_db()
    assert article.published_at is not None


@pytest.mark.django_db
def test_poll_admin_reset_votes_clears_multi_option_counts():
    poll = Poll.objects.create(question='Best option?', option_a='A', option_b='B')
    option = PollOption.objects.create(poll=poll, label='Option C', vote_count=3)
    UserVote.objects.create(poll=poll, option=option, choice=str(option.id), voter_key='device:test')
    poll.vote_a_count = 2
    poll.vote_b_count = 1
    poll.save(update_fields=['vote_a_count', 'vote_b_count'])
    model_admin = PollAdmin(Poll, admin.site)
    model_admin.message_user = lambda *args, **kwargs: None

    model_admin.reset_votes(SimpleNamespace(), Poll.objects.filter(id=poll.id))

    poll.refresh_from_db()
    option.refresh_from_db()
    assert poll.vote_a_count == 0
    assert poll.vote_b_count == 0
    assert option.vote_count == 0
    assert not UserVote.objects.filter(poll=poll).exists()


@pytest.mark.django_db
def test_user_vote_admin_handles_anonymous_vote():
    poll = Poll.objects.create(question='Public vote?', option_a='A', option_b='B')
    vote = UserVote.objects.create(poll=poll, choice='a', voter_key='device:abc')

    assert UserVoteAdmin(UserVote, admin.site).user_email(vote) == 'device:abc'


@pytest.mark.django_db
def test_ad_banner_admin_form_rejects_invalid_video_upload():
    upload = SimpleUploadedFile('bad.mp4', b'not-an-mp4', content_type='video/mp4')
    form = AdBannerAdminForm(
        data={
            'title': 'Bad Video',
            'image_url': 'https://cdn.varadhi.example.com/ads/poster.jpg',
            'ad_type': AdBanner.AdType.VIDEO,
            'placement_zone': AdBanner.PlacementZone.FEED,
            'target_scope': AdBanner.TargetScope.GLOBAL,
            'display_frequency': 5,
            'is_active': True,
        },
        files={'video_file': upload},
    )

    assert not form.is_valid()
    assert 'video_file' in form.errors


@pytest.mark.django_db
def test_reward_payout_admin_sets_processing_timestamp(django_user_model):
    user = django_user_model.objects.create_user(email='reward-user@example.com', password='pass12345')
    admin_user = _staff_user(django_user_model, email='reward-admin@example.com')
    wallet = RewardWallet.objects.create(user=user, available_coins=10)
    setting = RewardSetting.objects.create(coin_value_rupees=Decimal('5.00'), minimum_withdrawal_coins=1, is_active=True)
    payout = RewardPayoutRequest.objects.create(
        user=user,
        wallet=wallet,
        coins_requested=1,
        coin_value_rupees=setting.coin_value_rupees,
        amount_rupees=Decimal('5.00'),
        payout_method=RewardPayoutRequest.PayoutMethod.UPI,
        payout_upi_id='user@upi',
    )
    payout.status = RewardPayoutRequest.Status.APPROVED
    request = RequestFactory().post('/admin/rewards/rewardpayoutrequest/')
    request.user = admin_user
    form = SimpleNamespace(changed_data=['status'])

    RewardPayoutRequestAdmin(RewardPayoutRequest, admin.site).save_model(request, payout, form, change=True)

    payout.refresh_from_db()
    assert payout.approved_at is not None
    assert payout.processed_by == admin_user

@pytest.mark.django_db
def test_article_admin_generates_unique_slug_when_slug_is_blank(django_user_model):
    category = Category.objects.create(name='Blank Slug News', slug='blank-slug-news')
    user = _staff_user(django_user_model, email='blank-slug-admin@example.com')
    Article.objects.create(
        title='Legacy Blank Slug',
        slug='',
        summary='Old bad row',
        content='Old body',
        category=category,
        author=user,
    )
    article = Article(
        title='Fresh Admin Article',
        slug='',
        summary='Summary',
        content='Full article body',
        category=category,
        author=user,
        status=Article.StatusChoice.DRAFT,
    )
    request = RequestFactory().post('/admin/articles/article/add/')
    request.user = user
    form = SimpleNamespace(cleaned_data={'thumbnail_upload': None})

    ArticleAdmin(Article, admin.site).save_model(request, article, form, change=False)

    article.refresh_from_db()
    assert article.slug == 'fresh-admin-article'


def test_article_admin_form_exposes_local_location_fields():
    form_class = ArticleAdmin(Article, admin.site).form
    form = form_class()

    for field_name in ('state', 'district', 'city', 'subdistrict', 'village'):
        assert field_name in form.fields


def test_article_admin_displays_coverage_level_field():
    fieldset_fields = {
        field
        for _title, options in ArticleAdmin.fieldsets
        for field in options['fields']
    }

    assert 'coverage_level' in fieldset_fields


@pytest.mark.django_db
def test_article_admin_defaults_blank_coverage_level_to_global(django_user_model):
    category = Category.objects.create(name='Global Admin News', slug='global-admin-news')
    user = _staff_user(django_user_model, email='global-coverage-admin@example.com')
    article = Article(
        title='Global Article',
        slug='global-article',
        summary='Summary',
        content='Full article body',
        category=category,
        author=user,
        status=Article.StatusChoice.DRAFT,
        coverage_level=None,
    )
    request = RequestFactory().post('/admin/articles/article/add/')
    request.user = user
    form = SimpleNamespace(cleaned_data={'thumbnail_upload': None})

    ArticleAdmin(Article, admin.site).save_model(request, article, form, change=False)

    article.refresh_from_db()
    assert article.coverage_level == Article.CoverageLevel.GLOBAL


@pytest.mark.django_db
def test_article_admin_saves_local_location_metadata(django_user_model):
    category = Category.objects.create(name='Local Admin News', slug='local-admin-news')
    user = _staff_user(django_user_model, email='local-location-admin@example.com')
    article = Article(
        title='Village Road Update',
        slug='',
        summary='Summary',
        content='Full article body',
        category=category,
        author=user,
        status=Article.StatusChoice.DRAFT,
        state='Telangana',
        district='Suryapet',
    )
    request = RequestFactory().post('/admin/articles/article/add/')
    request.user = user
    form = SimpleNamespace(cleaned_data={
        'thumbnail_upload': None,
        'city': 'Kodad',
        'subdistrict': 'Kodad Mandal',
        'village': 'Ananthagiri',
    })

    ArticleAdmin(Article, admin.site).save_model(request, article, form, change=False)

    article.refresh_from_db()
    assert article.metadata['city'] == 'Kodad'
    assert article.metadata['subdistrict'] == 'Kodad Mandal'
    assert article.metadata['village'] == 'Ananthagiri'
    assert 'Telangana' in article.location_tags
    assert 'Suryapet' in article.location_tags
    assert 'Kodad Mandal' in article.location_tags
    assert 'Ananthagiri' in article.location_tags


@pytest.mark.django_db
def test_poll_admin_winner_display_handles_multi_option_percentage():
    poll = Poll.objects.create(question='Best local issue?', option_a='Roads', option_b='Water')
    PollOption.objects.create(poll=poll, label='Roads', sort_order=0, vote_count=3)
    PollOption.objects.create(poll=poll, label='Water', sort_order=1, vote_count=1)

    html = str(PollAdmin(Poll, admin.site).winner_display(poll))

    assert 'Roads' in html
    assert '75.0%' in html


@pytest.mark.django_db
def test_poll_admin_winner_display_handles_legacy_percentage():
    poll = Poll.objects.create(
        question='A or B?',
        option_a='Option A',
        option_b='Option B',
        vote_a_count=2,
        vote_b_count=1,
    )

    html = str(PollAdmin(Poll, admin.site).winner_display(poll))

    assert 'Option A' in html
    assert '66.7%' in html


@pytest.mark.django_db
def test_poll_admin_syncs_legacy_ab_fields_with_inline_options():
    poll = Poll.objects.create(question='Choose issue?', option_a='Roads', option_b='Water')
    PollOption.objects.create(poll=poll, label='Power', sort_order=0)

    PollAdmin(Poll, admin.site)._ensure_legacy_options(poll)

    labels = list(poll.options.order_by('sort_order', 'created_at').values_list('label', flat=True))
    assert labels == ['Roads', 'Water', 'Power']

