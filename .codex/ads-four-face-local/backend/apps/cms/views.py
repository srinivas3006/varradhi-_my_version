from django.shortcuts import get_object_or_404
from django.views.generic import TemplateView
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, viewsets
from rest_framework.generics import RetrieveAPIView
from rest_framework.permissions import AllowAny

from apps.core.permissions import IsAdminUser
from apps.core.openapi import object_envelope_serializer

from .models import CMSPage
from .serializers import CMSPagePublicSerializer, CMSPageSerializer

PUBLIC_HTML_CMS_SLUGS = {
    'about-us',
    'contact-us',
    'editorial-guidelines',
    'privacy-policy',
    'terms-and-conditions',
}


class CMSPagePublicDetailView(RetrieveAPIView):
    serializer_class = CMSPagePublicSerializer
    permission_classes = [AllowAny]
    lookup_field = 'slug'

    @extend_schema(auth=[], tags=['CMS'], responses={200: object_envelope_serializer('CMSPagePublicEnvelope', CMSPagePublicSerializer)})
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        return CMSPage.objects.filter(is_active=True)


class CMSPagePublicHTMLView(TemplateView):
    template_name = 'cms_public_page.html'
    allowed_slugs = PUBLIC_HTML_CMS_SLUGS

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        slug = self.kwargs['slug']
        page = get_object_or_404(CMSPage, slug=slug, is_active=True)
        context['page'] = page
        context['site_name'] = 'Vaaradhi Telugu News'
        return context

    def dispatch(self, request, *args, **kwargs):
        if kwargs.get('slug') not in self.allowed_slugs:
            from django.http import Http404

            raise Http404('CMS page not found.')
        return super().dispatch(request, *args, **kwargs)


class CMSPageAdminViewSet(viewsets.ModelViewSet):
    serializer_class = CMSPageSerializer
    permission_classes = [IsAdminUser]
    queryset = CMSPage.objects.all().order_by('title')
    lookup_field = 'slug'
