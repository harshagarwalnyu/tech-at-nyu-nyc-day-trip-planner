"""
Property and regression tests for the Scheduler.

Key invariants we care about (these replace 80% of manual output-auditing):
  1. No non-meal stop departs after its own close_time on the trip weekday.
  2. No stop arrives after end_time.
  3. insert_meals is idempotent — running it twice with the same meals
     produces the same schedule as running it once.

Plus explicit regression cases for the bugs the reviewer flagged:
  - Frick on Saturday: default hours 10:00-18:00; must not be scheduled 19:02-20:15
    after meal insertion shifts later stops forward.
  - Smorgasburg Williamsburg: opens 11:00; must be triaged (not silently kept)
    if the earliest feasible arrival means a >90min wait.
"""
from __future__ import annotations

from datetime import date, time

import pytest

from models import (
    Coordinates,
    DayPlan,
    Location,
    MealPreferences,
    OperatingHours,
    Pace,
    ScheduleStop,
    TransitLeg,
    TransitMatrix,
    TransitMode,
    TransitThresholds,
    UserPreferences,
)
from scheduler import Scheduler, _hours_for_weekday

SATURDAY = date(2026, 4, 18)  # Saturday — used for Frick regression
FRIDAY = date(2026, 4, 17)    # Friday — Frick extended hours (till 21:00)


# ─── Fixtures and helpers ────────────────────────────────────────────────────


def _loc(
    name: str,
    lat: float = 40.77,
    lng: float = -73.97,
    duration: int = 90,
    hours: dict[str, OperatingHours] | None = None,
) -> Location:
    return Location(
        name=name,
        address=f"{name} address",
        coordinates=Coordinates(lat=lat, lng=lng),
        typical_visit_duration_minutes=duration,
        operating_hours=hours or {"default": OperatingHours(open_time=time(10, 0), close_time=time(18, 0))},
    )


def _matrix(loc_names: list[str], transit_minutes: int = 5) -> TransitMatrix:
    n = len(loc_names)
    matrix: list[list[TransitLeg | None]] = []
    for i in range(n):
        row: list[TransitLeg | None] = []
        for j in range(n):
            if i == j:
                row.append(None)
            else:
                row.append(
                    TransitLeg(
                        origin=loc_names[i],
                        destination=loc_names[j],
                        mode=TransitMode.WALK,
                        duration_minutes=transit_minutes,
                        distance_km=0.5,
                    )
                )
        matrix.append(row)
    return TransitMatrix(locations=loc_names, matrix=matrix)


def _minutes(hhmm: str) -> int:
    h, m = map(int, hhmm.split(":"))
    return h * 60 + m


def _prefs(trip_date: date = SATURDAY, end_time: str = "21:00") -> UserPreferences:
    return UserPreferences(
        start_time="09:00",
        end_time=end_time,
        pace=Pace.MODERATE,
        trip_date=trip_date,
        transit_thresholds=TransitThresholds(),
        meal_preferences=MealPreferences(include_meals=False),
    )


# ─── Invariant helpers ───────────────────────────────────────────────────────


def assert_no_stop_past_close(day_plan: DayPlan, trip_date: date) -> None:
    weekday = ["monday", "tuesday", "wednesday", "thursday",
               "friday", "saturday", "sunday"][trip_date.weekday()]
    for stop in day_plan.stops:
        if stop.is_meal_stop:
            continue
        hours = _hours_for_weekday(stop.location, weekday)
        if hours is None or hours.is_closed:
            continue
        close_min = hours.close_time.hour * 60 + hours.close_time.minute
        if hours.close_time < hours.open_time:
            close_min += 24 * 60
        departure = _minutes(stop.departure_time)
        assert departure <= close_min, (
            f"Stop {stop.location.name!r} departs at {stop.departure_time} "
            f"but closes at {hours.close_time.strftime('%H:%M')}"
        )


def assert_no_stop_past_end(day_plan: DayPlan) -> None:
    end_min = _minutes(day_plan.end_time)
    for stop in day_plan.stops:
        arrival = _minutes(stop.arrival_time)
        departure = _minutes(stop.departure_time)
        assert arrival <= end_min, (
            f"Stop {stop.location.name!r} arrives at {stop.arrival_time} past end {day_plan.end_time}"
        )
        assert departure <= end_min, (
            f"Stop {stop.location.name!r} departs at {stop.departure_time} past end {day_plan.end_time}"
        )


def assert_no_overlaps(day_plan: DayPlan) -> None:
    last_dep = -1
    for stop in day_plan.stops:
        arr = _minutes(stop.arrival_time)
        dep = _minutes(stop.departure_time)
        assert arr >= last_dep, f"Overlap at {stop.location.name!r}: arrives {arr} but previous departed {last_dep}"
        last_dep = dep


# ─── Regression: the bug the reviewer flagged ────────────────────────────────


def _frick() -> Location:
    # Frick is tuesday=closed, friday=10-21, everything else default 10-18.
    return _loc(
        "The Frick Collection",
        lat=40.7710, lng=-73.9673,
        duration=90,
        hours={
            "default": OperatingHours(open_time=time(10, 0), close_time=time(18, 0)),
            "tuesday": OperatingHours(is_closed=True),
            "friday": OperatingHours(open_time=time(10, 0), close_time=time(21, 0)),
        },
    )


def _met() -> Location:
    return _loc(
        "The Metropolitan Museum of Art",
        lat=40.7794, lng=-73.9632,
        duration=180,
        hours={
            "default": OperatingHours(open_time=time(10, 0), close_time=time(17, 0)),
            "friday": OperatingHours(open_time=time(10, 0), close_time=time(21, 0)),
            "saturday": OperatingHours(open_time=time(10, 0), close_time=time(21, 0)),
        },
    )


def test_validate_triages_stop_pushed_entirely_past_close():
    """Regression for Saturday Frick at 19:02-20:15.

    Frick on Saturday closes at 18:00 (default hours). If meal insertion or
    upstream shifts push Frick's arrival past its close_time, the stop must be
    removed (triaged) rather than silently rendered.
    """
    frick = _frick()
    plan = DayPlan(
        day_number=1,
        start_time="09:00",
        end_time="21:00",
        stops=[
            ScheduleStop(
                order=1,
                location=frick,
                arrival_time="19:02",
                departure_time="20:15",
                duration_minutes=73,
                description="",
            ),
        ],
    )
    sched = Scheduler()
    out = sched.validate_and_fix_schedule(plan, preferences=_prefs(trip_date=SATURDAY))

    scheduled_names = {s.location.name for s in out.stops}
    triaged_names = {t.location.name for t in out.triaged_locations}
    assert frick.name not in scheduled_names, "Frick must not appear in the schedule past close"
    assert frick.name in triaged_names, "Frick must be triaged with a close-time reason"
    assert_no_stop_past_close(out, SATURDAY)


def test_validate_trims_stop_partially_past_close():
    """If a stop arrives before close but would depart past it, trim duration."""
    frick = _frick()
    plan = DayPlan(
        day_number=1,
        start_time="09:00",
        end_time="21:00",
        stops=[
            ScheduleStop(
                order=1,
                location=frick,
                arrival_time="17:00",
                departure_time="18:30",  # 30 min past the 18:00 Saturday close
                duration_minutes=90,
                description="",
            ),
        ],
    )
    sched = Scheduler()
    out = sched.validate_and_fix_schedule(plan, preferences=_prefs(trip_date=SATURDAY))

    assert len(out.stops) == 1
    assert out.stops[0].departure_time == "18:00"
    assert out.stops[0].duration_minutes == 60
    assert_no_stop_past_close(out, SATURDAY)


def test_end_to_end_schedule_plus_meals_respects_close():
    """A full schedule → insert_meals → validate pipeline shouldn't land a stop past close."""
    met = _met()
    frick = _frick()
    matrix = _matrix([met.name, frick.name], transit_minutes=5)

    sched = Scheduler()
    plan = sched.schedule(
        locations=[met, frick],
        route_order=[0, 1],
        transit_matrix=matrix,
        preferences=_prefs(trip_date=SATURDAY),
    )
    plan = sched.insert_meals(
        plan,
        [
            {"meal_type": mt, "name": f"{mt}-spot", "description": "",
             "price_range": "$$", "insider_tip": "", "address": ""}
            for mt in ("breakfast", "lunch", "dinner")
        ],
    )
    plan = sched.validate_and_fix_schedule(plan, preferences=_prefs(trip_date=SATURDAY))
    assert_no_stop_past_close(plan, SATURDAY)
    assert_no_stop_past_end(plan)
    assert_no_overlaps(plan)


def test_frick_gets_full_time_on_friday():
    """On Friday the Frick closes at 21:00, so it should stay scheduled."""
    met = _met()
    frick = _frick()
    matrix = _matrix([met.name, frick.name], transit_minutes=5)

    sched = Scheduler()
    plan = sched.schedule(
        locations=[met, frick],
        route_order=[0, 1],
        transit_matrix=matrix,
        preferences=_prefs(trip_date=FRIDAY),
    )
    plan = sched.insert_meals(
        plan,
        [{"meal_type": "lunch", "name": "Lunch", "description": "",
          "price_range": "$$", "insider_tip": "", "address": ""}],
    )
    plan = sched.validate_and_fix_schedule(plan, preferences=_prefs(trip_date=FRIDAY))

    # Frick should still be present as a non-meal stop.
    frick_stops = [s for s in plan.stops if s.location.name == frick.name and not s.is_meal_stop]
    assert len(frick_stops) == 1
    assert_no_stop_past_close(plan, FRIDAY)


def test_opens_too_late_triage():
    """Smorgasburg-style: opens at 14:00. Arrival at ~09:05 means a 295-min wait (>90),
    so the location must be triaged rather than silently kept."""
    late_opener = _loc(
        "Late Opener",
        duration=60,
        hours={"default": OperatingHours(open_time=time(14, 0), close_time=time(18, 0))},
    )
    early = _loc(
        "Early Start",
        duration=60,
        hours={"default": OperatingHours(open_time=time(8, 0), close_time=time(20, 0))},
    )
    matrix = _matrix([early.name, late_opener.name], transit_minutes=5)

    sched = Scheduler()
    plan = sched.schedule(
        locations=[early, late_opener],
        route_order=[1, 0],  # late opener first — triggers the long-wait triage
        transit_matrix=matrix,
        preferences=_prefs(end_time="20:00"),
    )
    triaged_names = {t.location.name for t in plan.triaged_locations}
    assert late_opener.name in triaged_names
    scheduled_names = {s.location.name for s in plan.stops}
    assert late_opener.name not in scheduled_names


def test_closed_weekday_is_triaged():
    """Frick is closed on Tuesday — must be triaged, never scheduled."""
    tuesday = date(2026, 4, 14)  # Tuesday
    frick = _frick()
    other = _loc("Other")
    matrix = _matrix([other.name, frick.name], transit_minutes=3)

    sched = Scheduler()
    plan = sched.schedule(
        locations=[other, frick],
        route_order=[0, 1],
        transit_matrix=matrix,
        preferences=_prefs(trip_date=tuesday),
    )
    scheduled = {s.location.name for s in plan.stops}
    triaged = {t.location.name for t in plan.triaged_locations}
    assert frick.name not in scheduled
    assert frick.name in triaged


# ─── insert_meals idempotency ────────────────────────────────────────────────


def test_insert_meals_is_idempotent():
    """Running insert_meals twice should not add extra meals the second time."""
    a = _loc("A", duration=60, hours={"default": OperatingHours(open_time=time(9, 0), close_time=time(20, 0))})
    b = _loc("B", duration=60, hours={"default": OperatingHours(open_time=time(9, 0), close_time=time(20, 0))})
    matrix = _matrix([a.name, b.name])

    sched = Scheduler()
    plan = sched.schedule([a, b], [0, 1], matrix, _prefs())

    meals = [
        {"meal_type": "lunch", "name": "Lunch Spot", "description": "Tasty",
         "price_range": "$$", "insider_tip": "", "address": ""}
    ]
    once = sched.insert_meals(plan, meals)
    once_times = [(s.location.name, s.arrival_time, s.departure_time, s.is_meal_stop)
                  for s in once.stops]

    twice = sched.insert_meals(once, meals)
    twice_times = [(s.location.name, s.arrival_time, s.departure_time, s.is_meal_stop)
                   for s in twice.stops]

    assert once_times == twice_times, (
        f"insert_meals was not idempotent:\n once={once_times}\n twice={twice_times}"
    )


# ─── Property: invariants hold for a parametrized sweep ──────────────────────


# Hypothesis is optional — fall back to a plain parametrize if it's not installed.
try:
    from hypothesis import given
    from hypothesis import settings as hyp_settings
    from hypothesis import strategies as st
    HAS_HYPOTHESIS = True
except ImportError:
    HAS_HYPOTHESIS = False


def _synthesize_day(close_hours: list[int], visit_durations: list[int], trip_date: date = SATURDAY) -> DayPlan:
    """Build a small day plan and run the full schedule → insert_meals → validate pipeline."""
    assert len(close_hours) == len(visit_durations)
    locations = []
    for i, (close_h, dur) in enumerate(zip(close_hours, visit_durations)):
        close_time = time(min(23, max(11, close_h)), 0)
        locations.append(
            _loc(
                f"Stop{i}",
                lat=40.77 + i * 0.01,
                lng=-73.97 - i * 0.01,
                duration=dur,
                hours={"default": OperatingHours(open_time=time(9, 0), close_time=close_time)},
            )
        )
    matrix = _matrix([loc.name for loc in locations], transit_minutes=5)
    sched = Scheduler()
    plan = sched.schedule(
        locations=locations,
        route_order=list(range(len(locations))),
        transit_matrix=matrix,
        preferences=_prefs(trip_date=trip_date),
    )
    plan = sched.insert_meals(
        plan,
        [{"meal_type": mt, "name": f"{mt}-spot", "description": "",
          "price_range": "$$", "insider_tip": "", "address": ""}
         for mt in ("breakfast", "lunch", "dinner")],
    )
    plan = sched.validate_and_fix_schedule(plan, preferences=_prefs(trip_date=trip_date))
    return plan


if HAS_HYPOTHESIS:
    @hyp_settings(max_examples=50, deadline=None)
    @given(
        close_hours=st.lists(st.integers(min_value=12, max_value=23), min_size=1, max_size=5),
        visit_durations=st.lists(st.integers(min_value=30, max_value=180), min_size=1, max_size=5),
    )
    def test_invariants_hold_for_random_plans(close_hours, visit_durations):
        n = min(len(close_hours), len(visit_durations))
        close_hours = close_hours[:n]
        visit_durations = visit_durations[:n]
        plan = _synthesize_day(close_hours, visit_durations)
        assert_no_stop_past_close(plan, SATURDAY)
        assert_no_stop_past_end(plan)
        assert_no_overlaps(plan)
else:
    @pytest.mark.parametrize("close_hours,visit_durations", [
        ([18, 18, 18], [120, 90, 60]),
        ([15, 22, 20], [180, 45, 60]),
        ([13, 18, 21], [60, 120, 90]),
        ([20], [240]),
        ([14, 16], [90, 120]),
    ])
    def test_invariants_hold_for_random_plans(close_hours, visit_durations):
        plan = _synthesize_day(close_hours, visit_durations)
        assert_no_stop_past_close(plan, SATURDAY)
        assert_no_stop_past_end(plan)
        assert_no_overlaps(plan)


# ─── Boundary cases ──────────────────────────────────────────────────────────


def test_empty_plan_returns_empty():
    sched = Scheduler()
    plan = sched.schedule(
        locations=[],
        route_order=[],
        transit_matrix=TransitMatrix(locations=[], matrix=[]),
        preferences=_prefs(),
    )
    assert plan.stops == []


def test_validate_on_empty_plan_is_noop():
    sched = Scheduler()
    plan = DayPlan(day_number=1, start_time="09:00", end_time="21:00", stops=[])
    out = sched.validate_and_fix_schedule(plan, preferences=_prefs())
    assert out.stops == []


def test_trims_stop_past_end_time_after_meal_shift():
    """A stop that arrives before end but departs past it should be clamped, not dropped.
    This happens when a meal insertion shifts a later stop partway past end_time."""
    long_stop = _loc(
        "LongStop",
        duration=180,
        hours={"default": OperatingHours(open_time=time(9, 0), close_time=time(23, 0))},
    )
    plan = DayPlan(
        day_number=1,
        start_time="09:00",
        end_time="12:00",
        stops=[
            ScheduleStop(
                order=1,
                location=long_stop,
                arrival_time="11:00",
                departure_time="13:30",  # 90 min past end_time
                duration_minutes=150,
                description="",
            ),
        ],
    )
    sched = Scheduler()
    plan = sched.validate_and_fix_schedule(plan, preferences=_prefs(end_time="12:00"))
    assert len(plan.stops) == 1
    assert plan.stops[0].departure_time == "12:00"
    assert plan.stops[0].duration_minutes == 60
