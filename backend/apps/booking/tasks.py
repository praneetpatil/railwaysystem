"""Celery tasks (notifications queue): ticket e-mail and SMS."""

import logging

from celery import shared_task
from django.core.mail import EmailMessage

from apps.booking.models import Booking
from apps.booking.services.expire import expire_holds as expire_holds_service
from apps.booking.services.read import booking_summary
from apps.booking.services.ticket import pdf_engine_error, render_ticket_pdf
from apps.booking.sms import get_sms_gateway
from apps.core.tasklock import single_instance

logger = logging.getLogger(__name__)


@shared_task(name="booking.send_ticket_email", queue="notifications", acks_late=True)  # type: ignore[untyped-decorator]
def send_ticket_email(pnr: str) -> bool:
    """E-mail the booking confirmation with the PDF e-ticket attached (when PDF works)."""
    booking = Booking.objects.select_related("run__train", "user").filter(pk=pnr).first()
    if booking is None:
        logger.warning("send_ticket_email: unknown pnr", extra={"pnr": pnr})
        return False
    t = booking_summary(booking)
    body = (
        f"Hello {booking.user.full_name},\n\n"
        f"Your booking is {t['booking_status']}.\n"
        f"PNR: {t['pnr']}\n"
        f"Train: {t['train_no']} {t['train_name']}\n"
        f"{t['from_station']['name']} ({t['from_station']['code']}) to "
        f"{t['to_station']['name']} ({t['to_station']['code']}) on {t['journey_date']}\n"
        f"Class {t['class_code']}, {t['pax_count']} passenger(s), total Rs {t['total_fare']}\n\n"
        "Have a pleasant journey.\nRailSeat"
    )
    msg = EmailMessage(
        subject=f"Your RailSeat ticket - PNR {pnr}", body=body, to=[booking.user.email]
    )
    if pdf_engine_error() is None:
        msg.attach(f"ticket-{pnr}.pdf", render_ticket_pdf(booking), "application/pdf")
    else:
        logger.warning("e-ticket PDF not attached: %s", pdf_engine_error())
    msg.send()
    return True


@shared_task(name="booking.send_sms", queue="notifications", acks_late=True)  # type: ignore[untyped-decorator]
def send_sms(pnr: str) -> bool:
    """Text the PNR and status to the booker's mobile number."""
    booking = Booking.objects.select_related("user").filter(pk=pnr).first()
    if booking is None:
        return False
    get_sms_gateway().send(
        booking.user.mobile,
        f"RailSeat: PNR {pnr} is {booking.booking_status}. Journey details are in your e-mail.",
    )
    return True


@shared_task(  # type: ignore[untyped-decorator]
    name="booking.expire_holds",
    queue="critical",
    acks_late=True,
    soft_time_limit=20,
    time_limit=30,
)
@single_instance("booking.expire_holds")
def expire_holds() -> dict[str, int]:
    """Release expired holds (scheduled every 30 s); returns ``{expired, seats_freed}``."""
    return expire_holds_service().as_dict()
