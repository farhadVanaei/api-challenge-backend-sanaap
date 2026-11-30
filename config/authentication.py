from rest_framework_simplejwt.authentication import JWTAuthentication

from config.telemetry import span


class TracingJWTAuthentication(JWTAuthentication):
    """JWT authentication with a span that does not record the token."""

    def authenticate(self, request):
        with span("Authentication", {"auth.scheme": "bearer"}):
            return super().authenticate(request)
