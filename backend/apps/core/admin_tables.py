"""Read-only browser for models with composite primary keys.

Django 5.2's admin cannot register ``CompositePrimaryKey`` models, so these tables
(route stops, seat-segment inventory, ...) are exposed under ``/admin/tables/`` with
search, simple equality filters and pagination. Access needs an admin-site login.
"""

from dataclasses import dataclass, field
from typing import Any

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import models
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse
from django.template.response import TemplateResponse
from django.urls import URLPattern, path


@dataclass(frozen=True)
class TableConfig:
    """How one composite-key model is shown."""

    model: type[models.Model]
    list_display: tuple[str, ...]
    search_fields: tuple[str, ...] = ()
    list_filter: tuple[str, ...] = ()
    key: str = field(init=False)

    def __post_init__(self) -> None:
        """Compute the URL key ``app_label.model_name``."""
        object.__setattr__(
            self, "key", f"{self.model._meta.app_label}.{self.model._meta.model_name}"
        )


TABLES: dict[str, TableConfig] = {}


def register_table(
    model: type[models.Model],
    *,
    list_display: tuple[str, ...],
    search_fields: tuple[str, ...] = (),
    list_filter: tuple[str, ...] = (),
) -> None:
    """Register a composite-key model for the read-only table browser."""
    cfg = TableConfig(model, list_display, search_fields, list_filter)
    TABLES[cfg.key] = cfg


def _index(request: HttpRequest) -> HttpResponse:
    context = {
        **admin.site.each_context(request),
        "title": "Composite-key tables (read-only)",
        "tables": [
            {"key": c.key, "name": str(c.model._meta.verbose_name_plural).title()}
            for c in sorted(TABLES.values(), key=lambda c: c.key)
        ],
    }
    return TemplateResponse(request, "admin/core/tables_index.html", context)


def _table(request: HttpRequest, key: str) -> HttpResponse:
    cfg = TABLES.get(key)
    if cfg is None:
        raise Http404("Unknown table")
    qs = cfg.model._default_manager.all()

    query = request.GET.get("q", "").strip()
    if query and cfg.search_fields:
        cond = Q()
        for f in cfg.search_fields:
            cond |= Q(**{f"{f}__icontains": query})
        qs = qs.filter(cond)

    active_filters: dict[str, str] = {}
    for f in cfg.list_filter:
        value = request.GET.get(f, "").strip()
        if value:
            try:
                qs = qs.filter(**{f: value})
                active_filters[f] = value
            except (ValidationError, ValueError):
                continue  # ignore values that do not fit the column type

    qs = qs.order_by("pk")
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    rows: list[list[Any]] = [[getattr(obj, col, "") for col in cfg.list_display] for obj in page]
    context = {
        **admin.site.each_context(request),
        "title": str(cfg.model._meta.verbose_name_plural).title(),
        "cfg": cfg,
        "columns": cfg.list_display,
        "rows": rows,
        "page": page,
        "q": query,
        "filters": [(f, active_filters.get(f, "")) for f in cfg.list_filter],
    }
    return TemplateResponse(request, "admin/core/table.html", context)


def get_urls() -> list[URLPattern]:
    """URL patterns to include *before* the admin site's own URLs."""
    return [
        path("admin/tables/", admin.site.admin_view(_index), name="admin_tables"),
        path("admin/tables/<str:key>/", admin.site.admin_view(_table), name="admin_table"),
    ]
