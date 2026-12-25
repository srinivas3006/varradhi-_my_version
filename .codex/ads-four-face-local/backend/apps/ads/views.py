import logging

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from rest_framework import status
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.core.permissions import IsAdminUser
from apps.core.openapi import envelope_serializer, list_envelope_serializer, object_envelope_serializer
from apps.core.client_ip import get_client_ip
from apps.core.utils.logging import structured_log
from .models import AdBanner, AdvertisementArea, AdvertisementBooking, AdvertisementPricing
from .serializers import (
    AdBannerAdminSerializer,
    AdBannerSerializer,
    AdCreativeFaceSerializer,
    AdDecisionRequestSerializer,
    AdDecisionSerializer,
    AdEventSerializer,
    AdvertisementAreaAdminSerializer,
    AdvertisementAreaSerializer,
    AdvertisementBookingAdminSerializer,
    AdvertisementBookingActionSerializer,
    AdvertisementBookingCreateSerializer,
    AdvertisementBookingResponseSerializer,
    AdvertisementPricingAdminSerializer,
    AdvertisementPricingOptionSerializer,
    AdCampaignHealthSerializer,
    AdvertisementPricingQuoteSerializer,
)
from .services import AdService

logger = logging.getLogger(__name__)


class AdvertisementAreaListView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Ads'],
        responses={200: list_envelope_serializer('AdvertisementAreaListEnvelope', AdvertisementAreaSerializer)},
    )
    def get(self, request):
        areas = AdvertisementArea.objects.filter(is_active=True).order_by('sort_order', 'name')
        serializer = AdvertisementAreaSerializer(areas, many=True)
        return Response(serializer.data)


class AdvertisementPricingView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Ads'],
        parameters=[
            OpenApiParameter('ad_type', str, required=True, enum=[choice.value for choice in AdvertisementPricing.AdType]),
            OpenApiParameter('area_id', str, required=False),
            OpenApiParameter('duration_days', int, required=True),
        ],
        responses={200: object_envelope_serializer('AdvertisementPricingEnvelope', AdvertisementPricingQuoteSerializer)},
        examples=[
            OpenApiExample(
                'Local pricing',
                value={
                    'data': {
                        'ad_type': 'local',
                        'area': {'id': '08c5c4f8-7334-4135-a6c8-b16c12a7c4de', 'name': 'Hyderabad'},
                        'duration_days': 7,
                        'price': '1500.00',
                        'currency': 'INR',
                    },
                    'meta': {},
                    'errors': None,
                },
                response_only=True,
            )
        ],
    )
    def get(self, request):
        serializer = AdvertisementPricingQuoteSerializer(data=request.query_params)
        try:
            serializer.is_valid(raise_exception=True)
        except AdvertisementPricing.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Advertisement pricing not found.')
        return Response(AdvertisementPricingQuoteSerializer(serializer.validated_data['pricing']).data)


class AdvertisementPricingOptionsView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Ads'],
        responses={200: OpenApiResponse(description='Advertisement pricing options grouped by ad type.')},
        examples=[
            OpenApiExample(
                'Pricing options',
                value={
                    'data': {
                        'main': [
                            {'duration_days': 7, 'price': '5000.00', 'currency': 'INR'},
                        ],
                        'local': [
                            {
                                'area': {'id': '08c5c4f8-7334-4135-a6c8-b16c12a7c4de', 'name': 'Hyderabad'},
                                'options': [
                                    {'duration_days': 7, 'price': '1500.00', 'currency': 'INR'},
                                ],
                            },
                        ],
                    },
                    'meta': {},
                    'errors': None,
                },
                response_only=True,
            )
        ],
    )
    def get(self, request):
        pricing = (
            AdvertisementPricing.objects
            .select_related('area')
            .filter(is_active=True, price__gt=0)
            .filter(
                Q(ad_type=AdvertisementPricing.AdType.MAIN, area__isnull=True)
                | Q(ad_type=AdvertisementPricing.AdType.LOCAL, area__isnull=False, area__is_active=True)
            )
            .order_by('ad_type', 'area__sort_order', 'area__name', 'duration_days')
        )

        main = []
        local_by_area = {}
        for item in pricing:
            option = AdvertisementPricingOptionSerializer(item).data
            if item.ad_type == AdvertisementPricing.AdType.MAIN:
                main.append(option)
                continue
            area_key = str(item.area_id)
            if area_key not in local_by_area:
                local_by_area[area_key] = {
                    'area': AdvertisementAreaSerializer(item.area).data,
                    'options': [],
                }
            local_by_area[area_key]['options'].append(option)

        all_area_options = list(local_by_area.values())
        return Response({
            'main': main,
            'local': all_area_options,
            'coverage_options': {
                'global': main,
                'state': [item for item in all_area_options if item['area']['coverage_level'] == 'state'],
                'local': [item for item in all_area_options if item['area']['coverage_level'] != 'state'],
            },
            'ad_formats': [
                {'value': value, 'label': label}
                for value, label in AdBanner.AdType.choices
            ],
        })


class AdvertisementBookingCreateView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'ads_booking'

    @extend_schema(
        auth=[],
        tags=['Ads'],
        request=AdvertisementBookingCreateSerializer,
        responses={201: object_envelope_serializer('AdvertisementBookingEnvelope', AdvertisementBookingResponseSerializer)},
        examples=[
            OpenApiExample(
                'Booking inquiry request',
                value={
                    'advertiser_name': 'Ravi',
                    'phone': '9876543210',
                    'business_name': 'Ravi Mobiles',
                    'ad_type': 'local',
                    'area_id': '08c5c4f8-7334-4135-a6c8-b16c12a7c4de',
                    'duration_days': 7,
                    'message': 'Need banner ad in Hyderabad',
                },
                request_only=True,
            )
        ],
    )
    def post(self, request):
        serializer = AdvertisementBookingCreateSerializer(data=request.data)
        try:
            serializer.is_valid(raise_exception=True)
        except AdvertisementPricing.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Advertisement pricing not found.')
        booking = serializer.save()
        structured_log(
            'info',
            'ad_booking_created',
            booking_id=str(booking.id),
            ad_type=booking.ad_type,
            area_id=str(booking.area_id or ''),
            duration_days=booking.duration_days,
            quoted_price=str(booking.quoted_price),
            currency=booking.currency,
            status=booking.status,
        )
        return Response(AdvertisementBookingResponseSerializer(booking).data, status=status.HTTP_201_CREATED)


class AdListView(APIView):
    """GET /api/v1/ads/?zone=feed"""

    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Ads'],
        parameters=[
            OpenApiParameter(name='tracking_version', type=int, required=False, enum=[1, 2],
                             description='2 issues actor-bound exposures; requires a stable device/session header.'),
            OpenApiParameter(name='zone', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='placement_zone', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='state', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='district', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='city', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='subdistrict', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='village', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='area_id', type=str, location=OpenApiParameter.QUERY, required=False),
            OpenApiParameter(name='scope', type=str, location=OpenApiParameter.QUERY, required=False, enum=['main', 'local']),
        ],
        responses={200: list_envelope_serializer('AdListEnvelope', AdBannerSerializer)},
    )
    def get(self, request):
        zone = request.query_params.get('placement_zone') or request.query_params.get('zone') or AdBanner.PlacementZone.FEED
        version = request.query_params.get('tracking_version', '1')
        if version not in {'1', '2'}:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({'tracking_version': 'Must be 1 or 2.'})
        if version == '2':
            self.require_tracking_identity(request)
        ads = AdService.get_active_ads(
            placement_zone=zone,
            state=request.query_params.get('state', ''),
            district=request.query_params.get('district', ''),
            city=request.query_params.get('city', ''),
            subdistrict=request.query_params.get('subdistrict', ''),
            village=request.query_params.get('village', ''),
            area_id=request.query_params.get('area_id', ''),
            scope=request.query_params.get('scope', 'main'),
            actor_hash=AdService.actor_hash(AdEventView._event_actor(request)),
            user=request.user if getattr(request.user, 'is_authenticated', False) else None,
            language=request.query_params.get('lang') or request.query_params.get('language', ''),
            category=request.query_params.get('category', ''),
            device_type=request.headers.get('X-Device-Type', ''),
            tracking_version=int(version),
        )
        exposures = {}
        if version == '2':
            from .tracking import issue_exposures
            ads = ads[:20]
            exposures = issue_exposures(ads, AdService.actor_hash(AdEventView._event_actor(request)),
                language=request.query_params.get('lang') or request.query_params.get('language', ''),
                category=request.query_params.get('category', ''),
                location={k: request.query_params.get(k, '') for k in ('state', 'district', 'subdistrict', 'village', 'city', 'area_id')})
            ads = [ad for ad in ads if str(ad.pk) in exposures]
        serializer = AdBannerSerializer(ads, many=True, context={'exposures': exposures})
        response = Response(serializer.data)
        if version == '2':
            response['Cache-Control'] = 'private, no-store'
        return response

    @staticmethod
    def require_tracking_identity(request):
        if not ((request.headers.get('X-Device-ID') or '').strip()
                or (request.headers.get('X-Session-ID') or '').strip()):
            from rest_framework.exceptions import ValidationError
            raise ValidationError({'device': 'Tracking v2 requires X-Device-ID or X-Session-ID.'})


class AdDecisionView(APIView):
    """POST /api/v1/ads/decision/"""

    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        tags=['Ads'],
        request=AdDecisionRequestSerializer,
        responses={200: object_envelope_serializer('AdDecisionEnvelope', AdDecisionSerializer)},
        examples=[
            OpenApiExample(
                'Feed slot decision request',
                value={
                    'placement_zone': 'feed',
                    'slot': 'home_feed_inline',
                    'content_index': 4,
                    'ad_type': 'banner',
                    'limit': 1,
                    'state': 'Telangana',
                    'district': 'Suryapet',
                    'subdistrict': 'Jajireddygudem',
                    'village': 'Kesaram',
                    'scope': 'main',
                    'language': 'te',
                    'category': 'general',
                },
                request_only=True,
            ),
            OpenApiExample(
                'Decision response',
                value={
                    'data': {
                        'should_show': True,
                        'reason': 'matched',
                        'slot': 'home_feed_inline',
                        'placement_zone': 'feed',
                        'content_index': 4,
                        'ads': [
                            {
                                'id': '08c5c4f8-7334-4135-a6c8-b16c12a7c4de',
                                'image_url': 'https://cdn.varadhi.example.com/ads/banner.jpg',
                                'video_url': None,
                                'destination_url': 'https://vaaradhinews.com',
                                'ad_type': 'banner',
                                'placement_zone': 'feed',
                                'target_scope': 'global',
                                'area': None,
                                'display_frequency': 4,
                                'display_duration_seconds': 0,
                                'daily_max_impressions_per_user': 5,
                                'ctr': 0.0,
                            }
                        ],
                        'frequency': {
                            'rule': 'show when content_index is divisible by display_frequency; omit content_index for non-feed slots',
                            'content_index_required': True,
                        },
                        'tracking': {
                            'impression_endpoint': '/api/v1/ads/event/',
                            'click_endpoint': '/api/v1/ads/event/',
                            'device_header': 'X-Device-ID',
                            'record_impression_when': 'after the ad creative is rendered/viewable, not when this decision API responds',
                        },
                    },
                    'meta': {},
                    'errors': None,
                },
                response_only=True,
            ),
        ],
    )
    def post(self, request):
        serializer = AdDecisionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = serializer.validated_data
        if payload['tracking_version'] == 2:
            AdListView.require_tracking_identity(request)
        decision = AdService.decide_ads_for_slot(
            placement_zone=payload['placement_zone'],
            slot=payload.get('slot', ''),
            content_index=payload.get('content_index'),
            ad_type=payload.get('ad_type', ''),
            supported_ad_types=payload.get('supported_ad_types'),
            limit=payload.get('limit', 1),
            state=payload.get('state', ''),
            district=payload.get('district', ''),
            city=payload.get('city', ''),
            subdistrict=payload.get('subdistrict', ''),
            village=payload.get('village', ''),
            area_id=payload.get('area_id', ''),
            scope=payload.get('scope', 'main'),
            actor_hash=AdService.actor_hash(AdEventView._event_actor(request)),
            user=request.user if getattr(request.user, 'is_authenticated', False) else None,
            language=payload.get('language', ''),
            category=payload.get('category', ''),
            device_type=request.headers.get('X-Device-Type', ''),
            tracking_version=payload['tracking_version'],
            supports_four_face_3d=payload['supports_four_face_3d'],
        )
        exposures = {}
        if payload['tracking_version'] == 2:
            from .tracking import issue_exposures, slot_opportunity
            context = {'language': payload.get('language', ''), 'category': payload.get('category', ''),
                       'location': {k: payload.get(k, '') for k in ('state', 'district', 'subdistrict', 'village', 'city', 'area_id')}}
            actor = AdService.actor_hash(AdEventView._event_actor(request))
            ad_types = payload.get('supported_ad_types')
            if payload.get('ad_type'):
                ad_types = [payload['ad_type']]
            exposures = issue_exposures(decision['ads'], actor,
                placement_zone=payload['placement_zone'], ad_types=ad_types,
                supports_four_face_3d=payload['supports_four_face_3d'], **context)
            decision['ads'] = [ad for ad in decision['ads'] if str(ad.pk) in exposures]
            if not decision['ads'] and decision['should_show']:
                decision.update(should_show=False, reason='capacity_unavailable')
            slot_opportunity(payload['placement_zone'], decision['ads'], decision['reason'], actor_hash=actor, **context)
            decision['fallback'] = {'enabled': False, 'provider': None, 'ad_unit': None,
                                    'reason': 'network_not_configured', 'contract_version': 1}
        response = Response(AdDecisionSerializer(decision, context={'exposures': exposures}).data)
        response['Cache-Control'] = 'private, no-store'
        return response


class AdEventView(APIView):
    """POST /api/v1/ads/event/"""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'ads_event'

    @extend_schema(
        auth=[],
        tags=['Ads'],
        request=AdEventSerializer,
        responses={
            200: envelope_serializer(
                'AdEventEnvelope',
                inline_serializer(
                    name='AdEventResponse',
                    fields={'recorded': serializers.BooleanField(), 'measurement_mode': serializers.CharField()},
                ),
            )
        },
    )
    def post(self, request):
        serializer = AdEventSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        ad_id = str(serializer.validated_data['ad_id'])
        event_type = serializer.validated_data['event_type']
        actor_hash = AdService.actor_hash(self._event_actor(request))
        recorded = AdService.record_event(
            ad_id,
            event_type,
            actor_hash,
            user=request.user if getattr(request.user, 'is_authenticated', False) else None,
            metadata={
                'device_type': request.headers.get('X-Device-Type', ''),
                'placement_zone': request.data.get('placement_zone', ''),
                'measurement_mode': 'exposure' if serializer.validated_data.get('exposure_id') else 'legacy',
            },
            **{key: value for key, value in serializer.validated_data.items()
               if key not in {'ad_id', 'event_type', 'tracking_version'}},
        )

        return Response({'recorded': recorded,
                         'measurement_mode': 'exposure' if serializer.validated_data.get('exposure_id') else 'legacy'})

    @staticmethod
    def _event_actor(request) -> str:
        device_id = request.headers.get('X-Device-ID') or request.data.get('device_id')
        session_id = request.headers.get('X-Session-ID') or request.data.get('session_id')
        if device_id:
            return f'device:{device_id}'
        if session_id:
            return f'session:{session_id}'
        ip_address = get_client_ip(request)
        return f'ip:{ip_address or "unknown"}'


class AdAdminIntelligenceView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Ads Admin'], responses={200: AdCampaignHealthSerializer})
    def get(self, request):
        payload = AdService.campaign_health()
        return Response(payload)


class AdAdminListCreateView(APIView):
    """Admin ad banner list/create."""

    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Ads Admin'], responses={200: AdBannerAdminSerializer(many=True)})
    def get(self, request):
        ads = list(AdBanner.objects.select_related('area').prefetch_related('faces').all().order_by('-created_at'))
        serializer = AdBannerAdminSerializer(
            ads,
            many=True,
            context={'ad_metrics': AdService.live_metrics_for_ads(ads)},
        )
        return Response(serializer.data)

    @extend_schema(
        tags=['Ads Admin'],
        request=AdBannerAdminSerializer,
        responses={201: AdBannerAdminSerializer},
        examples=[
            OpenApiExample(
                'Area-targeted ad create request',
                value={
                    'title': 'Suryapet banner',
                    'image_url': 'https://cdn.varadhi.example.com/ads/suryapet-banner.jpg',
                    'video_url': '',
                    'destination_url': 'https://wa.me/919876543210',
                    'ad_type': 'banner',
                    'placement_zone': 'feed',
                    'target_scope': 'area',
                    'area_id': '08c5c4f8-7334-4135-a6c8-b16c12a7c4de',
                    'display_frequency': 1,
                    'display_duration_seconds': 0,
                    'daily_max_impressions_per_user': 5,
                    'is_active': True,
                    'start_date': '2026-06-28T09:00:00+05:30',
                    'end_date': '2026-07-05T09:00:00+05:30',
                },
                request_only=True,
            ),
            OpenApiExample(
                'Video ad create multipart request',
                value={
                    'title': 'Festival video campaign',
                    'image_upload': '<optional poster image file; multipart/form-data only>',
                    'image_url': 'https://cdn.varadhi.example.com/ads/festival-poster.jpg',
                    'video_upload': '<optional video file; multipart/form-data only>',
                    'video_url': 'https://cdn.varadhi.example.com/ads/festival-video.mp4',
                    'destination_url': 'https://wa.me/919876543210',
                    'ad_type': 'video',
                    'placement_zone': 'feed',
                    'target_scope': 'global',
                    'display_frequency': 5,
                    'display_duration_seconds': 5,
                    'daily_max_impressions_per_user': 3,
                    'is_active': True,
                },
                request_only=True,
            )
        ],
    )
    def post(self, request):
        serializer = AdBannerAdminSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ad = serializer.save()
        AdService.invalidate_ad_cache(ad.placement_zone)
        return Response(AdBannerAdminSerializer(ad).data, status=status.HTTP_201_CREATED)


class AdAdminDetailView(APIView):
    """Admin ad banner detail/update/delete."""

    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Ads Admin'], responses={200: AdBannerAdminSerializer})
    def get(self, request, ad_id):
        ad = self._get_or_404(ad_id)
        return Response(AdBannerAdminSerializer(ad).data)

    @extend_schema(tags=['Ads Admin'], request=AdBannerAdminSerializer, responses={200: AdBannerAdminSerializer})
    @transaction.atomic
    def patch(self, request, ad_id):
        ad = self._get_or_404(ad_id, lock=True)
        previous_placement_zone = ad.placement_zone
        serializer = AdBannerAdminSerializer(ad, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        ad = serializer.save()
        if previous_placement_zone != ad.placement_zone:
            AdService.invalidate_ad_cache(previous_placement_zone)
        AdService.invalidate_ad_cache(ad.placement_zone)
        return Response(AdBannerAdminSerializer(ad).data)

    @extend_schema(tags=['Ads Admin'], responses={204: OpenApiResponse(description='Ad deleted.')})
    def delete(self, request, ad_id):
        ad = self._get_or_404(ad_id)
        # Delivery history protects the creative from permanent deletion.
        ad.deleted_at = timezone.now()
        ad.is_active = False
        ad.save(update_fields=['deleted_at', 'is_active', 'updated_at'])
        AdService.invalidate_ad_cache(ad.placement_zone)
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _get_or_404(self, ad_id, lock=False):
        try:
            queryset = AdBanner.objects.select_for_update() if lock else AdBanner.objects
            return queryset.get(id=ad_id)
        except AdBanner.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Ad not found.')


class AdAdminFaceView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Ads Admin'], request=AdCreativeFaceSerializer, responses={200: AdBannerAdminSerializer})
    @transaction.atomic
    def patch(self, request, ad_id, face):
        from .models import AdCreativeFace
        from rest_framework.exceptions import NotFound, ValidationError

        if face not in AdCreativeFace.Face.values:
            raise NotFound('Unknown creative face.')
        ad = AdAdminDetailView()._get_or_404(ad_id, lock=True)
        if ad.ad_type != 'three_d' or ad.presentation_mode != 'four_faces':
            raise ValidationError({'presentation_mode': 'Face uploads require a four-face three_d creative.'})
        if ad.variants.exists():
            raise ValidationError({'presentation_mode': 'Four-face creatives cannot have variants.'})
        serializer = AdCreativeFaceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        AdCreativeFace.objects.update_or_create(ad=ad, face=face, defaults={
            'image': values.get('image_upload', ''), 'image_url': values.get('image_url', ''),
        })
        ad.save(update_fields=['updated_at'])
        AdService.invalidate_ad_cache(ad.placement_zone)
        return Response(AdBannerAdminSerializer(ad).data)


class AdAdminResetMetricsView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Ads Admin'], request=None, responses={200: AdBannerAdminSerializer})
    def post(self, request, ad_id):
        try:
            ad = AdService.reset_metrics(str(ad_id))
        except AdBanner.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Ad not found.')
        return Response(AdBannerAdminSerializer(ad).data)


class AdAdminSyncMetricsView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Ads Admin'],
        request=None,
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Synced ad metrics and updated ad payload.')},
    )
    def post(self, request, ad_id):
        try:
            result = AdService.sync_metrics_from_cache(str(ad_id))
        except AdBanner.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Ad not found.')
        return Response({
            'synced_impressions': result['synced_impressions'],
            'synced_clicks': result['synced_clicks'],
            'ad': AdBannerAdminSerializer(result['ad']).data,
        })


class AdvertisementAreaAdminListCreateView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Ads Admin'], responses={200: list_envelope_serializer('AdvertisementAreaAdminListEnvelope', AdvertisementAreaAdminSerializer)})
    def get(self, request):
        queryset = AdvertisementArea.objects.all().order_by('sort_order', 'name')
        serializer = AdvertisementAreaAdminSerializer(queryset, many=True)
        return Response(serializer.data)

    @extend_schema(
        tags=['Ads Admin'],
        request=AdvertisementAreaAdminSerializer,
        responses={201: AdvertisementAreaAdminSerializer},
        examples=[
            OpenApiExample(
                'Advertisement area create request',
                value={
                    'name': 'Suryapet Local Area',
                    'state': 'Telangana',
                    'district': 'Suryapet',
                    'city': 'Suryapet',
                    'village': '',
                    'subdistrict': '',
                    'is_active': True,
                    'sort_order': 1,
                },
                request_only=True,
            )
        ],
    )
    def post(self, request):
        serializer = AdvertisementAreaAdminSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        area = serializer.save()
        AdService.invalidate_ad_cache()
        return Response(AdvertisementAreaAdminSerializer(area).data, status=status.HTTP_201_CREATED)


class AdvertisementAreaAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Ads Admin'], responses={200: AdvertisementAreaAdminSerializer})
    def get(self, request, area_id):
        area = self._get_or_404(area_id)
        return Response(AdvertisementAreaAdminSerializer(area).data)

    @extend_schema(tags=['Ads Admin'], request=AdvertisementAreaAdminSerializer, responses={200: AdvertisementAreaAdminSerializer})
    def patch(self, request, area_id):
        area = self._get_or_404(area_id)
        serializer = AdvertisementAreaAdminSerializer(area, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        area = serializer.save()
        AdService.invalidate_ad_cache()
        return Response(AdvertisementAreaAdminSerializer(area).data)

    @extend_schema(tags=['Ads Admin'], responses={204: OpenApiResponse(description='Advertisement area deleted.')})
    def delete(self, request, area_id):
        area = self._get_or_404(area_id)
        area.delete()
        AdService.invalidate_ad_cache()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _get_or_404(self, area_id):
        try:
            return AdvertisementArea.objects.get(id=area_id)
        except AdvertisementArea.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Advertisement area not found.')


class AdvertisementPricingAdminListCreateView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Ads Admin'], responses={200: list_envelope_serializer('AdvertisementPricingAdminListEnvelope', AdvertisementPricingAdminSerializer)})
    def get(self, request):
        queryset = AdvertisementPricing.objects.select_related('area').all().order_by('ad_type', 'area__name', 'duration_days')
        serializer = AdvertisementPricingAdminSerializer(queryset, many=True)
        return Response(serializer.data)

    @extend_schema(
        tags=['Ads Admin'],
        request=AdvertisementPricingAdminSerializer,
        responses={201: AdvertisementPricingAdminSerializer},
        examples=[
            OpenApiExample(
                'Local advertisement pricing create request',
                value={
                    'ad_type': 'local',
                    'area': '08c5c4f8-7334-4135-a6c8-b16c12a7c4de',
                    'duration_days': 7,
                    'price': '1500.00',
                    'currency': 'INR',
                    'is_active': True,
                },
                request_only=True,
            )
        ],
    )
    def post(self, request):
        serializer = AdvertisementPricingAdminSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pricing = serializer.save()
        return Response(AdvertisementPricingAdminSerializer(pricing).data, status=status.HTTP_201_CREATED)


class AdvertisementPricingAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Ads Admin'], responses={200: AdvertisementPricingAdminSerializer})
    def get(self, request, pricing_id):
        pricing = self._get_or_404(pricing_id)
        return Response(AdvertisementPricingAdminSerializer(pricing).data)

    @extend_schema(tags=['Ads Admin'], request=AdvertisementPricingAdminSerializer, responses={200: AdvertisementPricingAdminSerializer})
    def patch(self, request, pricing_id):
        pricing = self._get_or_404(pricing_id)
        serializer = AdvertisementPricingAdminSerializer(pricing, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        pricing = serializer.save()
        return Response(AdvertisementPricingAdminSerializer(pricing).data)

    @extend_schema(tags=['Ads Admin'], responses={204: OpenApiResponse(description='Advertisement pricing deleted.')})
    def delete(self, request, pricing_id):
        pricing = self._get_or_404(pricing_id)
        pricing.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _get_or_404(self, pricing_id):
        try:
            return AdvertisementPricing.objects.get(id=pricing_id)
        except AdvertisementPricing.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Advertisement pricing not found.')


class AdvertisementBookingAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Ads Admin'], responses={200: list_envelope_serializer('AdvertisementBookingAdminListEnvelope', AdvertisementBookingAdminSerializer)})
    def get(self, request):
        queryset = AdvertisementBooking.objects.select_related('area').all().order_by('-created_at')
        status_param = request.query_params.get('status')
        if status_param:
            queryset = queryset.filter(status=status_param)
        serializer = AdvertisementBookingAdminSerializer(queryset, many=True)
        return Response(serializer.data)


class AdvertisementBookingAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Ads Admin'], responses={200: AdvertisementBookingAdminSerializer})
    def get(self, request, booking_id):
        booking = self._get_or_404(booking_id)
        return Response(AdvertisementBookingAdminSerializer(booking).data)

    @extend_schema(tags=['Ads Admin'], request=AdvertisementBookingAdminSerializer, responses={200: AdvertisementBookingAdminSerializer})
    def patch(self, request, booking_id):
        booking = self._get_or_404(booking_id)
        serializer = AdvertisementBookingAdminSerializer(booking, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        booking = serializer.save()
        return Response(AdvertisementBookingAdminSerializer(booking).data)

    def _get_or_404(self, booking_id):
        try:
            return AdvertisementBooking.objects.select_related('area').get(id=booking_id)
        except AdvertisementBooking.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Advertisement booking not found.')


class AdvertisementBookingAdminActionView(APIView):
    permission_classes = [IsAdminUser]
    target_status = None
    allowed_statuses = set()

    @extend_schema(
        tags=['Ads Admin'],
        request=AdvertisementBookingActionSerializer,
        responses={200: AdvertisementBookingAdminSerializer},
    )
    @transaction.atomic
    def post(self, request, booking_id):
        try:
            booking = (
                AdvertisementBooking.objects.select_for_update(of=('self',))
                .select_related('area')
                .get(id=booking_id)
            )
        except AdvertisementBooking.DoesNotExist:
            from rest_framework.exceptions import NotFound

            raise NotFound('Advertisement booking not found.')
        if booking.status not in self.allowed_statuses:
            allowed = ', '.join(sorted(self.allowed_statuses))
            return Response(
                {'detail': f'Booking must be in one of these statuses: {allowed}.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        payload = AdvertisementBookingActionSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        booking.status = self.target_status
        booking.admin_notes = payload.validated_data['notes']
        booking.save(update_fields=['status', 'admin_notes', 'updated_at'])
        return Response(AdvertisementBookingAdminSerializer(booking).data)


class AdvertisementBookingAdminApproveView(AdvertisementBookingAdminActionView):
    target_status = AdvertisementBooking.Status.APPROVED
    allowed_statuses = {AdvertisementBooking.Status.PENDING, AdvertisementBooking.Status.CONTACTED}


class AdvertisementBookingAdminRejectView(AdvertisementBookingAdminActionView):
    target_status = AdvertisementBooking.Status.REJECTED
    allowed_statuses = {AdvertisementBooking.Status.PENDING, AdvertisementBooking.Status.CONTACTED}


class AdvertisementBookingAdminCancelView(AdvertisementBookingAdminActionView):
    target_status = AdvertisementBooking.Status.CANCELLED
    allowed_statuses = {
        AdvertisementBooking.Status.PENDING,
        AdvertisementBooking.Status.CONTACTED,
        AdvertisementBooking.Status.APPROVED,
    }
