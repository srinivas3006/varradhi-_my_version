import base64
import math

from drf_spectacular.utils import OpenApiExample, OpenApiParameter, extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.utils.urls import remove_query_param, replace_query_param
from rest_framework.views import APIView

from apps.core.openapi import list_envelope_serializer
from apps.locations.selectors import active_districts, active_states, active_subdistricts, active_villages, search_locations
from apps.locations.serializers import DistrictSerializer, LocationSearchResultSerializer, StateSerializer, SubdistrictSerializer, VillageSerializer


class LocationCursorPagination:
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100
    cursor_query_param = 'cursor'

    def paginate_queryset(self, queryset, request):
        self.request = request
        self.page_size_value = self._page_size(request)
        self.offset = self._decode_cursor(request.query_params.get(self.cursor_query_param))
        rows = list(queryset[self.offset:self.offset + self.page_size_value + 1])
        self.has_next = len(rows) > self.page_size_value
        self.returned_count = min(len(rows), self.page_size_value)
        return rows[:self.page_size_value]

    def get_paginated_response(self, data):
        return Response({
            'results': data,
            'count': len(data),
            'next': self.get_next_link(),
            'previous': self.get_previous_link(),
        })

    def get_next_link(self):
        next_offset = self.offset + self.page_size_value
        if not self.has_next:
            return None
        return replace_query_param(self.request.build_absolute_uri(), self.cursor_query_param, self._encode_cursor(next_offset))

    def get_previous_link(self):
        if self.offset <= 0:
            return None
        previous_offset = max(0, self.offset - self.page_size_value)
        url = self.request.build_absolute_uri()
        if previous_offset == 0:
            return remove_query_param(url, self.cursor_query_param)
        return replace_query_param(url, self.cursor_query_param, self._encode_cursor(previous_offset))

    def _page_size(self, request):
        raw = request.query_params.get(self.page_size_query_param)
        try:
            value = int(raw) if raw else self.page_size
        except (TypeError, ValueError):
            value = self.page_size
        if value <= 0:
            value = self.page_size
        return min(value, self.max_page_size)

    @staticmethod
    def _encode_cursor(offset):
        return base64.urlsafe_b64encode(f'o:{offset}'.encode('ascii')).decode('ascii')

    @staticmethod
    def _decode_cursor(cursor):
        if not cursor:
            return 0
        try:
            decoded = base64.urlsafe_b64decode(cursor.encode('ascii')).decode('ascii')
            prefix, value = decoded.split(':', 1)
            if prefix != 'o':
                return 0
            return max(0, int(value))
        except Exception:
            return 0


class _PublicLocationListView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def paginate(self, queryset, serializer_class, request):
        paginator = LocationCursorPagination()
        page = paginator.paginate_queryset(queryset, request)
        serializer = serializer_class(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class StateListView(_PublicLocationListView):
    @extend_schema(
        auth=[],
        tags=['Locations'],
        parameters=[
            OpenApiParameter('cursor', str, required=False, description='Cursor returned by the previous response.'),
            OpenApiParameter('page_size', int, required=False, description='Items per page. Default 20, maximum 100.'),
        ],
        responses={200: list_envelope_serializer('LocationStateListEnvelope', StateSerializer)},
        examples=[
            OpenApiExample(
                'States',
                value={'data': [{'id': 'f8a4027c-86a6-4f81-b725-d4756314c90c', 'name_en': 'Telangana', 'name_te': '', 'slug': 'telangana', 'code': 'TS', 'sort_order': 1}], 'meta': {'count': 20, 'next': None, 'previous': None}, 'errors': None},
                response_only=True,
            )
        ],
    )
    def get(self, request):
        return self.paginate(active_states(), StateSerializer, request)


class DistrictListView(_PublicLocationListView):
    @extend_schema(
        auth=[],
        tags=['Locations'],
        parameters=[
            OpenApiParameter('state', str, required=False, description='State slug, code, or English name.'),
            OpenApiParameter('state_id', str, required=False, description='State UUID.'),
            OpenApiParameter('cursor', str, required=False, description='Cursor returned by the previous response.'),
            OpenApiParameter('page_size', int, required=False, description='Items per page. Default 20, maximum 100.'),
        ],
        responses={200: list_envelope_serializer('LocationDistrictListEnvelope', DistrictSerializer)},
    )
    def get(self, request):
        state = request.query_params.get('state', '')
        state_id = request.query_params.get('state_id', '')
        queryset = active_districts(
            state=state,
            state_id=state_id,
        )
        if not state and not state_id:
            queryset = queryset.order_by('id')
        return self.paginate(queryset, DistrictSerializer, request)


class SubdistrictListView(_PublicLocationListView):
    @extend_schema(
        auth=[],
        tags=['Locations'],
        parameters=[
            OpenApiParameter('state', str, required=False, description='State slug, code, or English name.'),
            OpenApiParameter('district', str, required=False, description='District slug, code, or English name.'),
            OpenApiParameter('district_id', str, required=False, description='District UUID.'),
            OpenApiParameter('cursor', str, required=False, description='Cursor returned by the previous response.'),
            OpenApiParameter('page_size', int, required=False, description='Items per page. Default 20, maximum 100.'),
        ],
        responses={200: list_envelope_serializer('LocationSubdistrictListEnvelope', SubdistrictSerializer)},
    )
    def get(self, request):
        state = request.query_params.get('state', '')
        district = request.query_params.get('district', '')
        district_id = request.query_params.get('district_id', '')
        queryset = active_subdistricts(
            state=state,
            district=district,
            district_id=district_id,
        )
        if not state and not district and not district_id:
            queryset = queryset.order_by('id')
        return self.paginate(queryset, SubdistrictSerializer, request)


class VillageListView(_PublicLocationListView):
    @extend_schema(
        auth=[],
        tags=['Locations'],
        parameters=[
            OpenApiParameter('state', str, required=False, description='State slug, code, or English name.'),
            OpenApiParameter('district', str, required=False, description='District slug, code, or English name.'),
            OpenApiParameter('subdistrict', str, required=False, description='Subdistrict/mandal slug, code, or English name.'),
            OpenApiParameter('subdistrict_id', str, required=False, description='Subdistrict UUID.'),
            OpenApiParameter('pincode', str, required=False),
            OpenApiParameter('cursor', str, required=False, description='Cursor returned by the previous response.'),
            OpenApiParameter('page_size', int, required=False, description='Items per page. Default 20, maximum 100.'),
        ],
        responses={200: list_envelope_serializer('LocationVillageListEnvelope', VillageSerializer)},
    )
    def get(self, request):
        state = request.query_params.get('state', '')
        district = request.query_params.get('district', '')
        subdistrict = request.query_params.get('subdistrict', '')
        subdistrict_id = request.query_params.get('subdistrict_id', '')
        pincode = request.query_params.get('pincode', '')
        queryset = active_villages(
            state=state,
            district=district,
            subdistrict=subdistrict,
            subdistrict_id=subdistrict_id,
            pincode=pincode,
        )
        if not state and not district and not subdistrict and not subdistrict_id and not pincode:
            queryset = queryset.order_by('id')
        return self.paginate(queryset, VillageSerializer, request)


class LocationSearchView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        auth=[],
        tags=['Locations'],
        parameters=[
            OpenApiParameter('q', str, required=True, description='Location name, slug, alias, or pincode.'),
            OpenApiParameter('limit', int, required=False, description='Maximum results, 1-50. Default 20.'),
        ],
        responses={200: list_envelope_serializer('LocationSearchEnvelope', LocationSearchResultSerializer)},
    )
    def get(self, request):
        query = request.query_params.get('q', '')
        limit = request.query_params.get('limit', 20)
        results = [self._serialize_result(kind, obj) for kind, obj in search_locations(query, limit=limit)]
        return Response(LocationSearchResultSerializer(results, many=True).data)

    @staticmethod
    def _serialize_result(kind, obj):
        if kind == 'state':
            return {
                'type': kind,
                'id': obj.id,
                'name_en': obj.name_en,
                'name_te': obj.name_te,
                'slug': obj.slug,
                'state': obj.name_en,
                'district': '',
                'subdistrict': '',
                'pincode': '',
            }
        if kind == 'district':
            return {
                'type': kind,
                'id': obj.id,
                'name_en': obj.name_en,
                'name_te': obj.name_te,
                'slug': obj.slug,
                'state': obj.state.name_en,
                'district': obj.name_en,
                'subdistrict': '',
                'pincode': '',
            }
        if kind == 'subdistrict':
            return {
                'type': kind,
                'id': obj.id,
                'name_en': obj.name_en,
                'name_te': obj.name_te,
                'slug': obj.slug,
                'state': obj.district.state.name_en,
                'district': obj.district.name_en,
                'subdistrict': obj.name_en,
                'pincode': '',
            }
        return {
            'type': kind,
            'id': obj.id,
            'name_en': obj.name_en,
            'name_te': obj.name_te,
            'slug': obj.slug,
            'state': obj.subdistrict.district.state.name_en,
            'district': obj.subdistrict.district.name_en,
            'subdistrict': obj.subdistrict.name_en,
            'pincode': obj.pincode,
        }


class LocationNearestView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        auth=[],
        tags=['Locations'],
        parameters=[
            OpenApiParameter('lat', float, required=True, description='Latitude between -90 and 90.'),
            OpenApiParameter('lng', float, required=True, description='Longitude between -180 and 180.'),
            OpenApiParameter('max_distance_km', float, required=False, description='Search radius. Default 100 km, maximum 500 km.'),
        ],
        responses={200: dict},
    )
    def get(self, request):
        latitude = self._coordinate(request.query_params.get('lat'), 'lat', -90, 90)
        longitude = self._coordinate(request.query_params.get('lng'), 'lng', -180, 180)
        max_distance = self._coordinate(
            request.query_params.get('max_distance_km', 100),
            'max_distance_km',
            0.1,
            500,
        )

        latitude_delta = max_distance / 111.0
        longitude_delta = max_distance / max(1.0, 111.0 * math.cos(math.radians(latitude)))
        candidates = active_villages().filter(
            latitude__isnull=False,
            longitude__isnull=False,
            latitude__gte=latitude - latitude_delta,
            latitude__lte=latitude + latitude_delta,
            longitude__gte=longitude - longitude_delta,
            longitude__lte=longitude + longitude_delta,
        )

        nearest = None
        nearest_distance = None
        for village in candidates.iterator(chunk_size=1000):
            distance = self._haversine(
                latitude,
                longitude,
                float(village.latitude),
                float(village.longitude),
            )
            if nearest_distance is None or distance < nearest_distance:
                nearest = village
                nearest_distance = distance

        if nearest is None or nearest_distance > max_distance:
            raise NotFound('No mapped village was found within the requested distance.')

        subdistrict = nearest.subdistrict
        district = subdistrict.district
        state = district.state
        return Response({
            'village': VillageSerializer(nearest).data,
            'subdistrict': SubdistrictSerializer(subdistrict).data,
            'district': DistrictSerializer(district).data,
            'state': StateSerializer(state).data,
            'distance_km': round(nearest_distance, 3),
        })

    @staticmethod
    def _coordinate(raw_value, field, minimum, maximum):
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            raise ValidationError({field: f'{field} must be a number.'})
        if not math.isfinite(value) or not minimum <= value <= maximum:
            raise ValidationError({field: f'{field} must be between {minimum} and {maximum}.'})
        return value

    @staticmethod
    def _haversine(lat1, lng1, lat2, lng2):
        lat1, lng1, lat2, lng2 = map(math.radians, (lat1, lng1, lat2, lng2))
        dlat = lat2 - lat1
        dlng = lng2 - lng1
        value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
        return 6371.0088 * 2 * math.asin(min(1.0, math.sqrt(value)))
