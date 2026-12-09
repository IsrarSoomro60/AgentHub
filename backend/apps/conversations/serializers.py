from django.conf import settings
from rest_framework import serializers

from .lifecycle import ALL_OUTCOMES
from .models import Conversation, Message


class MessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Message
        fields = ("id", "role", "content", "created_at", "model", "latency_ms", "prompt_tokens", "completion_tokens", "sources", "error")


class ConversationSerializer(serializers.ModelSerializer):
    """One row of the conversation list."""

    agent_name = serializers.CharField(source="agent.name", read_only=True)
    message_count = serializers.IntegerField(read_only=True, default=0)
    lead_count = serializers.IntegerField(read_only=True, default=0)
    has_lead = serializers.SerializerMethodField()
    first_question = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = (
            "id", "agent", "agent_name", "channel", "status", "started_at", "ended_at", "duration_seconds",
            "visitor_name", "visitor_email", "message_count", "first_question", "lead_count", "has_lead",
            "handoff_requested", "handoff_reason", "outcome", "rating",
        )  # fmt: skip

    def get_has_lead(self, obj) -> bool:
        return bool(getattr(obj, "lead_count", 0))

    def get_first_question(self, obj) -> str:
        text = getattr(obj, "first_question", "") or ""
        return text if len(text) <= 120 else text[:117] + "..."


class ConversationLeadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    email = serializers.CharField()
    phone = serializers.CharField()
    company = serializers.CharField()
    created_at = serializers.DateTimeField()


class ConversationDetailSerializer(ConversationSerializer):
    messages = MessageSerializer(many=True, read_only=True)
    leads = ConversationLeadSerializer(many=True, read_only=True)
    total_tokens = serializers.SerializerMethodField()
    average_response_ms = serializers.SerializerMethodField()

    class Meta(ConversationSerializer.Meta):
        fields = ConversationSerializer.Meta.fields + (
            "page_url", "rating_comment", "summary", "total_tokens", "average_response_ms", "leads", "messages",
        )  # fmt: skip

    def get_total_tokens(self, obj) -> int:
        return sum(m.prompt_tokens + m.completion_tokens for m in obj.messages.all())

    def get_average_response_ms(self, obj) -> int | None:
        times = [m.latency_ms for m in obj.messages.all() if m.role == "assistant" and m.latency_ms is not None]
        return round(sum(times) / len(times)) if times else None


class ConversationUpdateSerializer(serializers.ModelSerializer):
    """What a person may change by hand: the outcome (when the automatic one is wrong) and a note."""

    outcome = serializers.ChoiceField(choices=[(o, o) for o in ALL_OUTCOMES], required=False)
    summary = serializers.CharField(required=False, allow_blank=True, max_length=2000)

    class Meta:
        model = Conversation
        fields = ("outcome", "summary")


class ChatRequestSerializer(serializers.Serializer):
    message = serializers.CharField(trim_whitespace=True)
    conversation_id = serializers.UUIDField(required=False)

    def validate_message(self, value):
        if len(value) > settings.CHAT_MAX_MESSAGE_CHARS:
            raise serializers.ValidationError(f"Keep the message under {settings.CHAT_MAX_MESSAGE_CHARS} characters.")
        return value


class ChatSourceSerializer(serializers.Serializer):
    chunk_id = serializers.CharField()
    score = serializers.FloatField()
    source_id = serializers.CharField()
    source_title = serializers.CharField()
    source_url = serializers.CharField(allow_blank=True)


class ChatResponseSerializer(serializers.Serializer):
    conversation_id = serializers.UUIDField()
    reply = MessageSerializer()
    sources = ChatSourceSerializer(many=True)
    handoff = serializers.BooleanField()
