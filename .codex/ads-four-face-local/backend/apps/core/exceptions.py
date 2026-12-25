"""
Centralized exception handler. Converts all DRF exceptions into
the unified envelope format with meaningful HTTP status codes.
"""
import logging
from django.core.exceptions import PermissionDenied, ValidationError as DjangoValidationError
from django.http import Http404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler
from rest_framework.exceptions import APIException

logger = logging.getLogger(__name__)


def custom_exception_handler(exc, context):
    """
    Handles Django ORM exceptions that DRF doesn't catch by default,
    and logs all 5xx errors for monitoring.
    """
    # Convert Django's native exceptions to DRF equivalents
    if isinstance(exc, Http404):
        from rest_framework.exceptions import NotFound
        exc = NotFound()
    elif isinstance(exc, PermissionDenied):
        from rest_framework.exceptions import PermissionDenied as DRFPermissionDenied
        exc = DRFPermissionDenied()
    elif isinstance(exc, DjangoValidationError):
        from rest_framework.exceptions import ValidationError
        exc = ValidationError(detail=exc.message_dict if hasattr(exc, 'message_dict') else exc.messages)

    response = exception_handler(exc, context)

    if response is None:
        # Unhandled exception — log it and return 500
        logger.exception(
            'Unhandled exception in view %s',
            context.get('view', 'unknown'),
            exc_info=exc,
        )
        return Response(
            {'detail': 'Internal server error. Our team has been notified.'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    # Log 5xx errors
    if response.status_code >= 500:
        logger.error('5xx error: %s — %s', exc.__class__.__name__, str(exc))

    return response


class ServiceException(APIException):
    """
    Raise from service layer for business logic violations.
    E.g.: ServiceException("User has already voted on this poll.", code="already_voted")
    """
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = 'A service error occurred.'
    default_code = 'service_error'