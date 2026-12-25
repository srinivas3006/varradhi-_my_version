import random

from django.core.cache import cache
from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsAdminUser
from apps.core.openapi import object_envelope_serializer

from .models import Quote
from .serializers import QuoteSerializer, RandomQuoteSerializer


ACTIVE_QUOTE_IDS_CACHE_KEY = 'quotes:active_ids'
ACTIVE_QUOTE_IDS_TTL = 60 * 5


class RandomQuoteView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(auth=[], tags=['Quotes'], responses={200: object_envelope_serializer('RandomQuoteEnvelope', RandomQuoteSerializer)})
    def get(self, request):
        quote = self._random_active_quote()
        if not quote:
            from rest_framework.exceptions import NotFound

            raise NotFound('No active quote found.')
        return Response(RandomQuoteSerializer(quote).data, status=status.HTTP_200_OK)

    @staticmethod
    def _random_active_quote():
        quote_ids = cache.get(ACTIVE_QUOTE_IDS_CACHE_KEY)
        if quote_ids is None:
            quote_ids = list(Quote.objects.filter(is_active=True).values_list('id', flat=True))
            cache.set(ACTIVE_QUOTE_IDS_CACHE_KEY, quote_ids, ACTIVE_QUOTE_IDS_TTL)
        if not quote_ids:
            return None

        quote_id = random.choice(quote_ids)
        quote = Quote.objects.filter(id=quote_id, is_active=True).first()
        if quote is None:
            cache.delete(ACTIVE_QUOTE_IDS_CACHE_KEY)
        return quote


class QuoteDetailView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(auth=[], tags=['Quotes'], responses={200: object_envelope_serializer('QuoteDetailEnvelope', RandomQuoteSerializer)})
    def get(self, request, quote_id):
        from django.shortcuts import get_object_or_404
        quote = get_object_or_404(Quote, pk=quote_id, is_active=True)
        return Response(RandomQuoteSerializer(quote).data)


class QuoteAdminViewSet(viewsets.ModelViewSet):
    serializer_class = QuoteSerializer
    permission_classes = [IsAdminUser]
    queryset = Quote.objects.all().order_by('-created_at')
