from rest_framework.routers import SimpleRouter

from .views import DiagnosticDesignationViewSet, PermitViewSet, RatNoticeViewSet

# Nested one level under the lab, like the members.
router = SimpleRouter()
router.register(r"labs/(?P<lab_public_id>[0-9a-f-]+)/permits", PermitViewSet, basename="lab-permit")
router.register(
    r"labs/(?P<lab_public_id>[0-9a-f-]+)/rat-notices", RatNoticeViewSet, basename="lab-rat-notice"
)
router.register(
    r"labs/(?P<lab_public_id>[0-9a-f-]+)/diagnostic-designations",
    DiagnosticDesignationViewSet,
    basename="lab-diagnostic-designation",
)
urlpatterns = router.urls
