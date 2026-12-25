from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.core.query_params import query_int

from apps.accounts.location_profile_service import (
    apply_home_location,
    canonical_payload_from_ids,
    location_identity,
    payload_from_user,
)
from apps.accounts.models import UserFollowedLocation, UserRecentLocation
from apps.accounts.serializers import (
    CanonicalLocationInputSerializer,
    CanonicalLocationProfileSerializer,
    FollowLocationInputSerializer,
    UserFollowedLocationSerializer,
    UserRecentLocationSerializer,
)
from apps.core.openapi import list_envelope_serializer, object_envelope_serializer
from apps.locations.selectors import active_districts, active_subdistricts, active_villages
from apps.locations.serializers import DistrictSerializer, SubdistrictSerializer, VillageSerializer


class SuggestedNearbyLocationSerializer(serializers.Serializer):
    districts = serializers.ListField(child=serializers.DictField(), required=False)
    subdistricts = serializers.ListField(child=serializers.DictField(), required=False)
    villages = serializers.ListField(child=serializers.DictField(), required=False)


class UserLocationProfileView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['User Locations'],
        responses={200: object_envelope_serializer('CanonicalUserLocationProfileEnvelope', CanonicalLocationProfileSerializer)},
    )
    def get(self, request):
        return Response(_profile_payload(request.user))

    @extend_schema(
        tags=['User Locations'],
        request=CanonicalLocationInputSerializer,
        responses={200: object_envelope_serializer('CanonicalUserLocationProfileUpdateEnvelope', CanonicalLocationProfileSerializer)},
    )
    def patch(self, request):
        serializer = CanonicalLocationInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = _validated_payload(serializer.validated_data)
        apply_home_location(request.user, payload)
        _upsert_recent(request.user, payload)
        return Response(_profile_payload(request.user), status=status.HTTP_200_OK)


class FollowedLocationListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['User Locations'],
        responses={200: list_envelope_serializer('FollowedLocationListEnvelope', UserFollowedLocationSerializer)},
    )
    def get(self, request):
        queryset = _followed_queryset(request.user)
        return Response(UserFollowedLocationSerializer(queryset, many=True).data)

    @extend_schema(
        tags=['User Locations'],
        request=FollowLocationInputSerializer,
        responses={201: object_envelope_serializer('FollowedLocationCreateEnvelope', UserFollowedLocationSerializer)},
    )
    def post(self, request):
        serializer = FollowLocationInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = _validated_payload(serializer.validated_data)
        location_type, location_id = location_identity(payload)
        fields = _location_fields(payload)
        obj, _created = UserFollowedLocation.objects.update_or_create(
            user=request.user,
            **{f'{location_type}_id': location_id},
            defaults={**fields, 'label': serializer.validated_data.get('label') or UserFollowedLocation.Label.FAVORITE, 'is_active': True},
        )
        _upsert_recent(request.user, payload)
        obj = _followed_queryset(request.user).get(id=obj.id)
        return Response(UserFollowedLocationSerializer(obj).data, status=status.HTTP_201_CREATED)


class FollowedLocationDetailView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['User Locations'],
        responses={204: None},
    )
    def delete(self, request, location_id):
        try:
            obj = UserFollowedLocation.objects.get(id=location_id, user=request.user, is_active=True)
        except UserFollowedLocation.DoesNotExist:
            return Response({'detail': 'Followed location not found.'}, status=status.HTTP_404_NOT_FOUND)
        obj.is_active = False
        obj.save(update_fields=['is_active', 'updated_at'])
        return Response(status=status.HTTP_204_NO_CONTENT)


class RecentLocationListView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=['User Locations'],
        responses={200: list_envelope_serializer('RecentLocationListEnvelope', UserRecentLocationSerializer)},
    )
    def get(self, request):
        queryset = _recent_queryset(request.user)[:20]
        return Response(UserRecentLocationSerializer(queryset, many=True).data)


class GuestLocationProfileView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        auth=[],
        tags=['User Locations'],
        responses={200: object_envelope_serializer('GuestLocationProfileEnvelope', CanonicalLocationProfileSerializer)},
    )
    def get(self, request):
        return Response(request.session.get('guest_location_profile') or _empty_profile())

    @extend_schema(
        auth=[],
        tags=['User Locations'],
        request=CanonicalLocationInputSerializer,
        responses={200: object_envelope_serializer('GuestLocationProfileUpdateEnvelope', CanonicalLocationProfileSerializer)},
    )
    def patch(self, request):
        serializer = CanonicalLocationInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = _validated_payload(serializer.validated_data)
        data = _payload_to_response(payload, location_updated_at=timezone.now())
        request.session['guest_location_profile'] = data
        request.session.modified = True
        return Response(data, status=status.HTTP_200_OK)


class SuggestedNearbyLocationView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        auth=[],
        tags=['User Locations'],
        parameters=[
            OpenApiParameter('state_id', str, required=False),
            OpenApiParameter('district_id', str, required=False),
            OpenApiParameter('subdistrict_id', str, required=False),
            OpenApiParameter('limit', int, required=False),
        ],
        responses={200: object_envelope_serializer('SuggestedNearbyLocationEnvelope', SuggestedNearbyLocationSerializer)},
    )
    def get(self, request):
        limit = max(1, min(query_int(request, 'limit', 20), 50))
        state_id = request.query_params.get('state_id', '')
        district_id = request.query_params.get('district_id', '')
        subdistrict_id = request.query_params.get('subdistrict_id', '')
        if subdistrict_id:
            villages = active_villages(subdistrict_id=subdistrict_id)[:limit]
            return Response({'villages': VillageSerializer(villages, many=True).data})
        if district_id:
            subdistricts = active_subdistricts(district_id=district_id)[:limit]
            return Response({'subdistricts': SubdistrictSerializer(subdistricts, many=True).data})
        if state_id:
            districts = active_districts(state_id=state_id)[:limit]
            return Response({'districts': DistrictSerializer(districts, many=True).data})
        return Response({'districts': [], 'subdistricts': [], 'villages': []})


def _validated_payload(data) -> object:
    try:
        return canonical_payload_from_ids(data)
    except DjangoValidationError as exc:
        raise ValidationError(getattr(exc, 'message_dict', None) or getattr(exc, 'messages', None) or str(exc)) from exc


def _location_dict(obj):
    if not obj:
        return None
    return {
        'id': obj.id,
        'name_en': obj.name_en,
        'name_te': getattr(obj, 'name_te', ''),
        'slug': obj.slug,
        'code': getattr(obj, 'code', '') or getattr(obj, 'lgd_village_code', '') or '',
    }


def _profile_payload(user):
    payload = payload_from_user(user)
    return _payload_to_response(payload, location_updated_at=getattr(user, 'location_updated_at', None), legacy={
        'state': getattr(user, 'location_state', '') or '',
        'district': getattr(user, 'location_district', '') or '',
        'subdistrict': getattr(user, 'location_subdistrict', '') or '',
        'village': getattr(user, 'location_village', '') or '',
    })


def _payload_to_response(payload, *, location_updated_at=None, legacy=None):
    legacy = legacy or payload.as_text()
    return {
        'location_type': payload.most_specific_type,
        'location_id': payload.most_specific_id,
        'state': _location_dict(payload.state),
        'district': _location_dict(payload.district),
        'subdistrict': _location_dict(payload.subdistrict),
        'village': _location_dict(payload.village),
        'legacy': legacy,
        'location_updated_at': location_updated_at,
    }


def _empty_profile():
    return {
        'location_type': '',
        'location_id': None,
        'state': None,
        'district': None,
        'subdistrict': None,
        'village': None,
        'legacy': {'state': '', 'district': '', 'subdistrict': '', 'village': ''},
        'location_updated_at': None,
    }


def _location_fields(payload):
    return {
        'state': payload.state if payload.most_specific_type == 'state' else None,
        'district': payload.district if payload.most_specific_type == 'district' else None,
        'subdistrict': payload.subdistrict if payload.most_specific_type == 'subdistrict' else None,
        'village': payload.village,
    }


def _upsert_recent(user, payload):
    location_type, location_id = location_identity(payload)
    if not location_type or not location_id:
        return None
    obj, _created = UserRecentLocation.objects.update_or_create(
        user=user,
        **{location_type: location_id},
        defaults={**_location_fields(payload), 'used_at': timezone.now()},
    )
    return obj


def _followed_queryset(user):
    return (
        UserFollowedLocation.objects.filter(user=user, is_active=True)
        .select_related('state', 'district', 'district__state', 'subdistrict', 'subdistrict__district', 'subdistrict__district__state', 'village', 'village__subdistrict', 'village__subdistrict__district', 'village__subdistrict__district__state')
        .order_by('-updated_at')
    )


def _recent_queryset(user):
    return (
        UserRecentLocation.objects.filter(user=user)
        .select_related('state', 'district', 'district__state', 'subdistrict', 'subdistrict__district', 'subdistrict__district__state', 'village', 'village__subdistrict', 'village__subdistrict__district', 'village__subdistrict__district__state')
        .order_by('-used_at')
    )
