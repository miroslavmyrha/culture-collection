from rest_framework.routers import SimpleRouter

from .views import (
    DiagnosticDesignationViewSet,
    GmoAuthorisationViewSet,
    HealthNoticeViewSet,
    LabGmoViewSet,
    PermitViewSet,
    RatNoticeViewSet,
)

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
router.register(
    r"labs/(?P<lab_public_id>[0-9a-f-]+)/gmo-authorisations",
    GmoAuthorisationViewSet,
    basename="lab-gmo-authorisation",
)
router.register(r"labs/(?P<lab_public_id>[0-9a-f-]+)/gmos", LabGmoViewSet, basename="lab-gmo")
router.register(
    r"labs/(?P<lab_public_id>[0-9a-f-]+)/health-notices",
    HealthNoticeViewSet,
    basename="lab-health-notice",
)
urlpatterns = router.urls
