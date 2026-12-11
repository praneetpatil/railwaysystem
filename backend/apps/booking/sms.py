"""SMS gateway interface. The console gateway logs messages (development / tests)."""

import logging
from typing import Protocol

from django.conf import settings
from django.utils.module_loading import import_string

logger = logging.getLogger(__name__)


class SmsGateway(Protocol):
    """Anything that can send a text message."""

    def send(self, to: str, text: str) -> None:
        """Send ``text`` to the 10-digit mobile number ``to``."""


class ConsoleSmsGateway:
    """Writes the SMS to the log instead of sending it."""

    def send(self, to: str, text: str) -> None:
        """Log the message."""
        logger.info("sms", extra={"to": to, "text": text})


def get_sms_gateway() -> SmsGateway:
    """Instantiate the gateway named by ``settings.SMS_GATEWAY``."""
    gateway: SmsGateway = import_string(settings.SMS_GATEWAY)()
    return gateway
