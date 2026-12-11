"""Password and field validators."""

import re
from typing import Any

from django.core.exceptions import ValidationError

MOBILE_RE = re.compile(r"^[6-9][0-9]{9}$")


class LetterAndDigitValidator:
    """Django password validator: at least one letter and one digit."""

    def validate(self, password: str, user: Any = None) -> None:
        """Raise ValidationError unless the password has a letter and a digit."""
        if not (re.search(r"[A-Za-z]", password) and re.search(r"[0-9]", password)):
            raise ValidationError(
                "Password must contain at least one letter and one digit.",
                code="password_no_letter_digit",
            )

    def get_help_text(self) -> str:
        """Help text shown by Django."""
        return "Your password must contain at least one letter and one digit."
