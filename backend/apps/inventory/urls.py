"""Inventory routes (mounted at /api/v1/inventory/)."""

from django.urls import path

from apps.inventory import views

urlpatterns = [
    path("runs/<int:run_id>/coaches/", views.CoachListView.as_view(), name="inv-coaches"),
    path(
        "runs/<int:run_id>/coaches/<int:run_coach_id>/seatmap/",
        views.SeatMapView.as_view(),
        name="inv-seatmap",
    ),
    path("admin/runs/", views.AdminRunListView.as_view(), name="inv-admin-runs"),
    path("admin/runs/<int:run_id>/open/", views.AdminOpenRunView.as_view(), name="inv-admin-open"),
    path(
        "admin/runs/<int:run_id>/seats/block/",
        views.AdminBlockView.as_view(),
        name="inv-admin-block",
    ),
    path(
        "admin/runs/<int:run_id>/seats/unblock/",
        views.AdminUnblockView.as_view(),
        name="inv-admin-unblock",
    ),
]
