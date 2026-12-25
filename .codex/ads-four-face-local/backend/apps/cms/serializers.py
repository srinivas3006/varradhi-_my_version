from rest_framework import serializers

from .models import CMSPage


class CMSPageSerializer(serializers.ModelSerializer):
    class Meta:
        model = CMSPage
        fields = ['id', 'title', 'slug', 'content', 'is_active', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']


class CMSPagePublicSerializer(serializers.ModelSerializer):
    class Meta:
        model = CMSPage
        fields = ['title', 'slug', 'content']
