from django.db.models import BooleanField, CharField, Exists, OuterRef, Prefetch, Q, Subquery, Value

from apps.ugc.models import UGCBookmark, UGCReaction, UserNewsSubmission, UserNewsSubmissionMedia
from apps.ugc.services.feed_ranking_service import (
    UGCFeedRankingService,
    canonical_district_q,
    canonical_state_q,
    canonical_subdistrict_q,
    canonical_village_q,
)


class UGCFeedAdapterService:
    @staticmethod
    def get_approved_ugc_queryset(
        user=None,
        location: dict | None = None,
        scope: str = 'main',
        language: str = 'all',
    ):
        queryset = (
            UserNewsSubmission.objects.select_related(
                'user',
                'user__ugc_profile',
                'canonical_state',
                'canonical_district',
                'canonical_district__state',
                'canonical_subdistrict',
                'canonical_subdistrict__district',
                'canonical_subdistrict__district__state',
                'canonical_village',
                'canonical_village__subdistrict',
                'canonical_village__subdistrict__district',
                'canonical_village__subdistrict__district__state',
            )
            .prefetch_related(Prefetch('media_items', queryset=UserNewsSubmissionMedia.objects.order_by('sort_order', 'created_at', 'id')))
            .filter(status=UserNewsSubmission.Status.APPROVED)
            .exclude(user__ugc_profile__is_blocked_uploader=True)
        )
        if language and language != 'all':
            queryset = queryset.filter(language=language)
        queryset = UGCFeedAdapterService._filter_publication_reach(queryset, user=user, location=location)
        if scope == 'local':
            queryset = UGCFeedAdapterService._filter_strict_location(queryset, user=user, location=location)
        queryset = UGCFeedAdapterService._with_engagement_state(queryset, user=user)
        return UGCFeedRankingService.rank_queryset(
            queryset,
            user=user,
            location=location,
            scope=scope,
        )

    @staticmethod
    def _with_engagement_state(queryset, *, user=None):
        if user and getattr(user, 'is_authenticated', False):
            reaction = UGCReaction.objects.filter(
                submission_id=OuterRef('pk'),
                user=user,
            ).values('reaction_type')[:1]
            bookmark = UGCBookmark.objects.filter(
                submission_id=OuterRef('pk'),
                user=user,
            )
            return queryset.annotate(
                my_reaction=Subquery(reaction, output_field=CharField()),
                is_bookmarked=Exists(bookmark),
            )
        return queryset.annotate(
            my_reaction=Value(None, output_field=CharField(null=True)),
            is_bookmarked=Value(False, output_field=BooleanField()),
        )

    @staticmethod
    def _filter_publication_reach(queryset, user=None, location: dict | None = None):
        resolved = UGCFeedRankingService._location_for(user, location=location)
        state = resolved.get('state') or ''
        district = resolved.get('district') or ''
        village = resolved.get('village') or ''
        subdistrict = resolved.get('subdistrict') or ''

        legacy_level_q = Q(media_metadata__publication_level__isnull=True) | Q(media_metadata__publication_level='')
        no_location_q = (
            (Q(state__isnull=True) | Q(state=''))
            & (Q(district__isnull=True) | Q(district=''))
            & (Q(subdistrict__isnull=True) | Q(subdistrict=''))
            & (Q(village__isnull=True) | Q(village=''))
            & Q(canonical_state__isnull=True)
            & Q(canonical_district__isnull=True)
            & Q(canonical_subdistrict__isnull=True)
            & Q(canonical_village__isnull=True)
        )
        no_district_or_local_q = (
            (Q(district__isnull=True) | Q(district=''))
            & (Q(subdistrict__isnull=True) | Q(subdistrict=''))
            & (Q(village__isnull=True) | Q(village=''))
            & Q(canonical_district__isnull=True)
            & Q(canonical_subdistrict__isnull=True)
            & Q(canonical_village__isnull=True)
        )

        visible_q = Q(media_metadata__publication_level='global') | (legacy_level_q & no_location_q)

        if state:
            state_reach_q = Q(media_metadata__publication_level='state') | (legacy_level_q & no_district_or_local_q)
            visible_q |= state_reach_q & (
                canonical_state_q(state) | Q(state__iexact=state)
            )
        if district:
            district_match = canonical_district_q(district) | Q(district__iexact=district)
            if state:
                district_match &= canonical_state_q(state) | Q(state__iexact=state)
            visible_q |= (Q(media_metadata__publication_level='district') | legacy_level_q) & district_match

        local_level_q = Q(media_metadata__publication_level='local') | legacy_level_q
        local_match = Q(pk__isnull=True)
        if village:
            local_match = canonical_village_q(village) | Q(village__iexact=village)
            if district:
                local_match &= canonical_district_q(district) | Q(district__iexact=district)
            if state:
                local_match &= canonical_state_q(state) | Q(state__iexact=state)
        elif subdistrict:
            no_village = Q(village='') & Q(canonical_village__isnull=True)
            local_match = no_village & (canonical_subdistrict_q(subdistrict) | Q(subdistrict__iexact=subdistrict))
            if district:
                local_match &= canonical_district_q(district) | Q(district__iexact=district)
            if state:
                local_match &= canonical_state_q(state) | Q(state__iexact=state)
        elif district:
            no_more_specific = (
                Q(village='')
                & Q(subdistrict='')
                & Q(canonical_village__isnull=True)
                & Q(canonical_subdistrict__isnull=True)
            )
            local_match = no_more_specific & (canonical_district_q(district) | Q(district__iexact=district))
            if state:
                local_match &= canonical_state_q(state) | Q(state__iexact=state)
        visible_q |= local_level_q & local_match

        return queryset.filter(visible_q)

    @staticmethod
    def _filter_strict_location(queryset, user=None, location: dict | None = None):
        resolved = UGCFeedRankingService._location_for(user, location=location)
        state = resolved.get('state') or ''
        district = resolved.get('district') or ''
        village = resolved.get('village') or ''
        subdistrict = resolved.get('subdistrict') or ''

        if village:
            queryset = queryset.filter(canonical_village_q(village) | Q(village__iexact=village))
            if district:
                queryset = queryset.filter(canonical_district_q(district) | Q(district__iexact=district))
            if state:
                queryset = queryset.filter(canonical_state_q(state) | Q(state__iexact=state))
            return queryset
        if subdistrict:
            queryset = queryset.filter(canonical_subdistrict_q(subdistrict) | Q(subdistrict__iexact=subdistrict))
            if district:
                queryset = queryset.filter(canonical_district_q(district) | Q(district__iexact=district))
            if state:
                queryset = queryset.filter(canonical_state_q(state) | Q(state__iexact=state))
            return queryset
        if district:
            queryset = queryset.filter(canonical_district_q(district) | Q(district__iexact=district))
            if state:
                queryset = queryset.filter(canonical_state_q(state) | Q(state__iexact=state))
            return queryset
        if state:
            return queryset.filter(canonical_state_q(state) | Q(state__iexact=state))
        return queryset.none()
