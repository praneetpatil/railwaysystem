"""Booking routes (mounted at /api/v1/booking/)."""

from django.urls import path

from apps.booking import views

urlpatterns = [
    path("holds/", views.HoldCreateView.as_view(), name="booking-hold-create"),
    path("holds/<int:hold_id>/", views.HoldDetailView.as_view(), name="booking-hold-detail"),
    path(
        "holds/<int:hold_id>/passengers/",
        views.HoldPassengersView.as_view(),
        name="booking-hold-passengers",
    ),
    path("waitlist/", views.WaitlistCreateView.as_view(), name="booking-waitlist"),
    path("bookings/", views.BookingListView.as_view(), name="booking-list"),
    path("bookings/<str:pnr>/", views.BookingDetailView.as_view(), name="booking-detail"),
    path("bookings/<str:pnr>/cancel/", views.CancelView.as_view(), name="booking-cancel"),
    path(
        "bookings/<str:pnr>/cancel-preview/",
        views.CancelPreviewView.as_view(),
        name="booking-cancel-preview",
    ),
    path("bookings/<str:pnr>/ticket.pdf", views.TicketPdfView.as_view(), name="booking-ticket"),
    path("pnr-status/<str:pnr>/", views.PnrStatusView.as_view(), name="booking-pnr-status"),
]
