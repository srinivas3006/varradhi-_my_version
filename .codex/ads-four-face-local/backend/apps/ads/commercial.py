"""Admin-only commercial records and advertiser-authenticated attribution."""
import hashlib
import secrets
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.core.permissions import IsAdminUser
from .campaigns import campaign_report, recorded_payments
from .models import (AdCampaign, AdCampaignAudit, AdConversion, AdCreativeVariant,
                     AdExposure, AdInvoice, AdOpportunity, AdPayment, Advertiser)


class AdvertiserSerializer(serializers.ModelSerializer):
    class Meta:
        model = Advertiser
        exclude = ['conversion_key_hash']
        read_only_fields = ['id', 'created_at', 'updated_at']


class CampaignSerializer(serializers.ModelSerializer):
    languages = serializers.ListField(child=serializers.ChoiceField(choices=['te', 'en']), required=False)
    categories = serializers.ListField(child=serializers.SlugField(max_length=100), required=False)
    excluded_categories = serializers.ListField(child=serializers.SlugField(max_length=100), required=False)

    def validate_currency(self, value):
        if len(value) != 3 or not value.isalpha() or not value.isascii():
            raise ValidationError('Use a three-letter currency code.')
        return value.upper()

    def validate_categories(self, value):
        return sorted(set(item.lower() for item in value))

    validate_excluded_categories = validate_categories

    class Meta:
        model = AdCampaign
        fields = '__all__'
        read_only_fields = ['id', 'created_at', 'updated_at', 'approved_at', 'approved_by', 'delivered_impressions']
        extra_kwargs = {'contracted_amount': {'min_value': Decimal('0')}, 'priority': {'max_value': 100}}

    def validate(self, attrs):
        value = lambda key: attrs.get(key, getattr(self.instance, key, None))
        if value('start_date') and value('end_date') and value('end_date') <= value('start_date'):
            raise ValidationError({'end_date': 'Must be after start_date.'})
        if set(value('categories') or []) & set(value('excluded_categories') or []):
            raise ValidationError({'categories': 'Included and excluded categories must not overlap.'})
        if self.instance and self.instance.exposures.exists():
            for key in ('advertiser', 'booking', 'currency'):
                if key in attrs and attrs[key] != getattr(self.instance, key):
                    raise ValidationError({key: 'Cannot change after delivery offers exist.'})
            pending = self.instance.exposures.filter(rendered_at__isnull=True, expires_at__gt=timezone.now()).exists()
            if pending and any(key in attrs and attrs[key] != getattr(self.instance, key)
                               for key in ('impression_goal', 'daily_impression_goal', 'start_date', 'end_date', 'pacing')):
                raise ValidationError({'status': 'Wait for outstanding offers to expire before changing delivery limits or dates.'})
            goal = value('impression_goal')
            if goal and goal < self.instance.delivered_impressions:
                raise ValidationError({'impression_goal': 'Cannot be below impressions already delivered.'})
        if self.instance and self.instance.invoices.exists():
            if 'currency' in attrs and attrs['currency'] != self.instance.currency:
                raise ValidationError({'currency': 'Cannot change after invoices exist.'})
        booking = value('booking')
        if booking and booking.currency != (value('currency') or 'INR'):
            raise ValidationError({'booking': 'Booking and campaign currencies must match.'})
        if value('status') == 'active':
            if not self.instance:
                raise ValidationError({'status': 'Create a draft, attach creatives and funding, then activate.'})
            if not value('start_date') or not value('end_date') or value('end_date') <= timezone.now():
                raise ValidationError({'end_date': 'Activation requires a current start/end interval.'})
            if not value('advertiser').is_active or (booking and booking.status != 'approved'):
                raise ValidationError({'status': 'Advertiser must be active and linked booking approved.'})
            if not self.instance.creatives.filter(is_active=True).exists():
                raise ValidationError({'status': 'Attach an active creative before activation.'})
            if value('require_payment') and recorded_payments(self.instance) < value('contracted_amount'):
                raise ValidationError({'status': 'Manually recorded payments do not cover the contract.'})
        return attrs


class VariantSerializer(serializers.ModelSerializer):
    @transaction.atomic
    def create(self, validated_data):
        from .models import AdBanner

        validated_data['ad'] = AdBanner.all_objects.select_for_update().get(pk=validated_data['ad'].pk)
        return super().create(self.validate(validated_data))

    @transaction.atomic
    def update(self, instance, validated_data):
        from .models import AdBanner

        instance.ad = AdBanner.all_objects.select_for_update().get(pk=instance.ad_id)
        return super().update(instance, self.validate(validated_data))

    class Meta:
        model = AdCreativeVariant
        fields = '__all__'
        read_only_fields = ['id', 'created_at', 'updated_at']
        extra_kwargs = {'weight': {'min_value': 1, 'max_value': 100},
                        'video_duration_ms': {'max_value': 86400000}}

    def validate(self, attrs):
        value = lambda key: attrs.get(key, getattr(self.instance, key, None))
        if self.instance and 'ad' in attrs and attrs['ad'] != self.instance.ad:
            raise ValidationError({'ad': 'A variant cannot be reassigned.'})
        if value('ad').presentation_mode == 'four_faces':
            raise ValidationError({'ad': 'Four-face creatives cannot have variants.'})
        if value('status') == 'approved':
            field = 'video_url' if value('ad').ad_type == 'video' else 'image_url'
            if not value(field):
                raise ValidationError({field: 'An approved variant requires its own creative URL.'})
        for field in ('image_url', 'video_url', 'destination_url'):
            url = value(field)
            if url and not url.startswith(('https://', 'http://')):
                raise ValidationError({field: 'Only HTTP and HTTPS URLs are supported.'})
        return attrs


class InvoiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdInvoice
        fields = '__all__'
        read_only_fields = ['id', 'created_at', 'updated_at']
        extra_kwargs = {'amount': {'min_value': Decimal('.01')}}

    def validate(self, attrs):
        campaign = attrs.get('campaign', getattr(self.instance, 'campaign', None))
        currency = attrs.get('currency', getattr(self.instance, 'currency', 'INR'))
        if currency != campaign.currency:
            raise ValidationError({'currency': 'Must match campaign currency.'})
        if self.instance and self.instance.payments.exists():
            for key in ('campaign', 'currency', 'amount', 'number', 'status'):
                if key in attrs and attrs[key] != getattr(self.instance, key):
                    raise ValidationError({key: 'Invoices with payment history are immutable.'})
        return attrs


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdPayment
        fields = '__all__'
        read_only_fields = ['id', 'created_at', 'updated_at', 'recorded_by', 'provider_verified', 'status', 'void_reason']
        extra_kwargs = {'amount': {'min_value': Decimal('.01')}}


class AdminRecords(viewsets.ModelViewSet):
    permission_classes = [IsAdminUser]
    http_method_names = ['get', 'post', 'patch', 'head', 'options']

    def create(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                return super().create(request, *args, **kwargs)
        except IntegrityError:
            raise ValidationError({'detail': 'Conflicting record. Refresh and use a unique reference.'})

    def update(self, request, *args, **kwargs):
        # Serialize validation and writes against concurrent financial edits.
        try:
            with transaction.atomic():
                self.queryset.model.objects.select_for_update().get(pk=self.get_object().pk)
                return super().update(request, *args, **kwargs)
        except IntegrityError:
            raise ValidationError({'detail': 'Conflicting record. Refresh and use a unique reference.'})


class AdvertiserViewSet(AdminRecords):
    queryset = Advertiser.objects.order_by('-created_at')
    serializer_class = AdvertiserSerializer

    @extend_schema(responses={200: OpenApiTypes.OBJECT}, tags=['Ads Admin'])
    @action(detail=True, methods=['post'], url_path='conversion-key')
    def conversion_key(self, request, pk=None):
        advertiser = self.get_object()
        key = secrets.token_urlsafe(32)
        advertiser.conversion_key_hash = hashlib.sha256(key.encode()).hexdigest()
        advertiser.save(update_fields=['conversion_key_hash', 'updated_at'])
        response = Response({'key': key, 'note': 'Shown once; rotation immediately invalidates the previous key.'})
        response['Cache-Control'] = 'no-store'
        return response


class CampaignViewSet(AdminRecords):
    queryset = AdCampaign.objects.select_related('advertiser', 'booking').order_by('-created_at')
    serializer_class = CampaignSerializer

    def perform_create(self, serializer):
        campaign = serializer.save()
        AdCampaignAudit.objects.create(campaign=campaign, actor=self.request.user, action='created')

    def perform_update(self, serializer):
        approval = {}
        if serializer.validated_data.get('status') == 'active':
            approval = {'approved_at': timezone.now(), 'approved_by': self.request.user}
        campaign = serializer.save(**approval)
        AdCampaignAudit.objects.create(campaign=campaign, actor=self.request.user, action='updated',
                                       changes={'fields': sorted(serializer.validated_data)})

    @extend_schema(responses={200: OpenApiTypes.OBJECT}, tags=['Ads Admin'],
                   parameters=[OpenApiParameter('days', int, description='1 through 90; default 7')])
    @action(detail=True, methods=['get'])
    def report(self, request, pk=None):
        field = serializers.IntegerField(min_value=1, max_value=90)
        days = field.run_validation(request.query_params.get('days', 7))
        return Response(campaign_report(self.get_object(), days))

    @extend_schema(responses={200: OpenApiTypes.OBJECT}, tags=['Ads Admin'])
    @action(detail=True, methods=['get'])
    def forecast(self, request, pk=None):
        campaign = self.get_object()
        sample = AdOpportunity.objects.filter(created_at__gte=timezone.now() - timedelta(days=7),
            placement_zone__in=campaign.creatives.filter(is_active=True).values('placement_zone')).exclude(actor_hash='')
        if campaign.languages:
            sample = sample.filter(language__in=campaign.languages)
        if campaign.categories:
            sample = sample.filter(category__in=campaign.categories)
        if campaign.excluded_categories:
            sample = sample.exclude(category__in=['', *campaign.excluded_categories])
        creatives = list(campaign.creatives.filter(is_active=True).select_related('area'))
        if creatives:
            geography = Q(pk__in=[])
            for ad in creatives:
                if ad.target_scope == 'global':
                    geography |= Q(placement_zone=ad.placement_zone)
                    continue
                if not ad.area or not ad.area.is_active:
                    continue
                target = Q(placement_zone=ad.placement_zone)
                fields = []
                for field in ('state', 'district', 'city', 'subdistrict', 'village'):
                    name = (getattr(ad.area, field) or '').strip()
                    if name:
                        target &= Q(**{f'location__{field}__iexact': name})
                        fields.append(field)
                if fields:
                    geography |= target
            sample = sample.filter(geography)
        totals = sample.aggregate(opportunities=Count('pk'), actors=Count('actor_hash', distinct=True))
        enough = totals['opportunities'] >= 50 and totals['actors'] >= 5
        return Response({**totals, 'status': 'estimate' if enough else 'insufficient_data',
                         'estimated_daily_opportunities': round(totals['opportunities'] / 7, 1) if enough else None,
                         'scope': 'Last 7 days of v2 decision traffic only; not guaranteed inventory.'})

    @extend_schema(responses={200: OpenApiTypes.OBJECT}, tags=['Ads Admin'])
    @action(detail=True, methods=['get'], url_path='audit')
    def audit_log(self, request, pk=None):
        return Response(list(self.get_object().audit.order_by('-created_at', '-pk')
                             .values('id', 'actor_id', 'action', 'changes', 'created_at')[:100]))


class VariantViewSet(AdminRecords):
    queryset = AdCreativeVariant.objects.select_related('ad').order_by('-created_at')
    serializer_class = VariantSerializer


class InvoiceViewSet(AdminRecords):
    queryset = AdInvoice.objects.select_related('campaign').order_by('-created_at')
    serializer_class = InvoiceSerializer

    @transaction.atomic
    def perform_create(self, serializer):
        campaign = AdCampaign.objects.select_for_update().get(pk=serializer.validated_data['campaign'].pk)
        if serializer.validated_data.get('currency', 'INR') != campaign.currency:
            raise ValidationError({'currency': 'Must match campaign currency.'})
        invoice = serializer.save()
        AdCampaignAudit.objects.create(campaign=campaign, actor=self.request.user, action='invoice_created',
                                       changes={'invoice_id': str(invoice.pk), 'amount': str(invoice.amount)})


class PaymentViewSet(AdminRecords):
    queryset = AdPayment.objects.select_related('invoice').order_by('-created_at')
    serializer_class = PaymentSerializer
    http_method_names = ['get', 'post', 'head', 'options']

    @transaction.atomic
    def perform_create(self, serializer):
        invoice = serializer.validated_data['invoice']
        AdCampaign.objects.select_for_update().get(pk=invoice.campaign_id)
        invoice = AdInvoice.objects.select_for_update().get(pk=invoice.pk)
        paid = invoice.payments.filter(status='recorded').aggregate(n=Sum('amount'))['n'] or 0
        if invoice.status != 'issued' or paid + serializer.validated_data['amount'] > invoice.amount:
            raise ValidationError({'amount': 'Invoice must be issued; recorded payments cannot exceed its amount.'})
        payment = serializer.save(recorded_by=self.request.user)
        AdCampaignAudit.objects.create(campaign_id=invoice.campaign_id, actor=self.request.user,
            action='payment_recorded', changes={'payment_id': str(payment.pk), 'amount': str(payment.amount)})

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def void(self, request, pk=None):
        payment = self.get_object()
        AdCampaign.objects.select_for_update().get(pk=payment.invoice.campaign_id)
        AdInvoice.objects.select_for_update().get(pk=payment.invoice_id)
        payment = AdPayment.objects.select_for_update().get(pk=payment.pk)
        reason = serializers.CharField(max_length=500).run_validation(request.data.get('reason', ''))
        if payment.status == 'void':
            if payment.void_reason != reason:
                raise ValidationError({'reason': 'Payment was already voided with a different reason.'})
            return Response(self.get_serializer(payment).data)
        payment.status, payment.void_reason = 'void', reason
        payment.save(update_fields=['status', 'void_reason', 'updated_at'])
        AdCampaignAudit.objects.create(campaign_id=payment.invoice.campaign_id, actor=request.user,
            action='payment_voided', changes={'payment_id': str(payment.pk), 'reason': reason})
        return Response(self.get_serializer(payment).data)


class ConversionSerializer(serializers.Serializer):
    advertiser_id = serializers.UUIDField()
    exposure_id = serializers.UUIDField()
    external_id = serializers.CharField(max_length=128)
    event_type = serializers.ChoiceField(choices=['lead', 'purchase', 'signup'])
    value = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, default=0)
    currency = serializers.CharField(min_length=3, max_length=3, default='INR')


class ConversionView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'ads_event'

    @extend_schema(request=ConversionSerializer, responses={200: OpenApiTypes.OBJECT, 201: OpenApiTypes.OBJECT},
                   tags=['Ads'], auth=[], parameters=[OpenApiParameter('X-Ad-Conversion-Key', str,
                       location=OpenApiParameter.HEADER, required=True, description='Advertiser server secret; never include in the APK.')])
    @transaction.atomic
    def post(self, request):
        serializer = ConversionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        advertiser = Advertiser.objects.select_for_update().filter(pk=data['advertiser_id'], is_active=True).first()
        digest = hashlib.sha256(request.headers.get('X-Ad-Conversion-Key', '').encode()).hexdigest()
        if not advertiser or not advertiser.conversion_key_hash or not constant_time_compare(digest, advertiser.conversion_key_hash):
            raise PermissionDenied('Invalid advertiser conversion key.')
        exposure = AdExposure.objects.filter(pk=data['exposure_id'], campaign__advertiser=advertiser).select_related('campaign').first()
        if not exposure or data['currency'] != exposure.campaign.currency:
            raise ValidationError({'exposure_id': 'Unknown exposure or currency mismatch.'})
        existing = AdConversion.objects.filter(advertiser=advertiser, external_id=data['external_id']).first()
        if existing:
            if any(getattr(existing, key) != data[key] for key in ('exposure_id', 'event_type', 'value', 'currency')):
                raise ValidationError({'external_id': 'Already used with a different payload.'})
            return Response({'recorded': False, 'id': str(existing.pk)})
        if not exposure.addeliveryevent_set.filter(event_type='click', created_at__gte=timezone.now() - timedelta(days=7)).exists():
            raise ValidationError({'exposure_id': 'A tracked click within 7 days is required.'})
        conversion = AdConversion.objects.create(advertiser=advertiser, exposure=exposure,
            **{k: data[k] for k in ('external_id', 'event_type', 'value', 'currency')})
        return Response({'recorded': True, 'id': str(conversion.pk)}, status=201)


class ClickThroughSerializer(serializers.Serializer):
    exposure_id = serializers.UUIDField()


class ClickThroughView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'ads_event'

    @extend_schema(request=ClickThroughSerializer, responses={200: OpenApiTypes.OBJECT}, tags=['Ads'])
    def post(self, request):
        from .services import AdService
        from .views import AdEventView, AdListView
        AdListView.require_tracking_identity(request)
        serializer = ClickThroughSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        exposure = AdExposure.objects.select_related('ad', 'variant').filter(pk=serializer.validated_data['exposure_id']).first()
        if not exposure:
            raise ValidationError({'exposure_id': 'Unknown exposure.'})
        destination = exposure.variant.destination_url if exposure.variant_id else exposure.ad.destination_url
        if not destination or not destination.startswith(('https://', 'http://')):
            raise ValidationError({'destination_url': 'No valid destination is configured.'})
        recorded = AdService.record_event(str(exposure.ad_id), 'click', AdService.actor_hash(AdEventView._event_actor(request)),
                                          exposure_id=exposure.pk)
        return Response({'recorded': recorded, 'destination_url': destination})
