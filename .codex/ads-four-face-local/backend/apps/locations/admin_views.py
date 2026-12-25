import os
import tempfile

from django.db.models import Q
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view, inline_serializer
from rest_framework import serializers, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.pagination import CursorPagination
from apps.core.permissions import IsAdminUser, IsContentReferenceReader
from apps.locations.models import District, LocationAlias, LocationImportBatch, State, Subdistrict, Village
from apps.locations.serializers import (
    DistrictAdminSerializer,
    LocationAliasAdminSerializer,
    LocationImportBatchSerializer,
    StateAdminSerializer,
    SubdistrictAdminSerializer,
    VillageAdminSerializer,
)
from apps.locations.services.import_service import LocationImportService


class _LocationAdminBase(APIView):
    permission_classes = [IsContentReferenceReader]
    model = None
    serializer_class = None
    search_fields = ()
    select_related = ()
    ordering = 'sort_order'
    secondary_ordering = 'name_en'

    def get_queryset(self, request):
        queryset = self.model.objects.all()
        if self.select_related:
            queryset = queryset.select_related(*self.select_related)
        q = (request.query_params.get('q') or '').strip()
        if q and self.search_fields:
            query = Q()
            for field in self.search_fields:
                query |= Q(**{f'{field}__icontains': q})
            queryset = queryset.filter(query)
        is_active = request.query_params.get('is_active')
        if is_active in {'true', 'false'}:
            queryset = queryset.filter(is_active=(is_active == 'true'))
        ordering = [self.ordering]
        if self.secondary_ordering and self.secondary_ordering != self.ordering:
            ordering.append(self.secondary_ordering)
        return self.apply_filters(queryset, request).order_by(*ordering)

    def apply_filters(self, queryset, request):
        return queryset

    def get_object(self, pk):
        queryset = self.model.objects.all()
        if self.select_related:
            queryset = queryset.select_related(*self.select_related)
        return get_object_or_404(queryset, id=pk)

    def serialize(self, obj=None, **kwargs):
        if obj is None and kwargs:
            return self.serializer_class(**kwargs)
        return self.serializer_class(obj, **kwargs)


class _LocationAdminListCreateView(_LocationAdminBase):
    @extend_schema(
        tags=['Admin Locations'],
        parameters=[
            OpenApiParameter('q', str, required=False),
            OpenApiParameter('is_active', bool, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
    )
    def get(self, request):
        paginator = CursorPagination()
        page = paginator.paginate_queryset(self.get_queryset(request), request, view=self)
        serializer = self.serialize(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @extend_schema(tags=['Admin Locations'])
    def post(self, request):
        serializer = self.serialize(data=request.data)
        serializer.is_valid(raise_exception=True)
        obj = serializer.save()
        return Response(self.serialize(obj).data, status=status.HTTP_201_CREATED)


class _LocationAdminDetailView(_LocationAdminBase):
    @extend_schema(tags=['Admin Locations'])
    def get(self, request, pk):
        return Response(self.serialize(self.get_object(pk)).data)

    @extend_schema(tags=['Admin Locations'])
    def patch(self, request, pk):
        obj = self.get_object(pk)
        serializer = self.serialize(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        obj = serializer.save()
        return Response(self.serialize(obj).data)

    @extend_schema(tags=['Admin Locations'])
    def delete(self, request, pk):
        obj = self.get_object(pk)
        obj.is_active = False
        obj.save(update_fields=['is_active', 'updated_at'])
        return Response(status=status.HTTP_204_NO_CONTENT)


class _LocationAdminToggleView(_LocationAdminBase):
    active_value = True

    @extend_schema(tags=['Admin Locations'], request=None)
    def post(self, request, pk):
        obj = self.get_object(pk)
        obj.is_active = self.active_value
        obj.save(update_fields=['is_active', 'updated_at'])
        return Response(self.serialize(obj).data)


class _LocationAdminBulkActionView(_LocationAdminBase):
    @extend_schema(
        tags=['Admin Locations'],
        request=inline_serializer(
            name='LocationAdminBulkActionRequest',
            fields={
                'ids': serializers.ListField(child=serializers.UUIDField(), allow_empty=False),
                'action': serializers.ChoiceField(choices=['activate', 'deactivate']),
            },
        ),
    )
    def post(self, request):
        ids = request.data.get('ids') or []
        action = request.data.get('action')
        if action not in {'activate', 'deactivate'}:
            return Response({'detail': 'Invalid action.'}, status=status.HTTP_400_BAD_REQUEST)
        updated = self.model.objects.filter(id__in=ids).update(is_active=(action == 'activate'))
        return Response({'updated': updated, 'action': action})


@extend_schema_view(
    get=extend_schema(operation_id='admin_api_locations_states_list'),
    post=extend_schema(operation_id='admin_api_locations_states_create'),
)
class StateAdminListCreateView(_LocationAdminListCreateView):
    model = State
    serializer_class = StateAdminSerializer
    search_fields = ('name_en', 'name_te', 'slug', 'code', 'lgd_state_code')


@extend_schema_view(
    get=extend_schema(operation_id='admin_api_locations_states_detail'),
    patch=extend_schema(operation_id='admin_api_locations_states_update'),
    delete=extend_schema(operation_id='admin_api_locations_states_delete'),
)
class StateAdminDetailView(_LocationAdminDetailView):
    model = State
    serializer_class = StateAdminSerializer
    search_fields = StateAdminListCreateView.search_fields


class StateAdminEnableView(_LocationAdminToggleView):
    model = State
    serializer_class = StateAdminSerializer
    active_value = True


class StateAdminDisableView(StateAdminEnableView):
    active_value = False


class StateAdminBulkActionView(_LocationAdminBulkActionView):
    model = State
    serializer_class = StateAdminSerializer


@extend_schema_view(
    get=extend_schema(operation_id='admin_api_locations_districts_list'),
    post=extend_schema(operation_id='admin_api_locations_districts_create'),
)
class DistrictAdminListCreateView(_LocationAdminListCreateView):
    model = District
    serializer_class = DistrictAdminSerializer
    search_fields = ('name_en', 'name_te', 'slug', 'code', 'lgd_district_code')
    select_related = ('state',)

    def apply_filters(self, queryset, request):
        state = request.query_params.get('state')
        if state:
            queryset = queryset.filter(state_id=state)
        return queryset


@extend_schema_view(
    get=extend_schema(operation_id='admin_api_locations_districts_detail'),
    patch=extend_schema(operation_id='admin_api_locations_districts_update'),
    delete=extend_schema(operation_id='admin_api_locations_districts_delete'),
)
class DistrictAdminDetailView(_LocationAdminDetailView):
    model = District
    serializer_class = DistrictAdminSerializer
    select_related = ('state',)


class DistrictAdminEnableView(_LocationAdminToggleView):
    model = District
    serializer_class = DistrictAdminSerializer
    select_related = ('state',)
    active_value = True


class DistrictAdminDisableView(DistrictAdminEnableView):
    active_value = False


class DistrictAdminBulkActionView(_LocationAdminBulkActionView):
    model = District
    serializer_class = DistrictAdminSerializer


@extend_schema_view(
    get=extend_schema(operation_id='admin_api_locations_subdistricts_list'),
    post=extend_schema(operation_id='admin_api_locations_subdistricts_create'),
)
class SubdistrictAdminListCreateView(_LocationAdminListCreateView):
    model = Subdistrict
    serializer_class = SubdistrictAdminSerializer
    search_fields = ('name_en', 'name_te', 'slug', 'code', 'lgd_subdistrict_code')
    select_related = ('district', 'district__state')

    def apply_filters(self, queryset, request):
        district = request.query_params.get('district')
        state = request.query_params.get('state')
        if district:
            queryset = queryset.filter(district_id=district)
        if state:
            queryset = queryset.filter(district__state_id=state)
        return queryset


@extend_schema_view(
    get=extend_schema(operation_id='admin_api_locations_subdistricts_detail'),
    patch=extend_schema(operation_id='admin_api_locations_subdistricts_update'),
    delete=extend_schema(operation_id='admin_api_locations_subdistricts_delete'),
)
class SubdistrictAdminDetailView(_LocationAdminDetailView):
    model = Subdistrict
    serializer_class = SubdistrictAdminSerializer
    select_related = ('district', 'district__state')


class SubdistrictAdminEnableView(_LocationAdminToggleView):
    model = Subdistrict
    serializer_class = SubdistrictAdminSerializer
    select_related = ('district', 'district__state')
    active_value = True


class SubdistrictAdminDisableView(SubdistrictAdminEnableView):
    active_value = False


class SubdistrictAdminBulkActionView(_LocationAdminBulkActionView):
    model = Subdistrict
    serializer_class = SubdistrictAdminSerializer


@extend_schema_view(
    get=extend_schema(operation_id='admin_api_locations_villages_list'),
    post=extend_schema(operation_id='admin_api_locations_villages_create'),
)
class VillageAdminListCreateView(_LocationAdminListCreateView):
    model = Village
    serializer_class = VillageAdminSerializer
    search_fields = ('name_en', 'name_te', 'slug', 'pincode', 'lgd_village_code')
    select_related = ('subdistrict', 'subdistrict__district', 'subdistrict__district__state')

    def apply_filters(self, queryset, request):
        subdistrict = request.query_params.get('subdistrict')
        district = request.query_params.get('district')
        state = request.query_params.get('state')
        pincode = request.query_params.get('pincode')
        if subdistrict:
            queryset = queryset.filter(subdistrict_id=subdistrict)
        if district:
            queryset = queryset.filter(subdistrict__district_id=district)
        if state:
            queryset = queryset.filter(subdistrict__district__state_id=state)
        if pincode:
            queryset = queryset.filter(pincode=pincode)
        return queryset


@extend_schema_view(
    get=extend_schema(operation_id='admin_api_locations_villages_detail'),
    patch=extend_schema(operation_id='admin_api_locations_villages_update'),
    delete=extend_schema(operation_id='admin_api_locations_villages_delete'),
)
class VillageAdminDetailView(_LocationAdminDetailView):
    model = Village
    serializer_class = VillageAdminSerializer
    select_related = ('subdistrict', 'subdistrict__district', 'subdistrict__district__state')


class VillageAdminEnableView(_LocationAdminToggleView):
    model = Village
    serializer_class = VillageAdminSerializer
    select_related = ('subdistrict', 'subdistrict__district', 'subdistrict__district__state')
    active_value = True


class VillageAdminDisableView(VillageAdminEnableView):
    active_value = False


class VillageAdminBulkActionView(_LocationAdminBulkActionView):
    model = Village
    serializer_class = VillageAdminSerializer


@extend_schema_view(
    get=extend_schema(operation_id='admin_api_locations_aliases_list'),
    post=extend_schema(operation_id='admin_api_locations_aliases_create'),
)
class LocationAliasAdminListCreateView(_LocationAdminListCreateView):
    model = LocationAlias
    serializer_class = LocationAliasAdminSerializer
    search_fields = ('alias', 'normalized_alias')
    select_related = ('state', 'district', 'subdistrict', 'village')
    ordering = 'normalized_alias'
    secondary_ordering = 'alias'

    def apply_filters(self, queryset, request):
        language = request.query_params.get('language')
        target_type = request.query_params.get('target_type')
        if language:
            queryset = queryset.filter(language=language)
        if target_type in {'state', 'district', 'subdistrict', 'village'}:
            queryset = queryset.filter(**{f'{target_type}__isnull': False})
        return queryset


@extend_schema_view(
    get=extend_schema(operation_id='admin_api_locations_aliases_detail'),
    patch=extend_schema(operation_id='admin_api_locations_aliases_update'),
    delete=extend_schema(operation_id='admin_api_locations_aliases_delete'),
)
class LocationAliasAdminDetailView(_LocationAdminDetailView):
    model = LocationAlias
    serializer_class = LocationAliasAdminSerializer
    select_related = ('state', 'district', 'subdistrict', 'village')


class LocationAliasAdminEnableView(_LocationAdminToggleView):
    model = LocationAlias
    serializer_class = LocationAliasAdminSerializer
    select_related = ('state', 'district', 'subdistrict', 'village')
    active_value = True


class LocationAliasAdminDisableView(LocationAliasAdminEnableView):
    active_value = False


class LocationAliasAdminBulkActionView(_LocationAdminBulkActionView):
    model = LocationAlias
    serializer_class = LocationAliasAdminSerializer


class LocationImportValidateView(APIView):
    permission_classes = [IsAdminUser]
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(
        tags=['Admin Locations'],
        request=inline_serializer(
            name='LocationImportValidateRequest',
            fields={'file': serializers.FileField()},
        ),
        responses={200: OpenApiTypes.OBJECT},
    )
    def post(self, request):
        file_obj = request.FILES.get('file')
        if not file_obj:
            return Response({'detail': 'file is required.'}, status=status.HTTP_400_BAD_REQUEST)
        path = _write_temp_upload(file_obj)
        try:
            report = LocationImportService().validate_csv(path)
            return Response(report.as_dict())
        finally:
            _safe_unlink(path)


class LocationImportRunView(APIView):
    permission_classes = [IsAdminUser]
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(
        tags=['Admin Locations'],
        request=inline_serializer(
            name='LocationImportRunRequest',
            fields={
                'file': serializers.FileField(),
                'source_name': serializers.CharField(required=False),
                'dry_run': serializers.BooleanField(required=False),
            },
        ),
        responses={200: LocationImportBatchSerializer, 201: LocationImportBatchSerializer},
    )
    def post(self, request):
        file_obj = request.FILES.get('file')
        if not file_obj:
            return Response({'detail': 'file is required.'}, status=status.HTTP_400_BAD_REQUEST)
        dry_run = str(request.data.get('dry_run', 'false')).lower() in {'1', 'true', 'yes'}
        source_name = request.data.get('source_name') or 'admin_upload'
        path = _write_temp_upload(file_obj)
        try:
            result = LocationImportService().import_csv(path, source_name=source_name, dry_run=dry_run, created_by=request.user)
            data = LocationImportBatchSerializer(result.batch).data
            data['created'] = result.created
            return Response(data, status=status.HTTP_200_OK if dry_run else status.HTTP_201_CREATED)
        finally:
            _safe_unlink(path)


class LocationImportHistoryView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Locations'], responses={200: LocationImportBatchSerializer(many=True)})
    def get(self, request):
        queryset = LocationImportBatch.objects.all().order_by('-created_at')
        status_filter = request.query_params.get('status')
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        paginator = CursorPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = LocationImportBatchSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class LocationImportDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Locations'], responses={200: LocationImportBatchSerializer})
    def get(self, request, batch_id):
        batch = get_object_or_404(LocationImportBatch, id=batch_id)
        return Response(LocationImportBatchSerializer(batch).data)


def _write_temp_upload(file_obj):
    suffix = os.path.splitext(file_obj.name or '')[1] or '.csv'
    handle = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    try:
        for chunk in file_obj.chunks():
            handle.write(chunk)
        return handle.name
    finally:
        handle.close()


def _safe_unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass
