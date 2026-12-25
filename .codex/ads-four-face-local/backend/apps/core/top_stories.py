"""Validation for editorial controls shared by article and UGC admin APIs."""
from django.utils import timezone
from rest_framework import serializers


class TopStorySerializerMixin:
    def _require_top_story_editor(self):
        request = self.context.get('request')
        if request is None:
            return
        user = request.user
        module = self.Meta.model._meta.app_label
        if not (user.is_authenticated and (
            getattr(user, 'is_admin', False) or module in (getattr(user, 'admin_modules', None) or [])
        )):
            raise serializers.ValidationError('Only authorized content editors can manage Top Stories.')

    def validate_is_top_story(self, value):
        self._require_top_story_editor()
        return value

    def validate_top_story_priority(self, value):
        self._require_top_story_editor()
        if not 0 <= value <= 1000:
            raise serializers.ValidationError('Priority must be between 0 and 1000.')
        return value

    def validate_top_story_expires_at(self, value):
        self._require_top_story_editor()
        if value is not None and value <= timezone.now():
            raise serializers.ValidationError('Highlight expiry must be in the future.')
        return value
