"""Root URL configuration."""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.core.admin_tables import get_urls as admin_table_urls
from apps.core.views import healthz
from apps.monitoring.views import metrics_view

APPS = (
    "core",
    "accounts",
    "catalog",
    "inventory",
    "booking",
    "waitlist",
    "payments",
    "realtime",
    "concurrency",
    "monitoring",
)

# accounts is served under /api/v1/auth/ (decision D12 / Module 3).
URL_PREFIX = {"accounts": "auth"}

urlpatterns = [
    *admin_table_urls(),
    path("admin/", admin.site.urls),
    path("healthz", healthz, name="healthz"),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    path(
        "metrics", metrics_view, name="prometheus-django-metrics"
    ),  # IP allow list via METRICS_ALLOWED_IPS
    *[path(f"api/v1/{URL_PREFIX.get(name, name)}/", include(f"apps.{name}.urls")) for name in APPS],
]

if settings.DEBUG and "silk" in settings.INSTALLED_APPS:
    urlpatterns += [path("silk/", include("silk.urls", namespace="silk"))]
