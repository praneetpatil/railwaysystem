"""Payment routes (mounted at /api/v1/payments/)."""

from django.urls import path

from apps.payments import views

urlpatterns = [
    path("order/", views.CreateOrderView.as_view(), name="pay-order"),
    path("verify/", views.VerifyView.as_view(), name="pay-verify"),
    path("webhook/", views.WebhookView.as_view(), name="pay-webhook"),
    path("fake/complete/", views.FakeCompleteView.as_view(), name="pay-fake-complete"),
]
