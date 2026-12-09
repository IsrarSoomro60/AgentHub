import os

from django.conf import settings
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.websites.models import Website

from .crawler import DEFAULT_MAX_DEPTH, DEFAULT_MAX_PAGES, MAX_DEPTH_CAP, MAX_PAGES_CAP
from .models import KnowledgeBase, KnowledgeSource
from .netsafety import UnsafeURLError, check_url
from .pipeline import MAX_TEXT_CHARS

T = KnowledgeSource.SourceType
MAX_FAQS = 500
MAX_ITEMS = 1000
FILE_TYPES = {T.PDF: {".pdf"}, T.DOCUMENT: {".txt", ".md"}}


def _org(serializer):
    request = serializer.context.get("request")
    return getattr(request, "organization", None)


class KnowledgeBaseSerializer(serializers.ModelSerializer):
    website = serializers.PrimaryKeyRelatedField(queryset=Website.objects.none(), required=False, allow_null=True)
    sources_count = serializers.IntegerField(read_only=True, default=0)
    chunks_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = KnowledgeBase
        fields = ("id", "name", "description", "website", "sources_count", "chunks_count", "created_at", "updated_at")
        read_only_fields = ("id", "created_at", "updated_at")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        org = _org(self)
        if org is not None:  # a website from another organization must not be selectable
            self.fields["website"].queryset = Website.objects.filter(organization=org)


class KnowledgeSourceSerializer(serializers.ModelSerializer):
    knowledge_base = serializers.PrimaryKeyRelatedField(queryset=KnowledgeBase.objects.none())
    file = serializers.FileField(write_only=True, required=False)
    file_name = serializers.SerializerMethodField()
    faqs = serializers.ListField(child=serializers.DictField(), write_only=True, required=False)
    items = serializers.ListField(child=serializers.DictField(), write_only=True, required=False)
    max_pages = serializers.IntegerField(write_only=True, required=False, min_value=1, max_value=MAX_PAGES_CAP)
    max_depth = serializers.IntegerField(write_only=True, required=False, min_value=0, max_value=MAX_DEPTH_CAP)
    managed = serializers.SerializerMethodField()

    class Meta:
        model = KnowledgeSource
        fields = (
            "id", "knowledge_base", "source_type", "title", "url", "text_content",
            "file", "file_name", "faqs", "items", "max_pages", "max_depth", "options", "managed",
            "status", "error", "chunk_count", "last_synced_at", "created_at", "updated_at",
        )  # fmt: skip
        read_only_fields = ("id", "options", "status", "error", "chunk_count", "last_synced_at", "created_at", "updated_at")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        org = _org(self)
        if org is not None:  # only knowledge bases of the active organization can be chosen
            self.fields["knowledge_base"].queryset = KnowledgeBase.objects.filter(organization=org)

    # ---- output ----------------------------------------------------------
    @extend_schema_field(OpenApiTypes.STR)
    def get_file_name(self, obj):
        return os.path.basename(obj.file.name) if obj.file else ""

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_managed(self, obj):
        """True for sources generated from the website profile / URL; they are edited through the website."""
        return bool((obj.options or {}).get("auto_profile") or (obj.options or {}).get("auto_crawl"))

    def to_representation(self, instance):
        data = super().to_representation(instance)
        opts = instance.options or {}
        if instance.source_type == T.FAQ:
            data["faqs"] = opts.get("faqs", [])
        if instance.source_type == T.PRODUCT:
            data["items"] = opts.get("items", [])
        return data

    # ---- validation ------------------------------------------------------
    def _check_file(self, kind, upload):
        ext = os.path.splitext(upload.name)[1].lower()
        if ext not in FILE_TYPES[kind]:
            raise serializers.ValidationError({"file": f"Allowed file types for this source: {', '.join(sorted(FILE_TYPES[kind]))}"})
        if upload.size > settings.KNOWLEDGE_MAX_UPLOAD_MB * 1024 * 1024:
            raise serializers.ValidationError({"file": f"File is larger than {settings.KNOWLEDGE_MAX_UPLOAD_MB} MB."})
        if kind == T.PDF:
            head = upload.read(1024)
            upload.seek(0)
            if b"%PDF-" not in head:
                raise serializers.ValidationError({"file": "This file is not a valid PDF."})

    @staticmethod
    def _clean_faqs(faqs):
        if len(faqs) > MAX_FAQS:
            raise serializers.ValidationError({"faqs": f"At most {MAX_FAQS} FAQs per source."})
        clean = []
        for i, f in enumerate(faqs, 1):
            q, a = str(f.get("question", "")).strip(), str(f.get("answer", "")).strip()
            if not q or not a:
                raise serializers.ValidationError({"faqs": f"FAQ #{i} needs a question and an answer."})
            clean.append({"question": q[:500], "answer": a[:5000]})
        return clean

    @staticmethod
    def _clean_items(items):
        if len(items) > MAX_ITEMS:
            raise serializers.ValidationError({"items": f"At most {MAX_ITEMS} items per source."})
        clean = []
        for i, item in enumerate(items, 1):
            name = str(item.get("name", "")).strip()
            if not name:
                raise serializers.ValidationError({"items": f"Item #{i} needs a name."})
            entry = {"name": name[:200]}
            for key, limit in (("description", 2000), ("price", 100)):
                if str(item.get(key, "")).strip():
                    entry[key] = str(item[key]).strip()[:limit]
            clean.append(entry)
        return clean

    def validate(self, attrs):
        inst = self.instance
        if inst:
            if (inst.options or {}).get("auto_profile") or (inst.options or {}).get("auto_crawl"):
                raise serializers.ValidationError("This source is generated from the website. Edit the website instead.")
            for locked in ("source_type", "knowledge_base"):
                if locked in attrs and attrs[locked] != getattr(inst, locked):
                    raise serializers.ValidationError({locked: "Cannot be changed after creation. Create a new source instead."})
        kind = attrs.get("source_type", inst.source_type if inst else None)
        if kind is None:
            raise serializers.ValidationError({"source_type": "This field is required."})

        options = dict(inst.options) if inst else {}
        for key in ("max_pages", "max_depth"):
            if key in attrs:
                options[key] = attrs.pop(key)

        if kind in (T.WEBSITE_CRAWL, T.URL):
            url = attrs.get("url", inst.url if inst else "")
            if not url:
                raise serializers.ValidationError({"url": "A URL is required for this source type."})
            try:
                check_url(url, resolve=False)  # the full DNS check happens again when the page is fetched
            except UnsafeURLError as exc:
                raise serializers.ValidationError({"url": str(exc)})
            if kind == T.WEBSITE_CRAWL:
                options.setdefault("max_pages", DEFAULT_MAX_PAGES)
                options.setdefault("max_depth", DEFAULT_MAX_DEPTH)
        elif kind in FILE_TYPES:
            upload = attrs.get("file")
            if upload is None and not (inst and inst.file):
                raise serializers.ValidationError({"file": "Please upload a file."})
            if upload is not None:
                self._check_file(kind, upload)
        elif kind == T.TEXT:
            text = attrs.get("text_content", inst.text_content if inst else "")
            if not text.strip():
                raise serializers.ValidationError({"text_content": "Please enter some text."})
            if len(text) > MAX_TEXT_CHARS:
                raise serializers.ValidationError({"text_content": f"Text is too long (max {MAX_TEXT_CHARS:,} characters)."})
        elif kind == T.FAQ:
            faqs = attrs.pop("faqs", None)
            if faqs is not None:
                options["faqs"] = self._clean_faqs(faqs)
            if not options.get("faqs"):
                raise serializers.ValidationError({"faqs": "Add at least one question and answer."})
        elif kind == T.PRODUCT:
            items = attrs.pop("items", None)
            if items is not None:
                options["items"] = self._clean_items(items)
            if not options.get("items"):
                raise serializers.ValidationError({"items": "Add at least one product or service."})

        attrs.pop("faqs", None)
        attrs.pop("items", None)
        attrs["options"] = options
        if not attrs.get("title") and not (inst and inst.title):
            attrs["title"] = self._default_title(kind, attrs)
        return attrs

    @staticmethod
    def _default_title(kind, attrs):
        if kind in (T.WEBSITE_CRAWL, T.URL):
            return attrs.get("url", "")[:255]
        if "file" in attrs:
            return os.path.basename(attrs["file"].name)[:255]
        return {T.TEXT: "Text", T.FAQ: "FAQs", T.PRODUCT: "Products and services"}.get(kind, "Source")


class SearchRequestSerializer(serializers.Serializer):
    query = serializers.CharField(max_length=1000)
    top_k = serializers.IntegerField(min_value=1, max_value=20, default=5)
