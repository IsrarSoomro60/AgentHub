from rest_framework.routers import DefaultRouter

from .views import KnowledgeBaseViewSet, KnowledgeSourceViewSet

router = DefaultRouter()
router.register("knowledge-bases", KnowledgeBaseViewSet, basename="knowledge-base")
router.register("knowledge-sources", KnowledgeSourceViewSet, basename="knowledge-source")

urlpatterns = router.urls
