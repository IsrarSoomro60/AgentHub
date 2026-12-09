from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import catalog


class ProviderCatalogView(APIView):
    """
    The AI providers the dashboard can offer when configuring an agent.

    Each entry says whether the provider is `implemented`, `enabled` by the platform admin and `configured` (the server
    has a key for it). Model and voice lists are suggestions: any valid model id can be typed in. API keys are never shown.
    """

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        data = catalog.get_catalog()
        return Response({"providers": data, "defaults": {kind: catalog.default_provider(kind, data) for kind in data}})
