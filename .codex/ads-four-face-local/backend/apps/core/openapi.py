from drf_spectacular.utils import inline_serializer
from rest_framework import serializers


def meta_serializer(name='EnvelopeMeta'):
    return inline_serializer(
        name=name,
        fields={
            'count': serializers.IntegerField(required=False, allow_null=True),
            'next': serializers.CharField(required=False, allow_null=True, allow_blank=True),
            'previous': serializers.CharField(required=False, allow_null=True, allow_blank=True),
        },
    )


def envelope_serializer(name, data_field, meta_name=None):
    return inline_serializer(
        name=name,
        fields={
            'data': data_field,
            'meta': meta_serializer(meta_name or f'{name}Meta'),
            'errors': serializers.JSONField(allow_null=True),
        },
    )


def list_envelope_serializer(name, item_serializer, meta_name=None):
    return envelope_serializer(name, item_serializer(many=True), meta_name=meta_name)


def object_envelope_serializer(name, serializer_class, meta_name=None):
    return envelope_serializer(name, serializer_class(), meta_name=meta_name)


def empty_envelope_serializer(name):
    return envelope_serializer(name, serializers.JSONField(allow_null=True))


def error_envelope_serializer(name='ErrorEnvelope'):
    return inline_serializer(
        name=name,
        fields={
            'data': serializers.JSONField(allow_null=True),
            'meta': serializers.DictField(),
            'errors': inline_serializer(
                name=f'{name}Errors',
                fields={
                    'code': serializers.IntegerField(),
                    'message': serializers.CharField(),
                    'details': serializers.JSONField(),
                },
            ),
        },
    )


ERROR_RESPONSE_EXAMPLES = {
    400: {
        'data': None,
        'meta': {},
        'errors': {
            'code': 400,
            'message': 'Validation error',
            'details': {'field': ['This field is required.']},
        },
    },
    401: {
        'data': None,
        'meta': {},
        'errors': {
            'code': 401,
            'message': 'Authentication credentials were not provided.',
            'details': {'detail': 'Authentication credentials were not provided.'},
        },
    },
    403: {
        'data': None,
        'meta': {},
        'errors': {
            'code': 403,
            'message': 'You do not have permission to perform this action.',
            'details': {'detail': 'You do not have permission to perform this action.'},
        },
    },
    404: {
        'data': None,
        'meta': {},
        'errors': {
            'code': 404,
            'message': 'Not found.',
            'details': {'detail': 'Not found.'},
        },
    },
    429: {
        'data': None,
        'meta': {},
        'errors': {
            'code': 429,
            'message': 'Request was throttled.',
            'details': {'detail': 'Request was throttled.'},
        },
    },
    500: {
        'data': None,
        'meta': {},
        'errors': {
            'code': 500,
            'message': 'Internal server error',
            'details': {},
        },
    },
}
