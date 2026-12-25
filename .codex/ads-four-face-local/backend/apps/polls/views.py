import logging
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from rest_framework import status
from rest_framework.throttling import ScopedRateThrottle
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from drf_spectacular.types import OpenApiTypes

from apps.core.permissions import IsAdminUser
from apps.core.openapi import list_envelope_serializer, object_envelope_serializer
from .models import Poll, UserVote
from .serializers import PollSerializer, VoteSubmitSerializer, PollCreateSerializer
from .services import PollService
from .targeting import audience_q, request_location
from apps.core.pagination import CursorPagination
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger(__name__)


def _get_poll_with_user_vote(poll, request):
    """
    Attach the user's existing vote to the poll object
    to avoid N+1 in the serializer.
    """
    user = getattr(request, 'user', None)
    voter_filter = {'poll': poll}
    if user and user.is_authenticated:
        voter_filter['user'] = user
    else:
        voter_filter['voter_key'] = PollService.voter_key_for_request(request)
    try:
        poll._user_vote = UserVote.objects.get(**voter_filter)
    except UserVote.DoesNotExist:
        poll._user_vote = None
    return poll


class PollDetailView(APIView):
    """
    GET  /api/v1/polls/{id}/       — Poll with live percentages
    POST /api/v1/polls/{id}/vote/  — Submit vote
    """
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        operation_id='api_v1_polls_retrieve',
        tags=['Polls'],
        responses={200: object_envelope_serializer('PollDetailEnvelope', PollSerializer)},
    )
    def get(self, request, poll_id):
        try:
            poll = Poll.objects.prefetch_related('options').filter(audience_q(request_location(request))).get(id=poll_id, is_active=True)
        except Poll.DoesNotExist:
            from rest_framework.exceptions import NotFound
            raise NotFound('Poll not found.')

        poll = _get_poll_with_user_vote(poll, request)
        serializer = PollSerializer(poll, context={'request': request})
        response = Response(serializer.data)
        response['Cache-Control'] = 'private, no-store'
        return response


class PollVoteView(APIView):
    """POST /api/v1/polls/{poll_id}/vote/"""
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'poll_vote'

    @extend_schema(
        auth=[],
        operation_id='api_v1_polls_vote',
        tags=['Polls'],
        request=VoteSubmitSerializer,
        responses={200: object_envelope_serializer('PollVoteEnvelope', PollSerializer)},
    )
    def post(self, request, poll_id):
        serializer = VoteSubmitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        poll = PollService.submit_vote(
            user=request.user,
            poll_id=poll_id,
            voter_key=PollService.voter_key_for_request(request),
            choice=serializer.validated_data.get('choice', ''),
            option_id=serializer.validated_data.get('option_id'),
            audience_location=request_location(request),
        )

        poll = _get_poll_with_user_vote(poll, request)
        return Response(
            PollSerializer(poll, context={'request': request}).data,
            status=status.HTTP_200_OK,
        )


class PollListView(APIView):
    """GET /api/v1/polls/ — Active polls list"""
    permission_classes = [AllowAny]

    @extend_schema(
        auth=[],
        operation_id='api_v1_polls_list',
        tags=['Polls'],
        responses={200: list_envelope_serializer('PollListEnvelope', PollSerializer)},
        parameters=[OpenApiParameter('cursor', str), OpenApiParameter('page_size', int),
            OpenApiParameter('X-Device-ID', str, location=OpenApiParameter.HEADER),
            OpenApiParameter('X-Installation-Secret', str, location=OpenApiParameter.HEADER,
                             description='Guest installation credential for regional polls; never put in URLs.')],
    )
    def get(self, request):
        queryset = Poll.objects.filter(is_active=True).filter(
            Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now())
        ).filter(audience_q(request_location(request))).prefetch_related('options').order_by('-created_at', '-id')
        paginator = CursorPagination()
        polls = list(paginator.paginate_queryset(queryset, request, view=self))
        # Batch-fetch user votes to avoid N+1
        vote_filter = {'poll_id__in': [p.id for p in polls]}
        if request.user.is_authenticated:
            vote_filter['user'] = request.user
        else:
            vote_filter['voter_key'] = PollService.voter_key_for_request(request)
        user_votes = {v.poll_id: v for v in UserVote.objects.filter(**vote_filter)}
        for poll in polls:
            poll._user_vote = user_votes.get(poll.id)
        serializer = PollSerializer(polls, many=True, context={'request': request})
        response = paginator.get_paginated_response(serializer.data)
        response['Cache-Control'] = 'private, no-store'
        return response


class PollAdminCreateView(APIView):
    """Admin poll create."""
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Polls'], request=PollCreateSerializer, responses={201: object_envelope_serializer('PollCreateEnvelope', PollSerializer)})
    def post(self, request):
        serializer = PollCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        poll = serializer.save()
        poll = Poll.objects.prefetch_related('options').get(id=poll.id)
        return Response(PollSerializer(poll, context={'request': request}).data, status=201)
