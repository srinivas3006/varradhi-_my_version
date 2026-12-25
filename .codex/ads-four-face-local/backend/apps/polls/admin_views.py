from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema

from apps.core.pagination import CursorPagination
from apps.core.permissions import IsAdminUser
from apps.polls.models import Poll, PollOption, UserVote, PollRegion
from apps.polls.serializers import PollCreateSerializer, PollSerializer, UserVoteAdminSerializer, PollRegionSerializer
from apps.polls.services import PollService
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateAPIView
from rest_framework import serializers


class PollRegionFilterSerializer(serializers.Serializer):
    state_id = serializers.UUIDField(required=False)
    kind = serializers.ChoiceField(choices=['municipality', 'assembly'], required=False)


class PollRegionAdminListView(ListCreateAPIView):
    permission_classes = [IsAdminUser]
    serializer_class = PollRegionSerializer
    pagination_class = CursorPagination

    def get_queryset(self):
        queryset = PollRegion.objects.select_related('state').prefetch_related('villages')
        filters = PollRegionFilterSerializer(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        return queryset.filter(**filters.validated_data)


class PollRegionAdminDetailView(RetrieveUpdateAPIView):
    permission_classes = [IsAdminUser]
    serializer_class = PollRegionSerializer
    queryset = PollRegion.objects.select_related('state').prefetch_related('villages')
    http_method_names = ['get', 'patch', 'head', 'options']


class PollAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Polls'],
        parameters=[OpenApiParameter('is_active', bool, required=False)],
        responses={200: PollSerializer(many=True)},
    )
    def get(self, request):
        queryset = Poll.all_objects.filter(deleted_at__isnull=True).prefetch_related('options').order_by('-created_at', '-id')
        active = request.query_params.get('is_active')
        if active in {'true', 'false'}:
            queryset = queryset.filter(is_active=(active == 'true'))
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(PollSerializer(page, many=True, context={'request': request}).data)

    @extend_schema(
        tags=['Admin Polls'],
        request=PollCreateSerializer,
        responses={201: PollSerializer},
    )
    def post(self, request):
        serializer = PollCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        poll = serializer.save()
        poll = Poll.all_objects.prefetch_related('options').get(id=poll.id)
        return Response(PollSerializer(poll, context={'request': request}).data, status=status.HTTP_201_CREATED)


class PollAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    def get_poll(self, poll_id):
        return Poll.all_objects.prefetch_related('options').get(id=poll_id, deleted_at__isnull=True)

    @extend_schema(tags=['Admin Polls'], responses={200: PollSerializer})
    def get(self, request, poll_id):
        try:
            poll = self.get_poll(poll_id)
        except Poll.DoesNotExist:
            return Response({'detail': 'Poll not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(PollSerializer(poll, context={'request': request}).data)

    @extend_schema(tags=['Admin Polls'], request=PollCreateSerializer, responses={200: PollSerializer})
    def patch(self, request, poll_id):
        try:
            poll = self.get_poll(poll_id)
        except Poll.DoesNotExist:
            return Response({'detail': 'Poll not found.'}, status=status.HTTP_404_NOT_FOUND)
        serializer = PollCreateSerializer(poll, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        poll = serializer.save()
        poll = Poll.all_objects.prefetch_related('options').get(id=poll.id)
        return Response(PollSerializer(poll, context={'request': request}).data)

    @extend_schema(tags=['Admin Polls'], responses={204: None})
    def delete(self, request, poll_id):
        try:
            poll = self.get_poll(poll_id)
        except Poll.DoesNotExist:
            return Response({'detail': 'Poll not found.'}, status=status.HTTP_404_NOT_FOUND)
        poll.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PollAdminCloseView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Polls'], request=None, responses={200: PollSerializer})
    def post(self, request, poll_id):
        try:
            poll = Poll.all_objects.prefetch_related('options').get(id=poll_id, deleted_at__isnull=True)
        except Poll.DoesNotExist:
            return Response({'detail': 'Poll not found.'}, status=status.HTTP_404_NOT_FOUND)
        poll = PollService.manage(poll.pk, 'close')
        return Response(PollSerializer(poll, context={'request': request}).data)


class PollAdminReopenView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Polls'], request=None, responses={200: PollSerializer})
    def post(self, request, poll_id):
        try:
            poll = Poll.all_objects.prefetch_related('options').get(id=poll_id, deleted_at__isnull=True)
        except Poll.DoesNotExist:
            return Response({'detail': 'Poll not found.'}, status=status.HTTP_404_NOT_FOUND)
        poll = PollService.manage(poll.pk, 'reopen')
        return Response(PollSerializer(poll, context={'request': request}).data)


class PollAdminResetVotesView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(tags=['Admin Polls'], request=None, responses={200: PollSerializer})
    def post(self, request, poll_id):
        try:
            poll = Poll.all_objects.prefetch_related('options').get(id=poll_id, deleted_at__isnull=True)
        except Poll.DoesNotExist:
            return Response({'detail': 'Poll not found.'}, status=status.HTTP_404_NOT_FOUND)

        poll = PollService.manage(poll.pk, 'reset')
        poll = Poll.all_objects.prefetch_related('options').get(id=poll.id)
        return Response(PollSerializer(poll, context={'request': request}).data)


class PollAdminResultsView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        tags=['Admin Polls'],
        responses={200: OpenApiResponse(response=OpenApiTypes.OBJECT, description='Poll result totals and percentages.')},
    )
    def get(self, request, poll_id):
        try:
            poll = Poll.all_objects.prefetch_related('options').get(id=poll_id, deleted_at__isnull=True)
        except Poll.DoesNotExist:
            return Response({'detail': 'Poll not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response({
            'poll': PollSerializer(poll, context={'request': request}).data,
            'total_votes': poll.total_votes,
            'percentages': poll.get_percentages(),
        })


class PollVoteAdminListView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_polls_votes_list',
        tags=['Admin Polls'],
        parameters=[
            OpenApiParameter('poll', str, required=False),
            OpenApiParameter('option', str, required=False),
            OpenApiParameter('user', str, required=False),
            OpenApiParameter('created_from', str, required=False),
            OpenApiParameter('created_to', str, required=False),
            OpenApiParameter('cursor', str, required=False),
            OpenApiParameter('page_size', int, required=False),
        ],
        responses={200: UserVoteAdminSerializer(many=True)},
    )
    def get(self, request):
        queryset = self._base_queryset()
        params = request.query_params
        if params.get('poll'):
            queryset = queryset.filter(poll_id=params['poll'])
        if params.get('option'):
            queryset = queryset.filter(option_id=params['option'])
        if params.get('user'):
            queryset = queryset.filter(user_id=params['user'])
        if params.get('created_from'):
            queryset = queryset.filter(created_at__gte=params['created_from'])
        if params.get('created_to'):
            queryset = queryset.filter(created_at__lte=params['created_to'])
        paginator = CursorPagination()
        paginator.ordering = '-created_at'
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(UserVoteAdminSerializer(page, many=True).data)

    @staticmethod
    def _base_queryset():
        return UserVote.objects.select_related('poll', 'option', 'user').order_by('-created_at', '-id')


class PollVoteAdminDetailView(APIView):
    permission_classes = [IsAdminUser]

    @extend_schema(
        operation_id='admin_api_polls_votes_retrieve',
        tags=['Admin Polls'],
        responses={200: UserVoteAdminSerializer},
    )
    def get(self, request, vote_id):
        try:
            vote = PollVoteAdminListView._base_queryset().get(id=vote_id)
        except UserVote.DoesNotExist:
            return Response({'detail': 'Vote not found.'}, status=status.HTTP_404_NOT_FOUND)
        return Response(UserVoteAdminSerializer(vote).data)
