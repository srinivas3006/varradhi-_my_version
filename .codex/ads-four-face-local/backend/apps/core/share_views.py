from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.html import strip_tags
from django.views.generic import TemplateView, View

from apps.articles.models import Article, NewsVideo
from apps.core.share_urls import public_share_url
from apps.polls.models import Poll
from apps.posters.models import Poster
from apps.ugc.models import UserNewsSubmission


SITE_NAME = 'Vaaradhi News'
DEFAULT_DESCRIPTION = 'Latest Telugu and local news from Vaaradhi News.'
SHARE_PATHS = ['/article/*', '/poster/*', '/video/*', '/poll/*', '/ugc/*']
ANDROID_PLAY_STORE_URL = (
    'https://play.google.com/store/apps/details?id=com.varadhi'
    '&referrer=utm_source%3Dshare%26utm_medium%3Ddeep_link'
)
LINK_PREVIEW_BOTS = (
    'whatsapp',
    'facebookexternalhit',
    'twitterbot',
    'telegrambot',
    'googlebot',
    'bingbot',
    'linkedinbot',
    'slackbot',
    'discordbot',
)


@dataclass(frozen=True)
class SharePreview:
    title: str
    description: str
    url: str
    content_type: str
    image_url: str = ''
    og_type: str = 'article'


def _trim(value: str, *, limit: int = 180) -> str:
    text = ' '.join(strip_tags(value or '').split())
    if len(text) <= limit:
        return text
    return f'{text[: limit - 1].rstrip()}...'


def _public_url(request, path: str) -> str:
    built = public_share_url(path)
    if built.startswith('http://') or built.startswith('https://'):
        return built
    return request.build_absolute_uri(path)


def _absolute_media_url(request, value: Any) -> str:
    url = str(value or '').strip()
    if not url:
        return ''
    if url.startswith(('http://', 'https://')):
        return url
    return request.build_absolute_uri(url)


class SharePreviewView(TemplateView):
    template_name = 'share_preview.html'

    def get(self, request, *args, **kwargs):
        user_agent = request.META.get('HTTP_USER_AGENT', '').lower()
        is_android = 'android' in user_agent
        is_preview_bot = any(bot in user_agent for bot in LINK_PREVIEW_BOTS)
        if is_android and not is_preview_bot:
            return HttpResponseRedirect(ANDROID_PLAY_STORE_URL)
        return super().get(request, *args, **kwargs)

    def build_preview(self) -> SharePreview:
        raise NotImplementedError

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['site_name'] = SITE_NAME
        context['share'] = self.build_preview()
        return context


class ArticleShareView(SharePreviewView):
    def build_preview(self) -> SharePreview:
        article = get_object_or_404(
            Article.objects.select_related('category'),
            slug=self.kwargs['slug'],
            status=Article.StatusChoice.PUBLISHED,
        )
        return SharePreview(
            title=_trim(article.title, limit=90) or SITE_NAME,
            description=_trim(article.summary or article.content) or DEFAULT_DESCRIPTION,
            image_url=_absolute_media_url(self.request, article.thumbnail_url),
            url=_public_url(self.request, f'/article/{article.slug}/'),
            content_type='article',
            og_type='article',
        )


class PosterShareView(SharePreviewView):
    def build_preview(self) -> SharePreview:
        poster = get_object_or_404(Poster.objects, id=self.kwargs['poster_id'], is_active=True)
        image_url = poster.thumbnail_url or poster.image_url
        if not image_url and poster.image:
            image_url = poster.image.url
        return SharePreview(
            title=_trim(poster.title, limit=90) or 'Poster',
            description=poster.festival_name or poster.get_category_display() or DEFAULT_DESCRIPTION,
            image_url=_absolute_media_url(self.request, image_url),
            url=_public_url(self.request, f'/poster/{poster.id}/'),
            content_type='poster',
            og_type='article',
        )


class VideoShareView(SharePreviewView):
    def build_preview(self) -> SharePreview:
        video = get_object_or_404(NewsVideo.objects, id=self.kwargs['video_id'])
        return SharePreview(
            title=_trim(video.title, limit=90) or 'Video',
            description=_trim(video.description) or video.channel_name or DEFAULT_DESCRIPTION,
            image_url=_absolute_media_url(self.request, video.thumbnail_url),
            url=_public_url(self.request, f'/video/{video.id}/'),
            content_type='video',
            og_type='video.other',
        )


class PollShareView(SharePreviewView):
    def build_preview(self) -> SharePreview:
        # Anonymous crawlers have no trusted saved location for regional polls.
        poll = get_object_or_404(Poll.objects, id=self.kwargs['poll_id'], is_active=True, coverage_level='global')
        options = [option.label for option in poll.options.all()[:3]]
        description = ' / '.join(options) or f'{poll.option_a} / {poll.option_b}'
        return SharePreview(
            title=_trim(poll.question, limit=90) or 'Poll',
            description=_trim(description) or DEFAULT_DESCRIPTION,
            url=_public_url(self.request, f'/poll/{poll.id}/'),
            content_type='poll',
            og_type='article',
        )


class UGCShareView(SharePreviewView):
    def build_preview(self) -> SharePreview:
        submission = get_object_or_404(
            UserNewsSubmission.objects,
            id=self.kwargs['submission_id'],
            status=UserNewsSubmission.Status.APPROVED,
        )
        image_url = submission.thumbnail_url or submission.branded_media_url or submission.media_url
        return SharePreview(
            title=_trim(submission.title, limit=90) or 'Community News',
            description=_trim(submission.description) or DEFAULT_DESCRIPTION,
            image_url=_absolute_media_url(self.request, image_url),
            url=_public_url(self.request, f'/ugc/{submission.id}/'),
            content_type='ugc',
            og_type='article',
        )


class AssetLinksView(View):
    def get(self, request, *args, **kwargs):
        package_name = getattr(settings, 'ANDROID_APP_PACKAGE_NAME', '').strip()
        fingerprints = [
            fingerprint.strip()
            for fingerprint in getattr(settings, 'ANDROID_SHA256_CERT_FINGERPRINTS', [])
            if fingerprint and fingerprint.strip()
        ]
        payload = []
        if package_name and fingerprints:
            payload.append(
                {
                    'relation': ['delegate_permission/common.handle_all_urls'],
                    'target': {
                        'namespace': 'android_app',
                        'package_name': package_name,
                        'sha256_cert_fingerprints': fingerprints,
                    },
                }
            )
        return JsonResponse(payload, safe=False)


class AppleAppSiteAssociationView(View):
    def get(self, request, *args, **kwargs):
        team_id = getattr(settings, 'IOS_APP_TEAM_ID', '').strip()
        bundle_id = getattr(settings, 'IOS_APP_BUNDLE_ID', '').strip()
        details = []
        if team_id and bundle_id:
            details.append({'appID': f'{team_id}.{bundle_id}', 'paths': SHARE_PATHS})
        return JsonResponse({'applinks': {'apps': [], 'details': details}})
