"""Pure tests for the auto-allocation algorithm (no database)."""

from apps.booking.services.allocation import Candidate, Pax, allocate

PATTERN = ["LB", "MB", "UB", "LB", "MB", "UB", "SL", "SU"]


def coach(pos: int, free_compartments: list[int] | None = None, size: int = 3) -> list[Candidate]:
    """A coach with ``size`` compartments of 8 berths; seat ids are pos*1000 + berth_no."""
    comps = free_compartments if free_compartments is not None else list(range(1, size + 1))
    out = []
    for comp in comps:
        for i, btype in enumerate(PATTERN):
            berth_no = (comp - 1) * 8 + i + 1
            out.append(Candidate(pos * 1000 + berth_no, pos, berth_no, btype, comp))
    return out


def pax(*specs: tuple[int, str]) -> list[Pax]:
    return [Pax(i, age, pref) for i, (age, pref) in enumerate(specs)]


def test_group_of_four_stays_in_one_compartment_of_the_first_coach() -> None:
    plan = allocate(coach(1) + coach(2), pax(*[(30, "NONE")] * 4), "GN")
    assert plan is not None
    seats = list(plan.values())
    assert len(set(seats)) == 4
    assert {s // 1000 for s in seats} == {1}
    assert len({(s % 1000 - 1) // 8 for s in seats}) == 1  # one compartment
    assert sorted(seats) == [1001, 1002, 1003, 1004]  # lowest berths first


def test_preferences_are_honoured_before_compartment_grouping() -> None:
    cands = [
        Candidate(1, 1, 1, "LB", 1), Candidate(2, 1, 2, "MB", 1),
        Candidate(3, 1, 9, "LB", 2), Candidate(4, 1, 10, "UB", 2),
    ]  # fmt: skip
    plan = allocate(cands, pax((30, "LB"), (30, "LB")), "GN")
    assert plan is not None and sorted(plan.values()) == [1, 3]  # two compartments, both LB


def test_fewest_compartments_when_preferences_equal() -> None:
    plan = allocate(coach(1, [1, 2, 3]), pax(*[(25, "NONE")] * 3), "GN")
    assert plan is not None
    assert {(s - 1000 - 1) // 8 for s in plan.values()} == {0}


def test_seniors_and_ss_quota_get_lower_berths() -> None:
    plan = allocate(coach(1, [1]), pax((65, "NONE"), (30, "NONE")), "GN")
    assert plan is not None and plan[0] == 1001  # senior -> LB (berth 1)
    ss = allocate(coach(1, [1]), pax((30, "NONE"), (30, "NONE")), "SS")
    assert ss is not None and {1001, 1004} == set(ss.values())  # both LB


def test_senior_beats_other_lb_requests_for_the_last_lower_berth() -> None:
    cands = [Candidate(1, 1, 1, "LB", 1), Candidate(2, 1, 2, "MB", 1), Candidate(3, 1, 3, "UB", 1)]
    plan = allocate(cands, pax((30, "LB"), (70, "NONE")), "GN")
    assert plan is not None and plan[1] == 1 and plan[0] != 1


def test_explicit_non_lower_preferences() -> None:
    plan = allocate(coach(1, [1]), pax((30, "UB"), (30, "SU")), "GN")
    assert plan is not None
    assert plan[0] in {1003, 1006} and plan[1] == 1008


def test_split_across_coaches_when_no_single_coach_fits() -> None:
    cands = coach(1, [1])[:3] + coach(2, [1])[:3]  # 3 free in each coach
    plan = allocate(cands, pax(*[(30, "NONE")] * 5), "GN")
    assert plan is not None and len(set(plan.values())) == 5
    assert {s // 1000 for s in plan.values()} == {1, 2}


def test_not_enough_berths() -> None:
    assert allocate(coach(1, [1])[:2], pax(*[(30, "NONE")] * 3), "GN") is None
    assert allocate([], pax((30, "NONE")), "GN") is None
