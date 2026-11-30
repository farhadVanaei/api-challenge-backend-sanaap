import logging

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

from apps.exceptions import APIError, registered_status_code

logger = logging.getLogger(__name__)


def api_exception_handler(exc, context):
    """Return a JSON error for application, DRF, and unexpected exceptions."""
    if isinstance(exc, APIError):
        return Response({"detail": exc.detail}, status=registered_status_code(exc))

    response = exception_handler(exc, context)
    if response is not None:
        return response

    logger.error("Unhandled API error", exc_info=exc)
    return Response(
        {"detail": "A server error occurred."},
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
