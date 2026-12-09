import re

from django.conf import settings
from rest_framework import serializers

VISITOR_RE = re.compile(r"^[A-Za-z0-9_\-]{16,64}$")


class VisitorSerializer(serializers.Serializer):
    visitor_id = serializers.CharField(max_length=64)

    def validate_visitor_id(self, value):
        if not VISITOR_RE.match(value):
            raise serializers.ValidationError("Invalid visitor id.")
        return value


class PublicChatSerializer(VisitorSerializer):
    message = serializers.CharField(trim_whitespace=True)
    conversation_id = serializers.UUIDField(required=False)
    page_url = serializers.CharField(required=False, allow_blank=True, max_length=500)

    def validate_message(self, value):
        if len(value) > settings.CHAT_MAX_MESSAGE_CHARS:
            raise serializers.ValidationError(f"Keep the message under {settings.CHAT_MAX_MESSAGE_CHARS} characters.")
        return value


class PublicMessageSerializer(serializers.Serializer):
    """Only what a visitor may see: no tokens, models, sources or errors."""

    id = serializers.UUIDField()
    role = serializers.CharField()
    content = serializers.CharField()
    created_at = serializers.DateTimeField()


class PublicChatResponseSerializer(serializers.Serializer):
    conversation_id = serializers.UUIDField()
    reply = PublicMessageSerializer()
    handoff = serializers.BooleanField()
    handoff_contact = serializers.DictField(required=False)


class PublicConfigSerializer(serializers.Serializer):
    name = serializers.CharField()
    welcome_message = serializers.CharField()
    language = serializers.CharField()
    widget = serializers.DictField()


class PublicRatingSerializer(VisitorSerializer):
    rating = serializers.IntegerField(min_value=1, max_value=5)
    comment = serializers.CharField(required=False, allow_blank=True, trim_whitespace=True, max_length=1000)


class PublicEndResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    outcome = serializers.CharField()


class PublicRatingResponseSerializer(serializers.Serializer):
    rating = serializers.IntegerField()


class PublicLeadSerializer(VisitorSerializer):
    """The contact form. Which fields are used (and which are required) is decided by the agent's lead settings."""

    conversation_id = serializers.UUIDField(required=False)
    name = serializers.CharField(required=False, allow_blank=True, max_length=200)
    email = serializers.CharField(required=False, allow_blank=True, max_length=300)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=60)
    company = serializers.CharField(required=False, allow_blank=True, max_length=200)
    requirements = serializers.CharField(required=False, allow_blank=True, max_length=2000)


class PublicLeadResponseSerializer(serializers.Serializer):
    message = serializers.CharField()
