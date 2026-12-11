"""Concurrency routes (mounted at /api/v1/concurrency/)."""

from django.urls import path

from apps.concurrency import views

urlpatterns = [
    path("config/", views.ConfigView.as_view(), name="cc-config"),
    path("lock-events/", views.LockEventListView.as_view(), name="cc-lock-events"),
    path("deadlocks/", views.DeadlockListView.as_view(), name="cc-deadlocks"),
    path("live-waits/", views.LiveWaitsView.as_view(), name="cc-live-waits"),
]
