from django.db import transaction
from django.db.models import Count
from rest_framework import filters

from apps.accounts import plans
from apps.accounts.models import Membership
from apps.core.tenancy import TenantModelViewSet
from .knowledge_sync import ensure_website_knowledge
from .models import Website
from .serializers import WebsiteSerializer


class WebsiteViewSet(TenantModelViewSet):
    """
    Websites / businesses of the active organization.

    Query params: `search` (name, url, company), `industry`, `ordering` (name, created_at).
    Deleting a website also deletes its agents (its knowledge bases are kept), so it needs admin or owner.
    """

    queryset = Website.objects.all()
    serializer_class = WebsiteSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "url", "company_name"]
    ordering_fields = ["name", "created_at", "updated_at"]
    ordering = ["-created_at"]

    @property
    def required_role(self):
        return Membership.Role.ADMIN if self.request.method == "DELETE" else None

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .annotate(
                agents_count=Count("agents", distinct=True),
                knowledge_bases_count=Count("knowledge_bases", distinct=True),
            )
        )
        industry = self.request.query_params.get("industry")
        if industry:
            qs = qs.filter(industry__iexact=industry)
        return qs

    @transaction.atomic
    def perform_create(self, serializer):
        plans.check_websites(self.request.organization)
        website = serializer.save(organization=self.request.organization)
        # Journey: add website -> knowledge is created automatically (crawl + business profile, indexed in the background)
        ensure_website_knowledge(website)
        # re-read with the counts annotated so the response shows the real numbers
        serializer.instance = self.get_queryset().get(pk=website.pk)

    @transaction.atomic
    def perform_update(self, serializer):
        website = serializer.save()
        ensure_website_knowledge(website)  # refreshes the business profile / crawl URL when they changed
