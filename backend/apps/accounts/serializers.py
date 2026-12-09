from django.contrib.auth import password_validation
from django.db import transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import Membership, Organization, Plan, User


class PlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = Plan
        fields = ("code", "name", "limits", "price_monthly")


class OrganizationSerializer(serializers.ModelSerializer):
    plan = PlanSerializer(read_only=True)

    class Meta:
        model = Organization
        fields = ("id", "name", "slug", "business_name", "industry", "website_url", "plan", "config", "created_at")
        read_only_fields = ("id", "slug", "plan", "created_at")

    def validate_config(self, value):
        from apps.core.retention import MAX_DAYS, MIN_DAYS

        if not isinstance(value, dict):
            raise serializers.ValidationError("Must be an object.")
        days = value.get("retention_days")
        if days is not None and (isinstance(days, bool) or not isinstance(days, int) or not MIN_DAYS <= days <= MAX_DAYS):
            raise serializers.ValidationError({"retention_days": f"Use a whole number of days from {MIN_DAYS} to {MAX_DAYS}, or leave it empty to keep everything."})
        return value


class UserSerializer(serializers.ModelSerializer):
    # lets the dashboard show the platform admin pages; the server still checks the real permission on every request
    is_platform_admin = serializers.BooleanField(source="is_superuser", read_only=True)

    class Meta:
        model = User
        fields = ("id", "email", "full_name", "phone", "avatar_url", "timezone", "email_verified", "date_joined", "is_platform_admin")
        read_only_fields = ("id", "email", "email_verified", "date_joined", "is_platform_admin")


class MembershipSerializer(serializers.ModelSerializer):
    organization = OrganizationSerializer(read_only=True)

    class Meta:
        model = Membership
        fields = ("organization", "role")


class MemberSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)

    class Meta:
        model = Membership
        fields = ("id", "user", "role", "created_at")
        read_only_fields = ("id", "user", "created_at")


class RegisterSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    full_name = serializers.CharField(max_length=150)
    organization_name = serializers.CharField(max_length=160, help_text="Company / business name")

    def validate_email(self, value):
        value = value.lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value

    def validate(self, attrs):
        probe = User(email=attrs["email"], full_name=attrs["full_name"])
        try:
            password_validation.validate_password(attrs["password"], probe)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)})  # shown next to the password field
        return attrs

    @transaction.atomic
    def create(self, validated):
        user = User.objects.create_user(
            email=validated["email"], password=validated["password"], full_name=validated["full_name"]
        )
        from apps.platformadmin import sysconfig

        free_plan = Plan.objects.filter(code=sysconfig.get("default_plan_code"), is_active=True).first()
        org = Organization.objects.create(
            name=validated["organization_name"], business_name=validated["organization_name"], plan=free_plan
        )
        Membership.objects.create(user=user, organization=org, role=Membership.Role.OWNER)
        return user


class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField()


class VerifyEmailSerializer(serializers.Serializer):
    token = serializers.CharField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_current_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value

    def validate_new_password(self, value):
        password_validation.validate_password(value, self.context["request"].user)
        return value


class ConfirmPasswordSerializer(serializers.Serializer):
    """Deleting things for good asks for the password again."""

    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Password is incorrect.")
        return value


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()
