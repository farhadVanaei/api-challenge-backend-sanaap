from rest_framework import status

from apps.exceptions import APIError, http_status


@http_status(status.HTTP_400_BAD_REQUEST)
class AccountError(APIError):
    """A user-management rule rejected the request."""

    default_detail = "The account request was rejected."
    expose_message = True
