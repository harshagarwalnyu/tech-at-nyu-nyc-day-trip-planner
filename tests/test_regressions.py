"""Regression tests: stops must never vanish or get another stop's transit leg."""

import asyncio
from datetime import date, time

import output_generators
import pipeline
from models import (
    Coordinates,
    DayPlan,
    Location,
    OperatingHours,
    PlanMetadata,
    PlanResponse,
    ScheduleStop,
    TransitLeg,
    TransitMatrix,
    TransitMode,
    TransitThresholds,
    UserPreferences,
)
from places import _parse_llm_hours
from routing import RoutingService
from scheduler import Scheduler

SATURDAY = date(2026, 4, 18)


def _loc(name, closed=False, duration=60):
    return Location(
        name=name,
        coordinates=Coordinates(lat=40.75, lng=-73.98),
        typical_visit_duration_minutes=duration,
        operating_hours={"default": OperatingHours(is_closed=closed)},
    )


def _matrix(names):
    return TransitMatrix(
        locations=names,
        matrix=[
            [
                None
                if a == b
                else TransitLeg(
                    origin=a,
                    destination=b,
                    mode=TransitMode.SUBWAY,
                    duration_minutes=10,
                    distance_km=1,
                )
                for b in names
            ]
            for a in names
        ],
    )


def test_skipped_stop_does_not_leak_transit():
    locs = [_loc("A"), _loc("B", closed=True), _loc("C")]
    plan = Scheduler().schedule(
        locs, [0, 1, 2], _matrix(["A", "B", "C"]), UserPreferences(trip_date=SATURDAY)
    )
    leg = plan.stops[0].transit_to_next
    assert (leg.origin, leg.destination) == ("A", "C")
    assert plan.total_transit_minutes == 10
    assert plan.stops[1].arrival_time == "10:10"


def test_stops_over_the_daily_cap_are_listed_as_not_included():
    locs = [_loc(f"L{i}", duration=20) for i in range(10)]
    plan = asyncio.run(
        pipeline._build_single_day(locs, UserPreferences(trip_date=SATURDAY), 1)
    )
    names = [s.location.name for s in plan.stops] + [
        t.location.name for t in plan.triaged_locations
    ]
    assert sorted(names) == sorted(loc.name for loc in locs)


def test_stop_pushed_past_end_time_is_listed():
    stop = ScheduleStop(
        order=1,
        location=_loc("Late"),
        arrival_time="18:30",
        departure_time="19:00",
        duration_minutes=30,
    )
    plan = Scheduler().validate_and_fix_schedule(
        DayPlan(stops=[stop]),
        preferences=UserPreferences(end_time="18:00", trip_date=SATURDAY),
    )
    assert [t.location.name for t in plan.triaged_locations] == ["Late"]


def test_unknown_hours_do_not_mean_closed():
    hours = _parse_llm_hours({"monday": "unknown", "tuesday": "closed"})
    assert "monday" not in hours
    assert hours["tuesday"].is_closed
    assert hours.get("wednesday") is None


def test_day_two_uses_its_own_weekday():
    loc = _loc("Weekend only")
    loc.operating_hours = {
        "saturday": OperatingHours(is_closed=True),
        "sunday": OperatingHours(open_time=time(9, 0), close_time=time(18, 0)),
    }
    plan = asyncio.run(
        pipeline._build_single_day([loc], UserPreferences(trip_date=SATURDAY), 2)
    )
    assert [s.location.name for s in plan.stops] == ["Weekend only"]


def test_names_are_escaped_in_map_and_pdf():
    loc = _loc("<img src=x onerror=alert(1)>")
    stop = ScheduleStop(
        order=1,
        location=loc,
        arrival_time="10:00",
        departure_time="11:00",
        duration_minutes=60,
    )
    plan = PlanResponse(
        days=[DayPlan(title="<b>t</b>", stops=[stop])],
        metadata=PlanMetadata(
            total_locations_input=1,
            total_locations_scheduled=1,
            total_locations_triaged=0,
        ),
    )
    for html in (
        output_generators.generate_html_map(plan),
        output_generators.render_pdf_html(plan),
    ):
        assert "<img src=x onerror" not in html
        assert "<b>t</b>" not in html


def test_google_routes_honours_walk_threshold():
    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"routes": [{"duration": "600s", "distanceMeters": 1600}]}

    class FakeClient:
        is_closed = False

        async def post(self, *_args, **_kwargs):
            return FakeResponse()

    service = RoutingService()
    service._client = FakeClient()
    here = Coordinates(lat=40.75, lng=-73.98)
    leg = asyncio.run(
        service._google_routes(here, here, "a", "b", TransitThresholds(walk_max_miles=2))
    )
    assert leg.mode == TransitMode.WALK
