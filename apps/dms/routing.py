from django.urls import path

from apps.dms.consumers import DocumentNotificationConsumer

websocket_urlpatterns = [
    path("ws/documents/", DocumentNotificationConsumer.as_asgi()),
]
