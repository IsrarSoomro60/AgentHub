from django.db import IntegrityError, transaction
from rest_framework import serializers

from apps.conversations.models import AgentLog
from apps.knowledge.models import KnowledgeBase
from apps.providers import catalog
from apps.providers.base import MODEL_ID_RE
from apps.websites.models import Website

from . import config_schema as cfg
from . import defaults
from .models import Agent

NAME_TAKEN = "An agent with this name already exists for this website."


class AgentSerializer(serializers.ModelSerializer):
    website = serializers.PrimaryKeyRelatedField(queryset=Website.objects.none())
    knowledge_bases = serializers.PrimaryKeyRelatedField(many=True, queryset=KnowledgeBase.objects.none(), required=False)
    website_name = serializers.CharField(source="website.name", read_only=True)
    conversations_count = serializers.IntegerField(read_only=True, default=0)
    leads_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Agent
        fields = (
            "id", "public_key", "website", "website_name", "name", "description", "agent_type", "status", "published_at",
            "llm_provider", "model", "temperature", "max_tokens", "system_instructions", "personality", "tone",
            "language", "knowledge_bases", "welcome_message", "conversation_rules", "business_information", "faqs",
            "restricted_topics", "escalation_rules", "handoff_config", "lead_config", "widget_config", "voice_config",
            "conversations_count", "leads_count", "created_at", "updated_at",
        )  # fmt: skip
        # status only changes through the lifecycle actions (test / publish / pause / archive / restore)
        read_only_fields = ("id", "public_key", "status", "published_at", "created_at", "updated_at")
        extra_kwargs = {
            "name": {"max_length": 160},
            "description": {"max_length": 1000},
            "temperature": {"min_value": 0.0, "max_value": 1.0},
            "max_tokens": {"min_value": 50, "max_value": 4000},
            "system_instructions": {"max_length": 8000},
            "personality": {"max_length": 1000},
            "conversation_rules": {"max_length": 4000},
            "business_information": {"max_length": 8000},
            "welcome_message": {"max_length": 1000},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        org = getattr(self.context.get("request"), "organization", None)
        if org is not None:  # only this organization's websites and knowledge bases can be chosen
            self.fields["website"].queryset = Website.objects.filter(organization=org)
            self.fields["knowledge_bases"].child_relation.queryset = KnowledgeBase.objects.filter(organization=org)

    # ---- single fields -----------------------------------------------------
    def validate_language(self, value):
        if not cfg.LANGUAGE_RE.match(value):
            raise serializers.ValidationError("Use a language code such as 'en', 'ur' or 'en-US'.")
        return value

    def validate_faqs(self, value):
        return cfg.clean_faqs(value)

    def validate_restricted_topics(self, value):
        return cfg.clean_restricted_topics(value)

    def validate_escalation_rules(self, value):
        return cfg.clean_escalation_rules(value)

    # ---- whole agent -------------------------------------------------------
    def validate(self, attrs):
        inst = self.instance
        creating = inst is None
        errors = {}
        website = attrs["website"] if creating else inst.website

        if not creating:
            for locked in ("website", "agent_type"):
                if locked in attrs and attrs[locked] != getattr(inst, locked):
                    errors[locked] = "Cannot be changed after creation. Create a new agent instead."

        company = website.company_name or website.name
        agent_type = attrs.get("agent_type", Agent.AgentType.CHATBOT if creating else inst.agent_type)

        if "name" in attrs:
            clash = Agent.objects.filter(website=website, name__iexact=attrs["name"]).exclude(status=Agent.Status.ARCHIVED)
            if not creating:
                clash = clash.exclude(pk=inst.pk)
            if clash.exists():
                errors["name"] = NAME_TAKEN

        errors.update(self._check_model(attrs, inst))

        if creating:  # a new agent starts with sensible text, so Create -> Test needs no typing
            if not attrs.get("system_instructions", "").strip():
                attrs["system_instructions"] = defaults.default_instructions(agent_type, company)
            if not attrs.get("welcome_message", "").strip():
                attrs["welcome_message"] = defaults.default_welcome(company)

        cleaners = {
            "handoff_config": cfg.clean_handoff_config,
            "lead_config": cfg.clean_lead_config,
            "widget_config": cfg.clean_widget_config,
            "voice_config": lambda value: cfg.clean_voice_config(value, company),
        }
        for field, clean in cleaners.items():
            if field in attrs:
                value = attrs[field]
                if not creating and self.partial:  # PATCH merges into the stored settings; PUT replaces them
                    merge = cfg.merge_voice_config if field == "voice_config" else cfg.merge_config
                    value = merge(getattr(inst, field) or {}, value)
            elif creating:
                value = {}
            else:
                continue
            try:
                attrs[field] = clean(value)
            except serializers.ValidationError as exc:
                errors[field] = exc.detail

        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    @staticmethod
    def _check_model(attrs, inst):
        """Provider and model: defaults on create, model follows the provider when only the provider changes."""
        if inst is not None and "llm_provider" not in attrs and "model" not in attrs:
            return {}
        cat = catalog.get_catalog()
        provider = attrs.get("llm_provider") or (inst.llm_provider if inst else catalog.default_provider(catalog.LLM, cat))
        info = catalog.get_provider_info(catalog.LLM, provider, cat)
        if info is None or not info["enabled"]:
            options = ", ".join(i["name"] for i in cat[catalog.LLM] if i["enabled"])
            return {"llm_provider": f"'{provider}' is not available. Choose one of: {options}."}

        provider_changed = inst is None or provider != inst.llm_provider
        model = attrs.get("model")
        if provider == "demo":
            model = "demo"
        elif not model:
            model = info["default_model"] if provider_changed else inst.model
        if not MODEL_ID_RE.match(model):
            return {"model": "This is not a valid model name (letters, numbers and . _ : - only)."}
        attrs["llm_provider"], attrs["model"] = provider, model
        return {}

    # ---- saving ------------------------------------------------------------
    def create(self, validated_data):
        knowledge_bases = validated_data.pop("knowledge_bases", None)
        try:
            with transaction.atomic():
                agent = Agent.objects.create(**validated_data)
                if knowledge_bases is None:  # not chosen: use the website's own knowledge ("select knowledge base" step)
                    knowledge_bases = KnowledgeBase.objects.filter(organization=agent.organization, website=agent.website)
                agent.knowledge_bases.set(knowledge_bases)
        except IntegrityError:
            raise serializers.ValidationError({"name": NAME_TAKEN})
        return agent

    def update(self, instance, validated_data):
        knowledge_bases = validated_data.pop("knowledge_bases", None)
        try:
            with transaction.atomic():
                instance = super().update(instance, validated_data)
                if knowledge_bases is not None:
                    instance.knowledge_bases.set(knowledge_bases)
        except IntegrityError:
            raise serializers.ValidationError({"name": NAME_TAKEN})
        return instance


class DuplicateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160, required=False)


class VoicePreviewSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=300, required=False, allow_blank=True, trim_whitespace=True)


class AgentLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AgentLog
        fields = ("id", "level", "event", "detail", "conversation", "created_at")
