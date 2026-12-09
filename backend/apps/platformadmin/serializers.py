from rest_framework import serializers

from apps.accounts import plans as plan_logic
from apps.accounts.models import APIKey, Membership, Organization, Plan, User
from apps.agents.models import Agent
from apps.conversations.models import AgentLog, Conversation
from apps.core.models import PlatformLog, ProviderConfig
from apps.providers import catalog
from apps.websites.models import Website

SECRET_WORDS = ("key", "secret", "token", "password", "passwd", "credential", "authorization")


class AdminUserSerializer(serializers.ModelSerializer):
    organizations = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ("id", "email", "full_name", "is_active", "is_superuser", "email_verified", "date_joined", "last_login", "organizations")
        read_only_fields = fields

    def get_organizations(self, user) -> list:
        return [{"id": str(m.organization_id), "name": m.organization.name, "role": m.role} for m in user.memberships.all()]


class AdminPlanSerializer(serializers.ModelSerializer):
    organizations_count = serializers.IntegerField(read_only=True, default=0)
    limits = serializers.JSONField(required=False)

    class Meta:
        model = Plan
        fields = ("id", "code", "name", "limits", "price_monthly", "is_active", "organizations_count", "created_at")
        read_only_fields = ("id", "created_at", "organizations_count")

    def validate_limits(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Limits must be an object like {\"agents\": 3}.")
        unknown = sorted(set(value) - set(plan_logic.KEYS))
        if unknown:
            raise serializers.ValidationError(f"Unknown limit: {', '.join(unknown)}. Choose from: {', '.join(plan_logic.KEYS)}.")
        for key, number in value.items():
            if isinstance(number, bool) or not isinstance(number, (int, float)) or number < 0:
                raise serializers.ValidationError(f"{key} must be a number of 0 or more (leave it out for unlimited).")
        return value

    def validate_price_monthly(self, value):
        if value < 0:
            raise serializers.ValidationError("The price cannot be negative.")
        return value


class AdminOrganizationSerializer(serializers.ModelSerializer):
    plan = serializers.SerializerMethodField()
    members_count = serializers.IntegerField(read_only=True, default=0)
    websites_count = serializers.IntegerField(read_only=True, default=0)
    agents_count = serializers.IntegerField(read_only=True, default=0)
    conversations_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Organization
        fields = ("id", "name", "slug", "is_active", "plan", "members_count", "websites_count", "agents_count", "conversations_count", "created_at")
        read_only_fields = fields

    def get_plan(self, org) -> dict | None:
        return {"code": org.plan.code, "name": org.plan.name} if org.plan_id else None


class AdminOrganizationDetailSerializer(AdminOrganizationSerializer):
    members = serializers.SerializerMethodField()
    usage = serializers.SerializerMethodField()

    class Meta(AdminOrganizationSerializer.Meta):
        fields = AdminOrganizationSerializer.Meta.fields + ("business_name", "industry", "website_url", "members", "usage")
        read_only_fields = fields

    def get_members(self, org) -> list:
        return [{"id": str(m.user_id), "email": m.user.email, "full_name": m.user.full_name, "role": m.role, "is_active": m.user.is_active} for m in org.memberships.select_related("user")]

    def get_usage(self, org) -> dict:
        return plan_logic.report(org)


class OrganizationPlanSerializer(serializers.Serializer):
    plan = serializers.CharField(allow_null=True, help_text="A plan code, or null for no plan (unlimited).")

    def validate_plan(self, value):
        if value is None:
            return None
        plan = Plan.objects.filter(code=value, is_active=True).first()
        if plan is None:
            raise serializers.ValidationError("Choose the code of an active plan.")
        return plan


class AdminWebsiteSerializer(serializers.ModelSerializer):
    organization = serializers.SerializerMethodField()
    agents_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Website
        fields = ("id", "name", "url", "company_name", "organization", "agents_count", "created_at")
        read_only_fields = fields

    def get_organization(self, obj) -> dict:
        return {"id": str(obj.organization_id), "name": obj.organization.name}


class AdminAgentSerializer(serializers.ModelSerializer):
    organization = serializers.SerializerMethodField()
    website_name = serializers.CharField(source="website.name", read_only=True)
    conversations_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Agent
        fields = ("id", "name", "agent_type", "status", "organization", "website_name", "llm_provider", "model", "conversations_count", "created_at")
        read_only_fields = fields

    def get_organization(self, obj) -> dict:
        return {"id": str(obj.organization_id), "name": obj.organization.name}


class AdminConversationSerializer(serializers.ModelSerializer):
    """Metadata only. Platform staff do not read customers' messages, names, emails or leads."""

    organization = serializers.SerializerMethodField()
    agent_name = serializers.CharField(source="agent.name", read_only=True)
    message_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Conversation
        fields = (
            "id", "organization", "agent", "agent_name", "channel", "status", "outcome", "started_at", "ended_at",
            "duration_seconds", "message_count", "handoff_requested", "rating",
        )  # fmt: skip
        read_only_fields = fields

    def get_organization(self, obj) -> dict:
        return {"id": str(obj.organization_id), "name": obj.organization.name}


class AdminApiKeySerializer(serializers.ModelSerializer):
    organization = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()

    class Meta:
        model = APIKey
        fields = ("id", "name", "prefix", "scopes", "organization", "status", "created_at", "last_used_at", "revoked_at")
        read_only_fields = fields

    def get_organization(self, obj) -> dict:
        return {"id": str(obj.organization_id), "name": obj.organization.name}

    def get_status(self, obj) -> str:
        return "revoked" if obj.revoked_at else "active"


class ProviderConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProviderConfig
        fields = ("id", "kind", "name", "display_name", "config", "is_enabled", "is_default", "created_at", "updated_at")
        read_only_fields = ("id", "created_at", "updated_at")

    def validate(self, attrs):
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        name = attrs.get("name", getattr(self.instance, "name", None))
        if self.instance is None or "kind" in attrs or "name" in attrs:
            if catalog.get_provider_info(kind, name) is None:
                known = ", ".join(sorted({s.name for s in catalog.SPECS if s.kind == kind})) or "none"
                raise serializers.ValidationError({"name": f"The platform has no {kind} provider called '{name}'. Known: {known}."})
        return attrs

    def validate_config(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Config must be an object.")
        if len(str(value)) > 5000:
            raise serializers.ValidationError("Config is too large.")
        found = self._secret_paths(value)
        if found:
            raise serializers.ValidationError(f"Secrets must not be stored here ({', '.join(found)}). Set them as environment variables on the server.")
        models_list = value.get("models")
        if models_list is not None:
            if not isinstance(models_list, list) or len(models_list) > 50:
                raise serializers.ValidationError("models must be a list of at most 50 entries.")
            for item in models_list:
                if not (isinstance(item, str) and item.strip()) and not (isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip()):
                    raise serializers.ValidationError("Each model is an id or {\"id\": ..., \"label\": ...}.")
        return value

    @classmethod
    def _secret_paths(cls, value, prefix=""):
        found = []
        if isinstance(value, dict):
            for key, inner in value.items():
                path = f"{prefix}{key}"
                if any(word in str(key).lower() for word in SECRET_WORDS):
                    found.append(path)
                else:
                    found += cls._secret_paths(inner, path + ".")
        elif isinstance(value, list):
            for i, inner in enumerate(value):
                found += cls._secret_paths(inner, f"{prefix}{i}.")
        return found


class PlatformLogSerializer(serializers.ModelSerializer):
    level = serializers.CharField(read_only=True)
    organization = serializers.SerializerMethodField()

    class Meta:
        model = PlatformLog
        fields = ("id", "created_at", "level", "source", "message", "context", "organization")
        read_only_fields = fields

    def get_organization(self, obj) -> dict | None:
        return {"id": str(obj.organization_id), "name": obj.organization.name} if obj.organization_id else None


class AdminAgentLogSerializer(serializers.ModelSerializer):
    level = serializers.CharField(read_only=True)
    organization = serializers.SerializerMethodField()
    agent_name = serializers.CharField(source="agent.name", read_only=True)

    class Meta:
        model = AgentLog
        fields = ("id", "created_at", "level", "event", "detail", "organization", "agent", "agent_name", "conversation")
        read_only_fields = fields

    def get_organization(self, obj) -> dict:
        return {"id": str(obj.organization_id), "name": obj.organization.name}


class SettingChangeSerializer(serializers.Serializer):
    """`{"signups_enabled": false}`: any of the known settings, each validated on its own."""

    def to_internal_value(self, data):
        from . import sysconfig

        if not isinstance(data, dict) or not data:
            raise serializers.ValidationError({"detail": "Send the settings to change, e.g. {\"signups_enabled\": false}."})
        cleaned, errors = {}, {}
        for key, value in data.items():
            try:
                cleaned[key] = sysconfig.validate(key, value)
            except sysconfig.InvalidSetting as exc:
                errors[key] = str(exc)
        if errors:
            raise serializers.ValidationError(errors)
        return cleaned
