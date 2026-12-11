"""Catalogue routes (mounted at /api/v1/catalog/). Trailing slash is optional."""

from django.urls import re_path

from apps.catalog import views

urlpatterns = [
    re_path(r"^stations/?$", views.StationListView.as_view(), name="catalog-stations"),
    re_path(r"^trains/search/?$", views.TrainSearchView.as_view(), name="catalog-search"),
    re_path(
        r"^trains/(?P<train_no>[0-9]{5})/?$", views.TrainDetailView.as_view(), name="catalog-train"
    ),
    re_path(
        r"^runs/(?P<run_id>[0-9]+)/availability/?$",
        views.RunAvailabilityView.as_view(),
        name="catalog-availability",
    ),
    re_path(r"^fare/?$", views.FareView.as_view(), name="catalog-fare"),
]
