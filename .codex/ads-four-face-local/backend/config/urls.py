"""
Root URL configuration.
All app URLs are versioned under /api/v1/.
Admin panel is available at /admin/.
"""
import logging
from functools import wraps

from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.db import connection
from django.core.cache import cache
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema, OpenApiResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)
from apps.accounts.public_views import (
    AccountDeletionPageView,
    PublicAccountDeletionStartView,
    PublicAccountDeletionVerifyView,
)
from apps.articles.views import LiveChannelInfoView
from apps.cms.views import CMSPagePublicHTMLView
from apps.core.share_views import (
    AppleAppSiteAssociationView,
    ArticleShareView,
    AssetLinksView,
    PollShareView,
    PosterShareView,
    UGCShareView,
    VideoShareView,
)
from apps.core.views import SystemHealthView
from apps.core.monitoring import metrics_view
from django.views.generic import TemplateView


logger = logging.getLogger(__name__)


def _docs_view(view):
    protected_view = staff_member_required(view)

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if getattr(settings, 'API_DOCS_PUBLIC', settings.DEBUG):
            return view(request, *args, **kwargs)
        return protected_view(request, *args, **kwargs)

    return wrapped


class HealthCheckView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    @extend_schema(
        tags=['System'],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT)},
    )
    def get(self, request):
        """
        Lightweight health check for load balancer and deploy script.
        Checks DB connection and Redis connection.
        Returns 200 if healthy, 503 if any dependency is down.
        """
        checks = {}

        try:
            connection.ensure_connection()
            checks['database'] = 'ok'
        except Exception:
            logger.exception('Public health database check failed')
            checks['database'] = 'error'

        try:
            cache.set('health_check', 'ok', timeout=5)
            checks['cache'] = 'ok'
        except Exception:
            logger.exception('Public health cache check failed')
            checks['cache'] = 'error'

        all_healthy = all(value == 'ok' for value in checks.values())
        status_code = 200 if all_healthy else 503
        return Response(
            {
                'status': 'ok' if all_healthy else 'degraded',
                'checks': checks,
                'version': getattr(settings, 'APP_VERSION', '') or 'unknown',
            },
            status=status_code,
        )


urlpatterns = [
    path('admin/api/dashboard/', include('apps.core.admin_urls')),
    path('admin/api/articles/', include('apps.articles.admin_urls')),
    path('admin/api/ugc/', include('apps.ugc.admin_urls')),
    path('admin/api/users/', include('apps.accounts.admin_urls')),
    path('admin/api/analytics/', include('apps.analytics.admin_urls')),
    path('admin/api/search/', include('apps.search.admin_urls')),
    path('admin/api/notifications/', include('apps.notifications.admin_urls')),
    path('admin/api/polls/', include('apps.polls.admin_urls')),
    path('admin/api/bookmarks/', include('apps.bookmarks.admin_urls')),
    path('admin/api/categories/', include('apps.categories.admin_urls')),
    path('admin/api/ads/', include('apps.ads.admin_urls')),
    path('admin/api/feedback/', include('apps.feedback.admin_urls')),
    path('admin/api/posters/', include('apps.posters.admin_urls')),
    path('admin/api/epapers/', include('apps.articles.epaper_admin_urls')),
    path('admin/api/system/', include('apps.core.system_admin_urls')),
    path('admin/api/cms/', include('apps.cms.admin_urls')),
    path('admin/api/quotes/', include('apps.quotes.admin_urls')),
    path('admin/api/rewards/', include('apps.rewards.admin_urls')),
    path('admin/api/locations/', include('apps.locations.admin_urls')),
    path('admin/', admin.site.urls),
    path('api/schema/', _docs_view(SpectacularAPIView.as_view()), name='api-schema'),
    path('api/docs/', _docs_view(SpectacularSwaggerView.as_view(url_name='api-schema')), name='api-docs'),
    path('api/redoc/', _docs_view(SpectacularRedocView.as_view(url_name='api-schema')), name='api-redoc'),
    path('account-deletion/', AccountDeletionPageView.as_view(), name='account-deletion'),
    path('account-deletion/request/', PublicAccountDeletionStartView.as_view(), name='account-deletion-request'),
    path('account-deletion/verify/', PublicAccountDeletionVerifyView.as_view(), name='account-deletion-verify'),
    path('contact-us/', CMSPagePublicHTMLView.as_view(), {'slug': 'contact-us'}, name='public-contact-us'),
    path('editorial-guidelines/', CMSPagePublicHTMLView.as_view(), {'slug': 'editorial-guidelines'}, name='public-editorial-guidelines'),
    path('privacy-policy/', CMSPagePublicHTMLView.as_view(), {'slug': 'privacy-policy'}, name='public-privacy-policy'),
    path('terms-and-conditions/', CMSPagePublicHTMLView.as_view(), {'slug': 'terms-and-conditions'}, name='public-terms-and-conditions'),
    path('about-us/', CMSPagePublicHTMLView.as_view(), {'slug': 'about-us'}, name='public-about-us'),
    path('.well-known/assetlinks.json', AssetLinksView.as_view(), name='assetlinks-json'),
    path(
        '.well-known/apple-app-site-association',
        AppleAppSiteAssociationView.as_view(),
        name='apple-app-site-association',
    ),
    path('article/<slug:slug>/', ArticleShareView.as_view(), name='share-article'),
    path('poster/<uuid:poster_id>/', PosterShareView.as_view(), name='share-poster'),
    path('video/<uuid:video_id>/', VideoShareView.as_view(), name='share-video'),
    path('poll/<uuid:poll_id>/', PollShareView.as_view(), name='share-poll'),
    path('ugc/<uuid:submission_id>/', UGCShareView.as_view(), name='share-ugc'),

    # ── API v1 ─────────────────────────────────────────────────────────────
    path('api/v1/', include([
        path('auth/',           include('apps.accounts.urls')),
        path('user/',           include('apps.accounts.location_urls')),
        path('categories/',     include('apps.categories.urls')),
        path('articles/',       include('apps.articles.urls')),
        path('live/channel-info/', LiveChannelInfoView.as_view(), name='live-channel-info'),
        path('ads/',            include('apps.ads.urls')),
        path('feedback/',       include('apps.feedback.urls')),
        path('polls/',          include('apps.polls.urls')),
        path('bookmarks/',      include('apps.bookmarks.urls')),
        path('search/',         include('apps.search.urls')),
        path('notifications/',  include('apps.notifications.urls')),
        path('analytics/',      include('apps.analytics.urls')),
        path('cms/',            include('apps.cms.urls')),
        path('quotes/',         include('apps.quotes.urls')),
        path('posters/',        include('apps.posters.urls')),
        path('ugc/',            include('apps.ugc.urls')),
        path('rewards/',        include('apps.rewards.urls')),
        path('locations/',      include('apps.locations.urls')),
        path('feed/',           include('apps.feed.urls')),
        path('users/',          include('apps.accounts.user_urls')),
        path('system/health/', SystemHealthView.as_view(), name='system-health'),
        path('health/', HealthCheckView.as_view(), name='health-check'),
    ])),

    # Simple home landing page listing important endpoints and payload examples
    path('', TemplateView.as_view(template_name='home.html'), name='home'),
]

if getattr(settings, 'ENABLE_PROMETHEUS_METRICS', False):
    # Keep this endpoint behind an internal network/security-group allowlist in production.
    urlpatterns.insert(0, path('metrics/', metrics_view, name='prometheus-django-metrics'))

# Serve media files in development only
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

if settings.DEBUG and 'debug_toolbar' in settings.INSTALLED_APPS:
    import debug_toolbar

    urlpatterns += [path('__debug__/', include(debug_toolbar.urls))]

