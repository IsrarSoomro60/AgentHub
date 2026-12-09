from django.urls import path

from .views import ProviderCatalogView

urlpatterns = [
    path("ai/providers/", ProviderCatalogView.as_view(), name="ai-providers"),
]
