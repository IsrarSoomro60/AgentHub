from django.conf import settings
from rest_framework import serializers

from apps.conversations.models import Conversation
from apps.conversations.serializers import MessageSerializer


class StartCallSerializer(serializers.Serializer):
    ignore_business_hours = serializers.BooleanField(
        required=False, default=False,
        help_text="Test the call even when the website is closed. Real calls always follow the business hours.",
    )  # fmt: skip


class TurnSerializer(serializers.Serializer):
    """Send `audio` (a recording) or `text` (typed). Send neither when the caller stayed silent."""

    audio = serializers.FileField(required=False, allow_empty_file=True)
    text = serializers.CharField(required=False, allow_blank=True, trim_whitespace=True)

    def validate_audio(self, value):
        if value.size > settings.SPEECH_MAX_AUDIO_BYTES:
            raise serializers.ValidationError(f"The recording is too large (the limit is {settings.SPEECH_MAX_AUDIO_BYTES // (1024 * 1024)} MB).")
        return value

    def validate_text(self, value):
        if len(value) > settings.CHAT_MAX_MESSAGE_CHARS:
            raise serializers.ValidationError(f"Keep the message under {settings.CHAT_MAX_MESSAGE_CHARS} characters.")
        return value


class CallSerializer(serializers.ModelSerializer):
    agent_name = serializers.CharField(source="agent.name", read_only=True)
    ended = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = (
            "id", "agent", "agent_name", "status", "outcome", "started_at", "ended_at", "ended", "duration_seconds",
            "handoff_requested", "handoff_reason",
        )  # fmt: skip

    def get_ended(self, obj) -> bool:
        return obj.ended_at is not None


class CallDetailSerializer(CallSerializer):
    messages = MessageSerializer(many=True, read_only=True)

    class Meta(CallSerializer.Meta):
        fields = CallSerializer.Meta.fields + ("messages",)


# ---- documentation only: the shape of what start/turn/end return
class AudioSerializer(serializers.Serializer):
    content_type = serializers.CharField()
    base64 = serializers.CharField(help_text="The spoken answer. Decode it and play it.")
    latency_ms = serializers.IntegerField()


class LimitsSerializer(serializers.Serializer):
    max_duration_seconds = serializers.IntegerField()
    seconds_left = serializers.IntegerField()
    silence_timeout_seconds = serializers.IntegerField(help_text="Wait this long for speech, then send an empty turn.")
    allow_interruptions = serializers.BooleanField()


class CallTurnResponseSerializer(serializers.Serializer):
    call = CallSerializer()
    text = serializers.CharField(help_text="What the agent says.")
    user_text = serializers.CharField(help_text="What the caller said, as understood.")
    audio = AudioSerializer(allow_null=True)
    ended = serializers.BooleanField()
    outcome = serializers.CharField(allow_blank=True)
    handoff = serializers.BooleanField()
    transfer_phone = serializers.CharField(allow_blank=True)
    fallback = serializers.BooleanField()
    error = serializers.CharField(allow_blank=True)
    timings = serializers.DictField(child=serializers.IntegerField())
    sources = serializers.ListField(child=serializers.DictField())
    limits = LimitsSerializer()
