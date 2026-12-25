from django.apps import apps
from rest_framework import serializers

from .models import Feedback


class FeedbackPublicSerializer(serializers.ModelSerializer):
    class Meta:
        model = Feedback
        fields = ['id', 'type', 'subject', 'message', 'content_type', 'content_id',
                  'app_version', 'status', 'created_at', 'updated_at']
        read_only_fields = fields


class FeedbackCreateSerializer(serializers.ModelSerializer):
    subject = serializers.CharField(max_length=200)
    message = serializers.CharField(max_length=2000)
    device_id = serializers.CharField(max_length=255, required=False, allow_blank=True, write_only=True)

    class Meta:
        model = Feedback
        fields = ['type', 'subject', 'message', 'content_type', 'content_id', 'app_version', 'device_id']

    def validate(self, attrs):
        request = self.context['request']
        header_device = (request.headers.get('X-Device-ID') or '').strip()
        body_device = attrs.get('device_id', '')
        if len(header_device) > 255:
            raise serializers.ValidationError({'device_id': 'Ensure this field has no more than 255 characters.'})
        if header_device and body_device and header_device != body_device:
            raise serializers.ValidationError({'device_id': 'Device ID must match X-Device-ID.'})
        attrs['device_id'] = header_device or body_device
        if not request.user.is_authenticated and not attrs['device_id']:
            raise serializers.ValidationError({'device_id': 'Guest feedback requires a device ID.'})
        kind, content_id = attrs.get('content_type', ''), attrs.get('content_id')
        if bool(kind) != bool(content_id):
            raise serializers.ValidationError({'content_id': 'Provide content_type and content_id together.'})
        if kind:
            models = {
                'article': ('articles', 'Article'), 'ugc': ('ugc', 'UserNewsSubmission'),
                'ad': ('ads', 'AdBanner'), 'poster': ('posters', 'Poster'),
                'quote': ('quotes', 'Quote'), 'poll': ('polls', 'Poll'), 'video': ('articles', 'NewsVideo'),
            }
            if not apps.get_model(*models[kind]).objects.filter(pk=content_id).exists():
                raise serializers.ValidationError({'content_id': 'Referenced content was not found.'})
        return attrs


class FeedbackAdminSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source='user.email', read_only=True, allow_null=True)
    user_full_name = serializers.CharField(source='user.full_name', read_only=True, allow_null=True)

    class Meta:
        model = Feedback
        fields = FeedbackPublicSerializer.Meta.fields + [
            'user', 'user_email', 'user_full_name', 'device_id', 'admin_notes',
            'admin_reply', 'resolved_by', 'resolved_at',
        ]
        read_only_fields = fields


class FeedbackAdminUpdateSerializer(serializers.ModelSerializer):
    admin_notes = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    admin_reply = serializers.CharField(max_length=2000, required=False, allow_blank=True)

    class Meta:
        model = Feedback
        fields = ['status', 'admin_notes', 'admin_reply']

    def to_internal_value(self, data):
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({key: 'This field cannot be edited.' for key in sorted(unknown)})
        return super().to_internal_value(data)


class FeedbackFilterSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Feedback.Status.choices, required=False)
    type = serializers.ChoiceField(choices=Feedback.Type.choices, required=False)
    user_id = serializers.UUIDField(required=False)
    device_id = serializers.CharField(max_length=255, required=False)
    search = serializers.CharField(max_length=200, required=False)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)

    def validate(self, attrs):
        if attrs.get('date_from') and attrs.get('date_to') and attrs['date_from'] > attrs['date_to']:
            raise serializers.ValidationError({'date_to': 'Must be on or after date_from.'})
        return attrs


class FeedbackStatisticsSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    statuses = serializers.DictField(child=serializers.IntegerField())
