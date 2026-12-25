from rest_framework import serializers
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field

from .models import Poll, PollOption, UserVote, PollRegion
from apps.locations.models import State, District, Subdistrict, Village


class PollOptionSerializer(serializers.ModelSerializer):
    percentage = serializers.SerializerMethodField()

    class Meta:
        model = PollOption
        fields = ['id', 'label', 'sort_order', 'vote_count', 'percentage']

    def get_percentage(self, obj) -> float:
        total_votes = self.context.get('total_votes') or 0
        if not total_votes:
            return 0
        return round((obj.vote_count / total_votes) * 100, 1)


class PollSerializer(serializers.ModelSerializer):
    state_id = serializers.UUIDField(read_only=True, allow_null=True)
    district_id = serializers.UUIDField(read_only=True, allow_null=True)
    subdistrict_id = serializers.UUIDField(read_only=True, allow_null=True)
    village_id = serializers.UUIDField(read_only=True, allow_null=True)
    region_id = serializers.UUIDField(read_only=True, allow_null=True)
    options = serializers.SerializerMethodField()
    percentages = serializers.SerializerMethodField()
    total_votes = serializers.IntegerField(read_only=True)
    user_vote = serializers.SerializerMethodField()
    user_vote_option_id = serializers.SerializerMethodField()
    is_expired = serializers.BooleanField(read_only=True)

    class Meta:
        model = Poll
        fields = [
            'id', 'question', 'option_a', 'option_b',
            'vote_a_count', 'vote_b_count', 'total_votes',
            'options', 'percentages', 'user_vote', 'user_vote_option_id',
            'is_active', 'is_expired', 'ends_at', 'created_at',
            'coverage_level', 'state_id', 'district_id',
            'subdistrict_id', 'village_id', 'region_id',
        ]

    def get_options(self, obj) -> list:
        options = list(obj.options.all())
        if options:
            return PollOptionSerializer(
                options,
                many=True,
                context={'total_votes': obj.total_votes},
            ).data
        total = obj.total_votes
        return [
            {
                'id': 'a',
                'label': obj.option_a,
                'sort_order': 0,
                'vote_count': obj.vote_a_count,
                'percentage': round((obj.vote_a_count / total) * 100, 1) if total else 0,
            },
            {
                'id': 'b',
                'label': obj.option_b,
                'sort_order': 1,
                'vote_count': obj.vote_b_count,
                'percentage': round((obj.vote_b_count / total) * 100, 1) if total else 0,
            },
        ]

    def get_percentages(self, obj) -> dict:
        return obj.get_percentages()

    def get_user_vote(self, obj) -> str | None:
        vote = getattr(obj, '_user_vote', None)
        return vote.choice if vote else None

    def get_user_vote_option_id(self, obj) -> str | None:
        vote = getattr(obj, '_user_vote', None)
        return str(vote.option_id) if vote and vote.option_id else None


class VoteSubmitSerializer(serializers.Serializer):
    installation_secret = serializers.CharField(required=False, write_only=True, max_length=128)
    choice = serializers.ChoiceField(choices=['a', 'b'], required=False)
    option_id = serializers.UUIDField(required=False)

    def validate(self, attrs):
        if not attrs.get('choice') and not attrs.get('option_id'):
            raise serializers.ValidationError({'option_id': 'Provide option_id or legacy choice.'})
        return attrs


class UserVoteAdminSerializer(serializers.ModelSerializer):
    poll_id = serializers.UUIDField(source='poll.id', read_only=True)
    poll_question = serializers.CharField(source='poll.question', read_only=True)
    option_id = serializers.UUIDField(source='option.id', read_only=True, allow_null=True)
    option_label = serializers.CharField(source='option.label', read_only=True, allow_null=True)
    user_id = serializers.UUIDField(source='user.id', read_only=True, allow_null=True)
    user_email = serializers.EmailField(source='user.email', read_only=True, allow_null=True)
    voter_key_preview = serializers.SerializerMethodField()

    class Meta:
        model = UserVote
        fields = [
            'id',
            'poll_id',
            'poll_question',
            'option_id',
            'option_label',
            'choice',
            'user_id',
            'user_email',
            'voter_key_preview',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    @extend_schema_field(OpenApiTypes.STR)
    def get_voter_key_preview(self, obj):
        value = obj.voter_key or ''
        if not value:
            return ''
        return f'{value[:8]}...' if len(value) > 8 else '***'


class PollCreateSerializer(serializers.ModelSerializer):
    subdistrict_id = serializers.PrimaryKeyRelatedField(source='subdistrict', queryset=Subdistrict.objects.filter(is_active=True),
                                                       required=False, allow_null=True)
    village_id = serializers.PrimaryKeyRelatedField(source='village', queryset=Village.objects.filter(is_active=True),
                                                   required=False, allow_null=True)
    region_id = serializers.PrimaryKeyRelatedField(source='region', queryset=PollRegion.objects.filter(is_active=True),
                                                  required=False, allow_null=True)
    state_id = serializers.PrimaryKeyRelatedField(source='state', queryset=State.objects.filter(is_active=True),
                                                  required=False, allow_null=True)
    district_id = serializers.PrimaryKeyRelatedField(source='district', queryset=District.objects.filter(is_active=True),
                                                     required=False, allow_null=True)
    options = serializers.ListField(
        child=serializers.CharField(max_length=200, allow_blank=False),
        required=False,
        write_only=True,
        min_length=2,
        max_length=10,
    )

    class Meta:
        model = Poll
        fields = [
            'question', 'option_a', 'option_b', 'options',
            'article', 'is_active', 'ends_at',
            'coverage_level', 'state_id', 'district_id',
            'subdistrict_id', 'village_id', 'region_id',
        ]
        extra_kwargs = {
            'option_a': {'required': False, 'allow_blank': True},
            'option_b': {'required': False, 'allow_blank': True},
        }

    def validate_ends_at(self, value):
        from django.utils import timezone
        if value and value <= timezone.now():
            raise serializers.ValidationError('ends_at must be a future datetime.')
        return value

    def validate(self, attrs):
        from copy import copy
        from django.core.exceptions import ValidationError
        candidate = copy(self.instance) if self.instance else Poll()
        for key, value in attrs.items():
            if key != 'options':
                setattr(candidate, key, value)
        applicable = {
            'global': set(), 'state': {'state'}, 'district': {'state', 'district'},
            'mandal': {'state', 'district', 'subdistrict'},
            'village': {'state', 'district', 'subdistrict', 'village'},
            'municipality': {'state', 'region'}, 'assembly': {'state', 'region'},
        }.get(candidate.coverage_level, set())
        for field in {'state', 'district', 'subdistrict', 'village', 'region'} - applicable:
            setattr(candidate, field, None)
            attrs[field] = None
        try:
            candidate.clean()
        except ValidationError as exc:
            raise serializers.ValidationError(getattr(exc, 'message_dict', {'detail': exc.messages}))
        current = ([option.label for option in self.instance.options.all()]
                   or [self.instance.option_a, self.instance.option_b]) if self.instance else []
        if 'options' in attrs or not self.instance or any(key in attrs for key in ('option_a', 'option_b')):
            options = attrs.get('options')
            if options is None:
                options = (list(current) if len(current) >= 2 else
                           [self.instance.option_a, self.instance.option_b]) if self.instance else ['', '']
                for index, field in enumerate(('option_a', 'option_b')):
                    if field in attrs:
                        options[index] = attrs[field]
            cleaned = [str(option).strip() for option in options]
            if not 2 <= len(cleaned) <= 10 or any(not item for item in cleaned):
                raise serializers.ValidationError({'options': 'Provide between 2 and 10 nonblank options.'})
            if len({item.casefold() for item in cleaned}) != len(cleaned):
                raise serializers.ValidationError({'options': 'Options must be distinct.'})
            attrs.update(option_a=cleaned[0], option_b=cleaned[1])
            if not self.instance or cleaned != current:
                attrs['options'] = cleaned
            else:
                attrs.pop('options', None)
        if self.instance and (self.instance.votes.exists() or self.instance.total_votes):
            if 'options' in attrs:
                raise serializers.ValidationError({'options': 'Cannot change options after voting begins. Create a new poll.'})
            for field in ('question', 'coverage_level', 'state', 'district', 'subdistrict', 'village', 'region'):
                if field in attrs and attrs[field] != getattr(self.instance, field):
                    raise serializers.ValidationError({field: 'Cannot change the ballot or audience after voting begins.'})
        return attrs

    def create(self, validated_data):
        from django.db import transaction
        with transaction.atomic():
            if validated_data.get('region'):
                validated_data['region'] = PollRegion.objects.select_for_update().get(pk=validated_data['region'].pk)
                validated_data = self.validate(dict(validated_data))
            options = validated_data.pop('options')
            poll = super().create(validated_data)
            PollOption.objects.bulk_create([
                PollOption(poll=poll, label=label, sort_order=index)
                for index, label in enumerate(options)
            ])
        return poll

    def update(self, instance, validated_data):
        from django.db import transaction
        with transaction.atomic():
            self.instance = Poll.objects.select_for_update().get(pk=instance.pk)
            region = validated_data.get('region', self.instance.region)
            if region:
                region = PollRegion.objects.select_for_update().get(pk=region.pk)
                if 'region' in validated_data:
                    validated_data['region'] = region
                else:
                    self.instance.region = region
            validated_data = self.validate(dict(validated_data))
            options = validated_data.pop('options', None)
            poll = super().update(self.instance, validated_data)
            if options is not None:
                PollOption.objects.filter(poll=poll).delete()
                PollOption.objects.bulk_create([
                    PollOption(poll=poll, label=label, sort_order=index)
                    for index, label in enumerate(options)
                ])
        return poll


class PollRegionSerializer(serializers.ModelSerializer):
    state_id = serializers.PrimaryKeyRelatedField(source='state', queryset=State.objects.filter(is_active=True))
    village_ids = serializers.PrimaryKeyRelatedField(source='villages', many=True,
        queryset=Village.objects.filter(is_active=True, subdistrict__is_active=True,
            subdistrict__district__is_active=True, subdistrict__district__state__is_active=True))

    class Meta:
        model = PollRegion
        fields = ['id', 'name', 'kind', 'state_id', 'village_ids', 'source', 'is_active']
        read_only_fields = ['id']
        extra_kwargs = {'source': {'allow_blank': False}}

    def validate(self, attrs):
        state = attrs.get('state', getattr(self.instance, 'state', None))
        villages = attrs.get('villages')
        if self.instance and Poll.all_objects.filter(region=self.instance).exists():
            for field in ('name', 'kind', 'state', 'source'):
                if field in attrs and attrs[field] != getattr(self.instance, field):
                    raise serializers.ValidationError({field: 'Referenced regions are immutable. Create a new region revision.'})
            if villages is not None and {v.pk for v in villages} != set(self.instance.villages.values_list('pk', flat=True)):
                raise serializers.ValidationError({'village_ids': 'Referenced boundaries are immutable. Create a new region revision.'})
        if villages is None:
            villages = list(self.instance.villages.all()) if self.instance else []
        if not villages:
            raise serializers.ValidationError({'village_ids': 'Provide verified village mappings.'})
        if len({v.pk for v in villages}) != len(villages):
            raise serializers.ValidationError({'village_ids': 'Duplicate villages are not allowed.'})
        if any(v.subdistrict.district.state_id != state.pk for v in villages):
            raise serializers.ValidationError({'village_ids': 'All villages must belong to the selected state.'})
        kind = attrs.get('kind', getattr(self.instance, 'kind', None))
        active = attrs.get('is_active', getattr(self.instance, 'is_active', True))
        if active and PollRegion.objects.filter(state=state, kind=kind, is_active=True,
                villages__in=villages).exclude(pk=getattr(self.instance, 'pk', None)).exists():
            raise serializers.ValidationError({'village_ids': 'A village already belongs to an active region of this kind.'})
        return attrs

    def update(self, instance, validated_data):
        from django.db import transaction
        with transaction.atomic():
            self.instance = PollRegion.objects.select_for_update().get(pk=instance.pk)
            State.objects.select_for_update().get(pk=validated_data.get('state', self.instance.state).pk)
            validated_data = self.validate(dict(validated_data))
            return super().update(self.instance, validated_data)

    def create(self, validated_data):
        from django.db import transaction
        with transaction.atomic():
            # Serialize overlap validation for regions in the same state.
            State.objects.select_for_update().get(pk=validated_data['state'].pk)
            return super().create(self.validate(dict(validated_data)))
