"""
Scheduler: assigns arrival/departure times to an optimized route,
respecting operating hours and user pace preferences. Pure and deterministic —
takes an explicit weekday so tests don't depend on wall-clock day.
"""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta

from models import (
    DayPlan,
    Location,
    OperatingHours,
    Pace,
    ScheduleStop,
    TransitLeg,
    TransitMatrix,
    TriageCriteria,
    TriagedLocation,
    UserPreferences,
)

logger = logging.getLogger(__name__)

PACE_MULTIPLIERS: dict[Pace, float] = {
    Pace.RELAXED: 1.4,
    Pace.MODERATE: 1.0,
    Pace.FAST: 0.7,
}

# Meal windows (minutes from midnight)
MEAL_WINDOWS: dict[str, tuple[int, int]] = {
    "breakfast": (7 * 60, 10 * 60),
    "lunch": (11 * 60 + 30, 14 * 60),
    "dinner": (17 * 60 + 30, 20 * 60),
}

MEAL_DURATION_MIN = 45
MIN_USEFUL_VISIT_MIN = 20

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _resolve_weekday(preferences: UserPreferences) -> str:
    """Resolve which weekday to use for operating hours.

    Uses preferences.trip_date when set, otherwise falls back to today.
    Threading this through makes scheduler behavior deterministic for tests.
    """
    if preferences.trip_date is not None:
        return _WEEKDAYS[preferences.trip_date.weekday()]
    return datetime.now().strftime("%A").lower()


def _hours_for_weekday(location: Location, weekday: str) -> OperatingHours | None:
    """Return operating hours for a given weekday, falling back to 'default'."""
    if not location.operating_hours:
        return None
    if weekday in location.operating_hours:
        return location.operating_hours[weekday]
    if "default" in location.operating_hours:
        return location.operating_hours["default"]
    return None


class Scheduler:
    """Assigns times to stops in the optimized route."""

    def schedule(
        self,
        locations: list[Location],
        route_order: list[int],
        transit_matrix: TransitMatrix,
        preferences: UserPreferences,
    ) -> DayPlan:
        pace_mult = PACE_MULTIPLIERS[preferences.pace]
        weekday = _resolve_weekday(preferences)

        start_dt = self._parse_time(preferences.start_time)
        end_dt = self._parse_time(preferences.end_time)
        current_time = start_dt

        stops: list[ScheduleStop] = []
        triaged: list[TriagedLocation] = []
        total_transit = 0
        total_visit = 0
        order_counter = 1

        prev_name = ""

        for loc_index in route_order:
            location = locations[loc_index]
            hours = _hours_for_weekday(location, weekday)
            visit_duration = round(location.typical_visit_duration_minutes * pace_mult)

            transit_leg: TransitLeg | None = None
            arrival = current_time
            if stops:
                i = (
                    transit_matrix.locations.index(prev_name)
                    if prev_name in transit_matrix.locations
                    else -1
                )
                j = (
                    transit_matrix.locations.index(location.name)
                    if location.name in transit_matrix.locations
                    else -1
                )
                if i >= 0 and j >= 0 and transit_matrix.matrix[i][j]:
                    transit_leg = transit_matrix.matrix[i][j]
                    arrival += timedelta(minutes=transit_leg.duration_minutes)

            if hours and hours.is_closed:
                triaged.append(
                    TriagedLocation(
                        location=location,
                        reason="Closed today",
                        criteria=TriageCriteria.GEOGRAPHIC,
                    )
                )
                continue

            if hours and not hours.is_closed:
                open_dt = datetime.combine(arrival.date(), hours.open_time)
                if arrival < open_dt:
                    wait_minutes = int((open_dt - arrival).total_seconds() / 60)
                    if wait_minutes <= 90:
                        arrival = open_dt
                    else:
                        triaged.append(
                            TriagedLocation(
                                location=location,
                                reason=(
                                    f"Opens at {hours.open_time.strftime('%I:%M %p')} — "
                                    f"too long to wait ({wait_minutes} min)"
                                ),
                                criteria=TriageCriteria.GEOGRAPHIC,
                            )
                        )
                        continue

            if hours and not hours.is_closed:
                close_dt = datetime.combine(arrival.date(), hours.close_time)
                if hours.close_time < hours.open_time:
                    close_dt += timedelta(days=1)
                departure = arrival + timedelta(minutes=visit_duration)
                if departure > close_dt:
                    available = int((close_dt - arrival).total_seconds() / 60)
                    if available >= MIN_USEFUL_VISIT_MIN:
                        visit_duration = available
                    else:
                        triaged.append(
                            TriagedLocation(
                                location=location,
                                reason=(
                                    f"Closes at {hours.close_time.strftime('%I:%M %p')} — "
                                    "not enough time for a visit"
                                ),
                                criteria=TriageCriteria.GEOGRAPHIC,
                            )
                        )
                        continue

            departure = arrival + timedelta(minutes=visit_duration)
            if departure > end_dt:
                triaged.append(
                    TriagedLocation(
                        location=location,
                        reason=(
                            f"Would finish at {departure.strftime('%I:%M %p')} — "
                            f"past end time of {end_dt.strftime('%I:%M %p')}"
                        ),
                        criteria=TriageCriteria.GEOGRAPHIC,
                    )
                )
                continue

            stop = ScheduleStop(
                order=order_counter,
                location=location,
                arrival_time=arrival.strftime("%H:%M"),
                departure_time=departure.strftime("%H:%M"),
                duration_minutes=visit_duration,
                description=location.description,
            )

            if stops and transit_leg:
                stops[-1].transit_to_next = transit_leg
                total_transit += transit_leg.duration_minutes

            stops.append(stop)
            current_time = departure
            prev_name = location.name
            total_visit += visit_duration
            order_counter += 1

        if stops:
            stops[-1].transit_to_next = None

        return DayPlan(
            day_number=1,
            title=self._generate_title(stops),
            stops=stops,
            total_transit_minutes=total_transit,
            total_visit_minutes=total_visit,
            start_time=preferences.start_time,
            end_time=preferences.end_time,
            triaged_locations=triaged,
        )

    def insert_meals(
        self,
        day_plan: DayPlan,
        meal_suggestions: list[dict] | None = None,
    ) -> DayPlan:
        """Insert meal breaks into the schedule at appropriate times.

        Each inserted meal shifts all subsequent stops forward by MEAL_DURATION_MIN.
        Idempotent once day_plan.stops contains meal stops (we skip meal types
        that are already present).
        """
        if not day_plan.stops:
            return day_plan

        new_stops: list[ScheduleStop] = []
        shift_minutes = 0
        inserted_meals: set[str] = {
            s.meal_type for s in day_plan.stops
            if s.is_meal_stop and s.meal_type
        }

        for stop in day_plan.stops:
            if shift_minutes > 0 and not stop.is_meal_stop:
                stop.arrival_time = self._add_minutes_to_time(stop.arrival_time, shift_minutes)
                stop.departure_time = self._add_minutes_to_time(stop.departure_time, shift_minutes)

            if stop.is_meal_stop:
                new_stops.append(stop)
                continue

            arrival_minutes = self._time_str_to_minutes(stop.arrival_time)

            for meal_type, (earliest, latest) in MEAL_WINDOWS.items():
                if meal_type in inserted_meals:
                    continue
                if not (earliest <= arrival_minutes <= latest):
                    continue

                suggestion = None
                if meal_suggestions:
                    suggestion = next(
                        (s for s in meal_suggestions if s.get("meal_type") == meal_type),
                        None,
                    )

                meal_name = suggestion["name"] if suggestion else f"{meal_type.title()} break"
                meal_desc = (
                    suggestion.get("description", "")
                    if suggestion
                    else f"Time for {meal_type}!"
                )
                if suggestion and (tip := suggestion.get("insider_tip", "")):
                    meal_desc += f"\n💡 Tip: {tip}"

                price_range = (suggestion or {}).get("price_range", "$$")
                price_band = {"$": 15.0, "$$": 30.0, "$$$": 60.0, "$$$$": 110.0}
                meal_cost = price_band.get(
                    price_range.strip() if isinstance(price_range, str) else "$$",
                    30.0,
                )

                meal_arrival = stop.arrival_time
                meal_departure = self._add_minutes_to_time(meal_arrival, MEAL_DURATION_MIN)

                meal_stop = ScheduleStop(
                    order=0,
                    location=Location(
                        name=meal_name,
                        description=meal_desc,
                        typical_visit_duration_minutes=MEAL_DURATION_MIN,
                        address=suggestion.get("address", "") if suggestion else "",
                    ),
                    arrival_time=meal_arrival,
                    departure_time=meal_departure,
                    duration_minutes=MEAL_DURATION_MIN,
                    description=meal_desc,
                    is_meal_stop=True,
                    meal_type=meal_type,
                    estimated_cost_usd=meal_cost,
                )
                new_stops.append(meal_stop)
                inserted_meals.add(meal_type)

                shift_minutes += MEAL_DURATION_MIN
                stop.arrival_time = self._add_minutes_to_time(stop.arrival_time, MEAL_DURATION_MIN)
                stop.departure_time = self._add_minutes_to_time(stop.departure_time, MEAL_DURATION_MIN)

            new_stops.append(stop)

        for i, stop in enumerate(new_stops):
            stop.order = i + 1

        day_plan.stops = new_stops
        day_plan.total_visit_minutes = sum(
            s.duration_minutes for s in new_stops if not s.skipped
        )
        return day_plan

    def validate_and_fix_schedule(
        self,
        day_plan: DayPlan,
        preferences: UserPreferences | None = None,
        end_time: str | None = None,
    ) -> DayPlan:
        """Final pass: guarantees no overlaps, no stop past close_time, no stop past end_time.

        When preferences is provided, uses trip_date for deterministic weekday resolution
        and re-checks each non-meal stop against its operating hours. This is what catches
        the class of bug where a meal insertion shifts a museum visit past its close time.
        """
        stops = [s for s in day_plan.stops if not s.skipped]
        if not stops:
            return day_plan

        # 1. Resolve overlaps by shifting later stops forward.
        for i in range(len(stops) - 1):
            dep_minutes = self._time_str_to_minutes(stops[i].departure_time)
            arr_minutes = self._time_str_to_minutes(stops[i + 1].arrival_time)
            if arr_minutes < dep_minutes:
                gap = dep_minutes - arr_minutes
                for j in range(i + 1, len(stops)):
                    stops[j].arrival_time = self._add_minutes_to_time(
                        stops[j].arrival_time, gap
                    )
                    stops[j].departure_time = self._add_minutes_to_time(
                        stops[j].departure_time, gap
                    )

        # 2. Re-validate each stop against its own close_time for the right weekday.
        if preferences is not None:
            weekday = _resolve_weekday(preferences)
            kept_after_close: list[ScheduleStop] = []
            triaged_for_close: list[TriagedLocation] = []
            for stop in stops:
                if stop.is_meal_stop:
                    kept_after_close.append(stop)
                    continue
                hours = _hours_for_weekday(stop.location, weekday)
                if not hours or hours.is_closed:
                    if hours and hours.is_closed:
                        triaged_for_close.append(
                            TriagedLocation(
                                location=stop.location,
                                reason="Closed on the trip date",
                                criteria=TriageCriteria.GEOGRAPHIC,
                            )
                        )
                        continue
                    kept_after_close.append(stop)
                    continue

                arrival = self._time_str_to_minutes(stop.arrival_time)
                departure = self._time_str_to_minutes(stop.departure_time)
                close_min = hours.close_time.hour * 60 + hours.close_time.minute
                # Handle overnight hours (e.g. 21:00-02:00): treat close as next day.
                if hours.close_time < hours.open_time:
                    close_min += 24 * 60

                if departure <= close_min:
                    kept_after_close.append(stop)
                    continue

                available = close_min - arrival
                if available >= MIN_USEFUL_VISIT_MIN:
                    stop.departure_time = hours.close_time.strftime("%H:%M")
                    stop.duration_minutes = available
                    kept_after_close.append(stop)
                else:
                    triaged_for_close.append(
                        TriagedLocation(
                            location=stop.location,
                            reason=(
                                f"Closes at {hours.close_time.strftime('%I:%M %p')} — "
                                "pushed past close after scheduling"
                            ),
                            criteria=TriageCriteria.GEOGRAPHIC,
                        )
                    )
            stops = kept_after_close
            day_plan.triaged_locations = list(day_plan.triaged_locations) + triaged_for_close

        # 3. Trim stops past end_time (preferences takes precedence over end_time arg).
        final_end = None
        if preferences is not None:
            final_end = preferences.end_time
        elif end_time is not None:
            final_end = end_time

        if final_end:
            end_minutes = self._time_str_to_minutes(final_end)
            kept: list[ScheduleStop] = []
            for stop in stops:
                arr = self._time_str_to_minutes(stop.arrival_time)
                if arr >= end_minutes:
                    if not stop.is_meal_stop:
                        day_plan.triaged_locations.append(
                            TriagedLocation(
                                location=stop.location,
                                reason="Pushed past end time after meal breaks",
                                criteria=TriageCriteria.GEOGRAPHIC,
                            )
                        )
                    continue
                dep = self._time_str_to_minutes(stop.departure_time)
                if dep > end_minutes:
                    stop.departure_time = final_end
                    stop.duration_minutes = end_minutes - arr
                kept.append(stop)
            stops = kept

        # Renumber surviving stops.
        for i, stop in enumerate(stops):
            stop.order = i + 1

        day_plan.stops = stops
        return day_plan

    def _parse_time(self, time_str: str) -> datetime:
        h, m = map(int, time_str.split(":"))
        return datetime.combine(datetime.today(), time(h, m))

    def _time_str_to_minutes(self, time_str: str) -> int:
        h, m = map(int, time_str.split(":"))
        return h * 60 + m

    def _add_minutes_to_time(self, time_str: str, minutes: int) -> str:
        dt = self._parse_time(time_str)
        dt += timedelta(minutes=minutes)
        return dt.strftime("%H:%M")

    def _generate_title(self, stops: list[ScheduleStop]) -> str:
        if not stops:
            return "Empty Day Plan"
        boroughs = {s.location.borough.value for s in stops if s.location.borough}
        if len(boroughs) == 1:
            return f"A Day in {next(iter(boroughs))}"
        if len(boroughs) == 2:
            return f"Exploring {' & '.join(sorted(boroughs))}"
        return "NYC Day Trip"


scheduler = Scheduler()
