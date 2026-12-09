import re
from urllib.parse import urlparse
from zoneinfo import available_timezones

from django.core.validators import URLValidator
from rest_framework import serializers

from .models import Website

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
HOURS_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")
HTTP_URL = URLValidator(schemes=["http", "https"])
DOMAIN_RE = re.compile(r"^(\*\.)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")

MAX_FAQS = 200
MAX_PRODUCTS = 500
MAX_SOCIAL = 20
MAX_DOMAINS = 50


def _text(value, field, max_len):
    if not isinstance(value, str) or not value.strip():
        raise serializers.ValidationError(f"{field} must be a non-empty text.")
    value = value.strip()
    if len(value) > max_len:
        raise serializers.ValidationError(f"{field} must be at most {max_len} characters.")
    return value


class WebsiteSerializer(serializers.ModelSerializer):
    agents_count = serializers.IntegerField(read_only=True, default=0)
    knowledge_bases_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Website
        fields = (
            "id",
            "name",
            "url",
            "company_name",
            "industry",
            "description",
            "contact_email",
            "contact_phone",
            "address",
            "business_hours",
            "timezone",
            "products_services",
            "faqs",
            "social_links",
            "custom_instructions",
            "allowed_domains",
            "agents_count",
            "knowledge_bases_count",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")

    # ---- field validation -------------------------------------------------
    def validate_url(self, value):
        value = value.strip()
        HTTP_URL(value)
        organization = self.context["request"].organization
        clash = Website.objects.filter(organization=organization, url__iexact=value)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError("This website is already added to your organization.")
        return value

    def validate_timezone(self, value):
        if value not in available_timezones():
            raise serializers.ValidationError("Unknown timezone (use e.g. 'Asia/Karachi').")
        return value

    def validate_business_hours(self, value):
        """{"mon": "09:00-17:00", "sun": "closed"} - missing days are treated as closed."""
        if not isinstance(value, dict):
            raise serializers.ValidationError("Must be an object like {\"mon\": \"09:00-17:00\"}.")
        clean = {}
        for day, hours in value.items():
            key = str(day).lower()[:3]
            if key not in DAYS:
                raise serializers.ValidationError(f"Unknown day '{day}'. Use: {', '.join(DAYS)}.")
            if not isinstance(hours, str):
                raise serializers.ValidationError(f"Hours for '{day}' must be text.")
            hours = hours.strip().lower()
            if hours != "closed":
                if not HOURS_RE.match(hours):
                    raise serializers.ValidationError(f"Hours for '{day}' must look like 09:00-17:00 or 'closed'.")
                start, end = hours.split("-")
                if start >= end:
                    raise serializers.ValidationError(f"Hours for '{day}': opening must be before closing.")
            clean[key] = hours
        return clean

    def validate_faqs(self, value):
        if not isinstance(value, list):
            raise serializers.ValidationError("Must be a list of {question, answer}.")
        if len(value) > MAX_FAQS:
            raise serializers.ValidationError(f"At most {MAX_FAQS} FAQs.")
        clean = []
        for i, item in enumerate(value, 1):
            if not isinstance(item, dict):
                raise serializers.ValidationError(f"FAQ #{i} must be an object.")
            clean.append(
                {
                    "question": _text(item.get("question"), f"FAQ #{i} question", 500),
                    "answer": _text(item.get("answer"), f"FAQ #{i} answer", 5000),
                }
            )
        return clean

    def validate_products_services(self, value):
        if not isinstance(value, list):
            raise serializers.ValidationError("Must be a list of {name, description, price}.")
        if len(value) > MAX_PRODUCTS:
            raise serializers.ValidationError(f"At most {MAX_PRODUCTS} items.")
        clean = []
        for i, item in enumerate(value, 1):
            if isinstance(item, str):  # allow a plain name
                item = {"name": item}
            if not isinstance(item, dict):
                raise serializers.ValidationError(f"Item #{i} must be an object.")
            entry = {"name": _text(item.get("name"), f"Item #{i} name", 200)}
            for optional, limit in (("description", 2000), ("price", 100)):
                if item.get(optional) not in (None, ""):
                    entry[optional] = _text(str(item[optional]), f"Item #{i} {optional}", limit)
            clean.append(entry)
        return clean

    def validate_social_links(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Must be an object like {\"facebook\": \"https://...\"}.")
        if len(value) > MAX_SOCIAL:
            raise serializers.ValidationError(f"At most {MAX_SOCIAL} links.")
        clean = {}
        for network, link in value.items():
            if not isinstance(link, str):
                raise serializers.ValidationError(f"Link for '{network}' must be text.")
            link = link.strip()
            try:
                HTTP_URL(link)
            except Exception:
                raise serializers.ValidationError(f"Link for '{network}' is not a valid http(s) URL.")
            clean[str(network).strip().lower()[:30]] = link
        return clean

    def validate_allowed_domains(self, value):
        """Domains allowed to embed the widget. Accepts 'example.com' or a full URL; stored as bare hostnames."""
        if not isinstance(value, list):
            raise serializers.ValidationError("Must be a list of domains.")
        if len(value) > MAX_DOMAINS:
            raise serializers.ValidationError(f"At most {MAX_DOMAINS} domains.")
        clean = []
        for raw in value:
            if not isinstance(raw, str) or not raw.strip():
                raise serializers.ValidationError("Each domain must be non-empty text.")
            raw = raw.strip().lower()
            host = urlparse(raw if "://" in raw else f"//{raw}").hostname or ""
            valid_host = DOMAIN_RE.match(host) and ("." in host or host == "localhost")
            if not valid_host:
                raise serializers.ValidationError(f"'{raw}' is not a valid domain.")
            if host not in clean:
                clean.append(host)
        return clean
