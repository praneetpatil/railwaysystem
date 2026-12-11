"""Monitoring routes (mounted at /api/v1/monitoring/)."""

from django.urls import path

from apps.monitoring import views

urlpatterns = [
    path("summary/", views.SummaryView.as_view(), name="mon-summary"),
    path("alerts/", views.AlertListView.as_view(), name="mon-alerts"),
    path("alerts/<int:alert_id>/ack/", views.AlertAckView.as_view(), name="mon-alert-ack"),
    path("invariants/", views.InvariantListView.as_view(), name="mon-invariants"),
    path("invariants/run/", views.InvariantRunView.as_view(), name="mon-invariants-run"),
    path("snapshots/", views.SnapshotListView.as_view(), name="mon-snapshots"),
]
