from drf_spectacular.extensions import OpenApiAuthenticationExtension

DOCUMENT_NOTIFICATION_DESCRIPTION = """\
WebSocket that pushes document notifications. Swagger cannot open this socket,
so **Try it out** does not connect. Use a WebSocket client with the access token
from `POST /api/auth/token/`.

**URL:** `ws://localhost:8080/ws/documents/?token=<access>`

Pass the access token in the `token` query parameter. Browsers cannot set an
`Authorization` header on the handshake. Do not send the refresh token.
Admin, Editor, and Viewer can connect. A missing token, an invalid token, or a
user who cannot view documents closes the socket with code `4401`.

The server sends JSON text frames. The client does not send commands.
Each message has `event`, `document_id`, `title`, and `updated_at`.

- `document.created` is sent after a document upload is committed.
- `document.updated` is sent after a document update is committed.

Deletes are not sent. Celery processing-status changes are not sent; refetch
the document for those. Messages do not include file bytes, object keys, or
storage credentials. An open socket stays open if that user's role is removed
later. The next connection checks the current role.

Browser:

```javascript
const socket = new WebSocket(
  `ws://localhost:8080/ws/documents/?token=${accessToken}`
);
socket.onmessage = (message) => {
  const notification = JSON.parse(message.data);
  console.log(notification.event, notification.document_id, notification.title);
};
```

Python (`websockets` is already installed with the API):

```python
import asyncio
import json
import websockets

async def listen(access_token):
    url = f"ws://localhost:8080/ws/documents/?token={access_token}"
    async with websockets.connect(url) as socket:
        notification = json.loads(await socket.recv())
        print(notification)

asyncio.run(listen(access_token))
```
"""


class JWTAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "config.authentication.TracingJWTAuthentication"
    name = "bearerAuth"

    def get_security_definition(self, _auto_schema):
        return {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": "JWT access token returned by POST /api/auth/token/.",
        }


def add_document_notifications(result, generator, request, public):
    """Document the WebSocket. OpenAPI has no socket operation, so this is a GET upgrade."""
    del generator, request, public
    schemas = result.setdefault("components", {}).setdefault("schemas", {})
    schemas["DocumentNotification"] = {
        "type": "object",
        "additionalProperties": False,
        "required": ["event", "document_id", "title", "updated_at"],
        "properties": {
            "event": {
                "type": "string",
                "enum": ["document.created", "document.updated"],
                "description": "Why the server sent this message.",
            },
            "document_id": {"type": "string", "format": "uuid"},
            "title": {"type": "string"},
            "updated_at": {"type": "string", "format": "date-time"},
        },
    }
    result.setdefault("paths", {})["/ws/documents/"] = {
        "get": {
            "operationId": "document_notifications",
            "tags": ["Notifications"],
            "summary": "Subscribe to document notifications",
            "description": DOCUMENT_NOTIFICATION_DESCRIPTION,
            "security": [],
            "parameters": [
                {
                    "name": "token",
                    "in": "query",
                    "required": True,
                    "schema": {"type": "string"},
                    "description": "JWT access token. The handshake does not read the Authorization header.",
                }
            ],
            "responses": {
                "101": {
                    "description": (
                        "Switching Protocols. The server then sends DocumentNotification messages as JSON text frames."
                    ),
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/DocumentNotification"}}},
                }
            },
        }
    }
    return result
