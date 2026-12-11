"""Berth layout generation (coach layouts for SL, 3A, 2A)."""

from dataclasses import dataclass

from django.db import transaction

from apps.catalog.models import BerthLayout, CoachType
from apps.core.exceptions import ValidationFailed

#: Berth order inside one eight-berth compartment (6 main berths + 2 side berths).
COMPARTMENT_PATTERN: tuple[str, ...] = ("LB", "MB", "UB", "LB", "MB", "UB", "SL", "SU")
#: Berth order inside one 2A compartment (4 main berths + 2 side berths).
TWO_TIER_PATTERN: tuple[str, ...] = ("LB", "UB", "LB", "UB", "SL", "SU")
#: Trailing berths of a 2A coach (end of coach), making 7*6 + 4 = 46.
TWO_TIER_TAIL: tuple[str, ...] = ("LB", "UB", "SL", "SU")


@dataclass(frozen=True)
class BerthSpec:
    """One generated berth of a coach layout."""

    berth_no: int
    berth_type: str
    compartment_no: int
    is_rac_berth: bool


def generate_berth_layout(coach_type: CoachType) -> list[BerthSpec]:
    """Return the berth layout for a coach type (SL 72, 3A 64, 2A 46).

    Side-lower (``SL``) berths become RAC berths, limited to the class's
    ``rac_per_coach`` (they are shared by two passengers).

    Raises:
        ValidationFailed: if the class has no layout rule or the generated
            berth count differs from ``coach_type.total_berths``.
    """
    class_code = coach_type.travel_class_id
    layout: list[tuple[str, int]] = []  # (berth_type, compartment_no)
    if class_code in {"SL", "3A"}:
        compartments = coach_type.total_berths // len(COMPARTMENT_PATTERN)
        for comp in range(1, compartments + 1):
            layout += [(b, comp) for b in COMPARTMENT_PATTERN]
    elif class_code == "2A":
        full = (coach_type.total_berths - len(TWO_TIER_TAIL)) // len(TWO_TIER_PATTERN)
        for comp in range(1, full + 1):
            layout += [(b, comp) for b in TWO_TIER_PATTERN]
        layout += [(b, full + 1) for b in TWO_TIER_TAIL]
    else:
        raise ValidationFailed(
            f"No berth layout rule for class {class_code}.", code="NO_LAYOUT_RULE"
        )
    if len(layout) != coach_type.total_berths:
        raise ValidationFailed(
            f"Layout for {class_code} has {len(layout)} berths, "
            f"expected {coach_type.total_berths}.",
            code="LAYOUT_MISMATCH",
        )

    rac_left = coach_type.travel_class.rac_per_coach if coach_type.travel_class.rac_allowed else 0
    specs: list[BerthSpec] = []
    for berth_no, (berth_type, comp) in enumerate(layout, start=1):
        is_rac = berth_type == "SL" and rac_left > 0
        if is_rac:
            rac_left -= 1
        specs.append(BerthSpec(berth_no, berth_type, comp, is_rac))
    return specs


@transaction.atomic
def ensure_berth_layout(coach_type: CoachType) -> int:
    """Insert the generated layout rows that are missing; return how many were added."""
    existing = set(
        BerthLayout.objects.filter(coach_type=coach_type).values_list("berth_no", flat=True)
    )
    new_rows = [
        BerthLayout(
            coach_type=coach_type,
            berth_no=s.berth_no,
            berth_type=s.berth_type,
            compartment_no=s.compartment_no,
            is_rac_berth=s.is_rac_berth,
        )
        for s in generate_berth_layout(coach_type)
        if s.berth_no not in existing
    ]
    BerthLayout.objects.bulk_create(new_rows)
    return len(new_rows)
