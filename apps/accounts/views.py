import logging

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.accounts.permissions import IsAdminRole
from apps.accounts.roles import set_user_role
from apps.accounts.serializers import (
    RoleAssignmentSerializer,
    UserCreateSerializer,
    UserSerializer,
    UserUpdateSerializer,
)
from apps.accounts.services import create_user, get_user, list_users, update_user

logger = logging.getLogger(__name__)


@extend_schema(
    tags=["Authentication"],
    auth=[],
    summary="Obtain JWT tokens",
    description="Exchange a username and password for an access token and a refresh token.",
)
class LoginView(TokenObtainPairView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request, *args, **kwargs):
        username = request.data.get("username", "")
        try:
            response = super().post(request, *args, **kwargs)
        except Exception:
            logger.warning("Login failed user=%s", username)
            raise
        logger.info("Login succeeded user=%s", username)
        return response


@extend_schema(
    tags=["Authentication"],
    auth=[],
    summary="Refresh the access token",
    description="Exchange a refresh token for a new access token.",
)
class RefreshView(TokenRefreshView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request, *args, **kwargs):
        try:
            response = super().post(request, *args, **kwargs)
        except Exception:
            logger.warning("Token refresh failed")
            raise
        logger.info("Token refresh succeeded")
        return response


@extend_schema_view(
    list=extend_schema(summary="List users", tags=["Users"]),
    retrieve=extend_schema(summary="Retrieve a user", tags=["Users"]),
)
class UserViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAuthenticated, IsAdminRole]
    parser_classes = [JSONParser]
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        return list_users()

    def get_serializer_class(self):
        if self.action == "create":
            return UserCreateSerializer
        if self.action == "partial_update":
            return UserUpdateSerializer
        if self.action == "role":
            return RoleAssignmentSerializer
        return UserSerializer

    def get_object(self):
        user = get_user(self.kwargs["pk"])
        if user is None:
            logger.warning("User lookup missed id=%s", self.kwargs.get("pk"))
            raise NotFound("User not found.")
        return user

    def list(self, request, *args, **kwargs):
        logger.debug("List users requested user=%s", request.user.username)
        response = super().list(request, *args, **kwargs)
        logger.debug("List users completed user=%s status=%s", request.user.username, response.status_code)
        return response

    def retrieve(self, request, *args, **kwargs):
        logger.debug("Retrieve user requested user=%s target_id=%s", request.user.username, kwargs.get("pk"))
        response = super().retrieve(request, *args, **kwargs)
        logger.debug(
            "Retrieve user completed user=%s target_id=%s status=%s",
            request.user.username,
            kwargs.get("pk"),
            response.status_code,
        )
        return response

    @extend_schema(
        summary="Create a user",
        tags=["Users"],
        request=UserCreateSerializer,
        responses={201: UserSerializer},
        description=(
            "Create a user and assign one role. Fields such as is_superuser, is_staff, and groups are ignored."
        ),
    )
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = create_user(**serializer.validated_data)
        logger.debug("Create user completed user=%s status=201", user.username)
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        summary="Update a user",
        tags=["Users"],
        request=UserUpdateSerializer,
        responses={200: UserSerializer},
        description="Admins may change email and active status. Role is changed only through the role endpoint.",
    )
    def partial_update(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        user = update_user(self.get_object(), **serializer.validated_data)
        logger.debug("Update user completed user=%s status=200", user.username)
        return Response(UserSerializer(get_user(user.pk)).data)

    @extend_schema(
        summary="Assign a role",
        tags=["Users"],
        request=RoleAssignmentSerializer,
        responses={200: UserSerializer},
        description="Replace the user's role with Admin, Editor, or Viewer. Admin only.",
    )
    @action(detail=True, methods=["patch"], url_path="role")
    def role(self, request, pk=None):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        role = serializer.validated_data["role"]
        user = set_user_role(self.get_object(), role)
        logger.debug("Assign role completed user=%s role=%s status=200", user.username, role)
        return Response(UserSerializer(get_user(user.pk)).data)
