from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken


def token_from_scope(scope) -> str | None:
    raw = scope.get("query_string", b"")
    if isinstance(raw, str):
        raw = raw.encode()
    values = parse_qs(raw.decode()).get("token")
    if not values or not values[0]:
        return None
    return values[0]


def user_from_token(token: str):
    user_model = get_user_model()
    try:
        access = AccessToken(token)
        return user_model.objects.get(pk=access["user_id"], is_active=True)
    except (TokenError, user_model.DoesNotExist, KeyError, ValueError):
        return AnonymousUser()


class JWTAuthMiddleware:
    """Authenticate a websocket from a short-lived access token query parameter.

    Browsers cannot set an Authorization header on the websocket handshake.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        token = token_from_scope(scope)
        if token is None:
            scope["user"] = AnonymousUser()
        else:
            scope["user"] = await database_sync_to_async(user_from_token)(token)
        return await self.app(scope, receive, send)
