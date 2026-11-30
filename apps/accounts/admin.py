from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.contrib.auth.models import User

from apps.accounts.roles import ROLE_NAMES, set_user_role

admin.site.unregister(User)

_ROLE_CHOICES = [("", "---------"), *[(name, name) for name in ROLE_NAMES]]


class RoleChangeForm(UserChangeForm):
    role = forms.ChoiceField(choices=_ROLE_CHOICES, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.instance
        if not getattr(user, "pk", None) or user.is_superuser:
            return
        names = set(user.groups.values_list("name", flat=True))
        for name in ROLE_NAMES:
            if name in names:
                self.fields["role"].initial = name
                return


class RoleCreationForm(UserCreationForm):
    role = forms.ChoiceField(choices=_ROLE_CHOICES, required=False)


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    """User administration. Only a superuser can grant staff or superuser status."""

    form = RoleChangeForm
    add_form = RoleCreationForm

    def get_fieldsets(self, request, obj=None):
        if request.user.is_superuser:
            return self._insert_role(super().get_fieldsets(request, obj))
        if obj is None:
            return ((None, {"classes": ("wide",), "fields": ("username", "password1", "password2", "role")}),)
        return (
            (None, {"fields": ("username", "password")}),
            ("Personal info", {"fields": ("first_name", "last_name", "email")}),
            ("Access", {"fields": ("is_active", "role")}),
        )

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if not request.user.is_superuser:
            readonly.extend(["is_superuser", "is_staff", "groups", "user_permissions"])
        return readonly

    def save_model(self, request, obj, form, change):
        if not request.user.is_superuser:
            if change:
                stored = type(obj).objects.get(pk=obj.pk)
                obj.is_superuser = stored.is_superuser
                obj.is_staff = stored.is_staff
            else:
                obj.is_superuser = False
                obj.is_staff = False
        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        role = form.cleaned_data.get("role")
        user = form.instance
        if not role:
            return
        if user.is_superuser:
            messages.warning(request, "Superuser accounts are managed outside role assignment.")
            return
        set_user_role(user, role)

    @staticmethod
    def _insert_role(fieldsets):
        updated = []
        inserted = False
        for name, options in fieldsets:
            fields = options.get("fields", ())
            if not inserted and "groups" in fields:
                options = {**options, "fields": (*fields, "role")}
                inserted = True
            updated.append((name, options))
        if not inserted:
            updated.append(("Access", {"fields": ("role",)}))
        return tuple(updated)
