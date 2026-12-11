"""E-ticket rendering: HTML (always) and PDF (WeasyPrint, needs the GTK/Pango runtime)."""

import logging
from functools import lru_cache
from typing import Any

import segno
from django.core.cache import cache
from django.template.loader import render_to_string

from apps.booking.models import Booking
from apps.booking.services.read import booking_summary
from apps.core.exceptions import ServiceUnavailable

logger = logging.getLogger(__name__)
PDF_CACHE_SECONDS = 3600


@lru_cache(maxsize=1)
def pdf_engine_error() -> str | None:
    """``None`` if WeasyPrint works, otherwise why it does not (e.g. GTK missing on Windows)."""
    try:
        import weasyprint  # noqa: F401
    except (ImportError, OSError) as exc:
        return str(exc).splitlines()[0] if str(exc) else exc.__class__.__name__
    return None


def qr_data_uri(text: str) -> str:
    """SVG data URI of a QR code containing ``text``."""
    return str(segno.make(text, error="m").svg_data_uri(scale=4, border=1))


def render_ticket_html(booking: Booking, summary: dict[str, Any] | None = None) -> str:
    """The printable e-ticket (also used as the source of the PDF)."""
    data = summary or booking_summary(booking)
    return render_to_string("ticket.html", {"t": data, "qr": qr_data_uri(data["pnr"])})


def render_ticket_pdf(booking: Booking) -> bytes:
    """PDF bytes of the e-ticket, cached for an hour per ``pnr`` and booking ``version``.

    Raises:
        ServiceUnavailable: the PDF engine cannot be loaded.
    """
    key = f"ticket:{booking.pnr}:{booking.version}"
    cached = cache.get(key)
    if cached is not None:
        return bytes(cached)
    if pdf_engine_error() is not None:
        raise ServiceUnavailable(
            "PDF generation is unavailable on this server.",
            details={"reason": pdf_engine_error()},
        )
    from weasyprint import HTML

    pdf: bytes = HTML(string=render_ticket_html(booking)).write_pdf()
    cache.set(key, pdf, PDF_CACHE_SECONDS)
    return pdf
