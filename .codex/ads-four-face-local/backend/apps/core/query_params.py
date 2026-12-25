"""Typed query parameters with field-level API validation errors."""
from rest_framework import serializers


def query_int(request, name, default, *, min_value=None, max_value=None):
    field = serializers.IntegerField(min_value=min_value, max_value=max_value)
    try:
        return field.run_validation(request.query_params.get(name, default))
    except serializers.ValidationError as exc:
        raise serializers.ValidationError({name: exc.detail})
