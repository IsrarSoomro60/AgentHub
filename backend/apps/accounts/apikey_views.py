"""Managing API keys (owner or admin only). The key authentication itself lives in `apikeys.py`."""
from django.conf import settings
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.tenancy import HasOrgRole, IsOrgAdmin

from .apikeys import SCOPES
from .models import APIKey


class ApiKeySerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()

    class Meta:
        model = APIKey
        fields = ("id", "name", "prefix", "scopes", "status", "created_at", "last_used_at", "revoked_at")
        read_only_fields = ("id", "prefix", "status", "created_at", "last_used_at", "revoked_at")

    def get_status(self, obj) -> str:
        return "revoked" if obj.revoked_at else "active"

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Give the key a name.")
        return value

    def validate_scopes(self, value):
        unknown = sorted(set(value) - set(SCOPES))
        if unknown:
            raise serializers.ValidationError(f"Unknown scope: {', '.join(unknown)}. Choose from: {', '.join(SCOPES)}.")
        if not value:
            raise serializers.ValidationError("Choose at least one scope.")
        return sorted(set(value))


class ApiKeyCreatedSerializer(ApiKeySerializer):
    key = serializers.CharField(read_only=True, help_text="The full key. It is shown only this once.")

    class Meta(ApiKeySerializer.Meta):
        fields = ApiKeySerializer.Meta.fields + ("key",)


class ApiKeyViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """
    API keys of the active organization (owner or admin only). Creating returns the full `key` once; afterwards only
    the `prefix` is shown. `DELETE` revokes the key at once (it stays in the list as revoked). `?status=active|revoked`.
    """

    permission_classes = [IsOrgAdmin]
    serializer_class = ApiKeySerializer
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):  # building the API documentation: there is no request organization
            return APIKey.objects.none()
        qs = APIKey.objects.filter(organization=self.request.organization).order_by("-created_at")
        wanted = self.request.query_params.get("status")
        if wanted:
            if wanted not in ("active", "revoked"):
                raise ValidationError({"status": "Choose one of: active, revoked."})
            qs = qs.filter(revoked_at__isnull=(wanted == "active"))
        return qs

    @extend_schema(request=ApiKeySerializer, responses={201: ApiKeyCreatedSerializer})
    def create(self, request, *args, **kwargs):
        ser = ApiKeySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        org = request.organization
        if APIKey.objects.filter(organization=org, revoked_at__isnull=True).count() >= settings.API_KEYS_MAX_PER_ORG:
            raise ValidationError({"detail": f"At most {settings.API_KEYS_MAX_PER_ORG} active keys. Revoke one you no longer use."})
        obj, raw = APIKey.generate(org, ser.validated_data["name"], ser.validated_data["scopes"])
        return Response({**ApiKeySerializer(obj).data, "key": raw}, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        key = self.get_object()
        if key.revoked_at:
            raise ValidationError({"detail": "A revoked key cannot be changed."})
        ser = ApiKeySerializer(key, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(ser.data)

    def destroy(self, request, *args, **kwargs):
        key = self.get_object()
        if key.revoked_at is None:
            key.revoked_at = timezone.now()
            key.save(update_fields=["revoked_at", "updated_at"])
        return Response(status=status.HTTP_204_NO_CONTENT)
