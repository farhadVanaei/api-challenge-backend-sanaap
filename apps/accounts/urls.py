from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.accounts.views import LoginView, RefreshView, UserViewSet

router = DefaultRouter()
router.register("users", UserViewSet, basename="user")

urlpatterns = [
    path("auth/token/", LoginView.as_view(), name="token_obtain_pair"),
    path("auth/token/refresh/", RefreshView.as_view(), name="token_refresh"),
    path("", include(router.urls)),
]
