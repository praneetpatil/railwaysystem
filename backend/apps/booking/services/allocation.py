"""Auto-allocation of berths for a group (pure functions, no database access).

Priority, in order:
1. honour each passenger's berth preference (senior citizens aged 60+ and passengers in the
   SS quota who state no preference are treated as preferring a lower berth, ``LB``);
2. keep the whole group in one coach and in as few compartments as possible;
3. lowest coach position, then lowest berth number.

If no single coach can seat the group it is split greedily over the coaches with the
most free berths (best effort on preferences).
"""

from dataclasses import dataclass
from itertools import combinations


@dataclass(frozen=True)
class Candidate:
    """A berth that is free for the whole journey."""

    seat_id: int
    coach_pos: int  # order of the coach in the train (run_coach_id order)
    berth_no: int
    berth_type: str
    compartment_no: int


@dataclass(frozen=True)
class Pax:
    """What allocation needs to know about a passenger."""

    index: int
    age: int
    berth_preference: str  # BerthPref value, "NONE" for no preference


def effective_preference(p: Pax, quota_code: str) -> str:
    """Preference after applying the senior-citizen / SS-quota lower-berth rule."""
    if p.berth_preference != "NONE":
        return p.berth_preference
    if p.age >= 60 or quota_code == "SS":
        return "LB"
    return "NONE"


def _assign(seats: list[Candidate], pax: list[Pax], quota_code: str) -> tuple[int, dict[int, int]]:
    """Match passengers to ``seats``; return ``(unmet_preferences, {pax.index: seat_id})``."""
    free = sorted(seats, key=lambda s: (s.coach_pos, s.berth_no))
    result: dict[int, int] = {}
    misses = 0
    # seniors first so they get the lower berths, then by original order
    order = sorted(pax, key=lambda p: (p.age < 60, p.index))
    unmatched: list[Pax] = []
    for p in order:
        want = effective_preference(p, quota_code)
        if want != "NONE":
            hit = next((s for s in free if s.berth_type == want), None)
            if hit is not None:
                result[p.index] = hit.seat_id
                free.remove(hit)
                continue
            misses += 1
        unmatched.append(p)
    for p, seat in zip(sorted(unmatched, key=lambda p: p.index), free, strict=False):
        result[p.index] = seat.seat_id
    return misses, result


def _best_in_coach(
    seats: list[Candidate], pax: list[Pax], quota_code: str
) -> tuple[tuple[int, int, int, tuple[int, ...]], dict[int, int]] | None:
    """Best placement of the whole group in one coach, or None if it does not fit."""
    n = len(pax)
    if len(seats) < n:
        return None
    by_comp: dict[int, list[Candidate]] = {}
    for s in seats:
        by_comp.setdefault(s.compartment_no, []).append(s)
    comps = sorted(by_comp)
    best: tuple[tuple[int, int, int, tuple[int, ...]], dict[int, int]] | None = None
    for k in range(1, len(comps) + 1):
        for subset in combinations(comps, k):
            pool = [s for c in subset for s in by_comp[c]]
            if len(pool) < n:
                continue
            misses, plan = _assign(pool, pax, quota_code)
            used = {s.compartment_no for s in pool if s.seat_id in plan.values()}
            score = (misses, len(used), seats[0].coach_pos, subset)
            if best is None or score < best[0]:
                best = (score, plan)
        if best is not None and best[0][0] == 0:
            break  # all preferences met with k compartments; more compartments cannot beat it
    return best


def allocate(candidates: list[Candidate], pax: list[Pax], quota_code: str) -> dict[int, int] | None:
    """Return ``{passenger index: seat_id}`` or ``None`` if there are not enough berths."""
    if len(candidates) < len(pax):
        return None
    coaches: dict[int, list[Candidate]] = {}
    for c in candidates:
        coaches.setdefault(c.coach_pos, []).append(c)

    best: tuple[tuple[int, int, int, tuple[int, ...]], dict[int, int]] | None = None
    for pos in sorted(coaches):
        found = _best_in_coach(coaches[pos], pax, quota_code)
        if found is not None and (best is None or found[0] < best[0]):
            best = found
    if best is not None:
        return best[1]

    # Split over coaches: most free berths first, then train order.
    chosen: list[Candidate] = []
    for pos in sorted(coaches, key=lambda p: (-len(coaches[p]), p)):
        chosen += sorted(coaches[pos], key=lambda s: (s.compartment_no, s.berth_no))
        if len(chosen) >= len(pax):
            break
    return _assign(chosen, pax, quota_code)[1]
