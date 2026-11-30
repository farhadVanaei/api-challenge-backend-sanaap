from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from apps.accounts.roles import ADMIN, ROLE_NAMES

User = get_user_model()


class UserSerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "email", "is_active", "role"]
        read_only_fields = fields

    def get_role(self, user) -> str | None:
        if user.is_superuser:
            return ADMIN
        names = set(user.groups.values_list("name", flat=True))
        for role in ROLE_NAMES:
            if role in names:
                return role
        return None


class UserCreateSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=8)
    email = serializers.EmailField(required=False, allow_blank=True, default="")
    role = serializers.ChoiceField(choices=[(role, role) for role in ROLE_NAMES], default=ROLE_NAMES[2])

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value


class UserUpdateSerializer(serializers.Serializer):
    email = serializers.EmailField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("No fields to update.")
        return attrs


class RoleAssignmentSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=[(role, role) for role in ROLE_NAMES])
