from django.urls import path
from drf_spectacular.utils import OpenApiResponse
from drf_spectacular.utils import extend_schema

from apps.core.openapi import list_envelope_serializer, object_envelope_serializer
from apps.posters.serializers import PosterAdminSerializer, PosterImageAdminSerializer
from apps.posters.views import (
    PosterCategoryAdminDetailView,
    PosterCategoryAdminListCreateView,
    PosterAdminDetailView,
    PosterAdminListCreateView,
    PosterImageAdminCreateView,
    PosterImageAdminDetailView,
)


class PosterCanonicalAdminListCreateView(PosterAdminListCreateView):
    @extend_schema(
        operation_id='admin_api_posters_list',
        tags=['Posters Admin'],
        responses={200: list_envelope_serializer('CanonicalPosterAdminListEnvelope', PosterAdminSerializer)},
    )
    def get(self, request):
        return super().get(request)

    @extend_schema(
        operation_id='admin_api_posters_create',
        tags=['Posters Admin'],
        request=PosterAdminSerializer,
        responses={201: object_envelope_serializer('CanonicalPosterAdminCreateEnvelope', PosterAdminSerializer)},
    )
    def post(self, request):
        return super().post(request)


class PosterCanonicalAdminDetailView(PosterAdminDetailView):
    @extend_schema(
        operation_id='admin_api_posters_retrieve',
        tags=['Posters Admin'],
        responses={200: object_envelope_serializer('CanonicalPosterAdminDetailEnvelope', PosterAdminSerializer)},
    )
    def get(self, request, poster_id):
        return super().get(request, poster_id)

    @extend_schema(
        operation_id='admin_api_posters_patch',
        tags=['Posters Admin'],
        request=PosterAdminSerializer,
        responses={200: object_envelope_serializer('CanonicalPosterAdminUpdateEnvelope', PosterAdminSerializer)},
    )
    def patch(self, request, poster_id):
        return super().patch(request, poster_id)

    @extend_schema(
        operation_id='admin_api_posters_delete',
        tags=['Posters Admin'],
        responses={204: OpenApiResponse(description='Poster deactivated.')},
    )
    def delete(self, request, poster_id):
        return super().delete(request, poster_id)


class PosterImageCanonicalAdminCreateView(PosterImageAdminCreateView):
    @extend_schema(
        operation_id='admin_api_posters_images_create',
        tags=['Posters Admin'],
        request=PosterImageAdminSerializer,
        responses={201: object_envelope_serializer('CanonicalPosterImageAdminCreateEnvelope', PosterImageAdminSerializer)},
    )
    def post(self, request, poster_id):
        return super().post(request, poster_id)


class PosterImageCanonicalAdminDetailView(PosterImageAdminDetailView):
    @extend_schema(
        operation_id='admin_api_posters_images_patch',
        tags=['Posters Admin'],
        request=PosterImageAdminSerializer,
        responses={200: object_envelope_serializer('CanonicalPosterImageAdminUpdateEnvelope', PosterImageAdminSerializer)},
    )
    def patch(self, request, poster_id, image_id):
        return super().patch(request, poster_id, image_id)

    @extend_schema(
        operation_id='admin_api_posters_images_delete',
        tags=['Posters Admin'],
        responses={204: OpenApiResponse(description='Poster image deactivated.')},
    )
    def delete(self, request, poster_id, image_id):
        return super().delete(request, poster_id, image_id)


urlpatterns = [
    path('categories/', PosterCategoryAdminListCreateView.as_view(), name='admin-poster-category-list-create'),
    path('categories/<uuid:category_id>/', PosterCategoryAdminDetailView.as_view(), name='admin-poster-category-detail'),
    path('', PosterCanonicalAdminListCreateView.as_view(), name='admin-poster-list-create'),
    path('<uuid:poster_id>/', PosterCanonicalAdminDetailView.as_view(), name='admin-poster-detail'),
    path('<uuid:poster_id>/images/', PosterImageCanonicalAdminCreateView.as_view(), name='admin-poster-image-create'),
    path('<uuid:poster_id>/images/<uuid:image_id>/', PosterImageCanonicalAdminDetailView.as_view(), name='admin-poster-image-detail'),
]
