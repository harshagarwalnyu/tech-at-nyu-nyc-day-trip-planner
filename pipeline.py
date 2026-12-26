"""
Pipeline: orchestrates the full flow from raw location names to a complete day plan.

Flow: Input → Geocode → LLM batch enrichment → Transit Matrix → Optimize → Schedule
   → Weather → Narrative + Meals → Validate → Aggregate.

Design notes:
- Enrichment is now a single LLM call regardless of location count (see
  llm_service.enrich_locations). For a 5-stop plan that's ~5x fewer tokens than
  the previous per-location fan-out.
- validate_and_fix_schedule is always called with preferences so each stop is
  re-checked against its close_time on the trip weekday. Without this the
  Saturday-Frick-past-18:00 regression could slip back in.
- Cost model: subway/bus is per-person (each rider pays a fare), rideshare is
  per-trip (shared across the group). Group size is a rough multiplier on
  visit duration — see approach.md for caveats.
"""
from __future__ import annotations

import asyncio
import logging
import time as time_module
from datetime import date, timedelta

from geocoding import geocoding_service
from history import check_repeats, format_repeat_warning, record_visit
from llm import llm_service
from models import (
    Coordinates,
    DayPlan,
    Location,
    OperatingHours,
    PlanMetadata,
    PlanRequest,
    PlanResponse,
    TransitMode,
    TriageCriteria,
    TriagedLocation,
    settings,
)
from optimizer import optimizer
from places import _llm_to_places, _safe_default, places_service
from routing import routing_service
from scheduler import scheduler
from weather import weather_service

logger = logging.getLogger(__name__)


def _resolve_day_date(preferences, day_number: int) -> date:
    base_date = preferences.trip_date or date.today()
    return base_date + timedelta(days=max(0, day_number - 1))


async def run_pipeline(request: PlanRequest) -> PlanResponse:
    start_time = time_module.time()
    preferences = request.preferences
    transit_source = "haversine_estimate"

    # ─── Step 1: Geocode ───────────────────────────────────────────────────
    logger.info(f"Step 1: Geocoding {len(request.locations)} locations...")
    geo_results = await asyncio.gather(
        *(geocoding_service.geocode(name) for name in request.locations)
    )
    resolved_locations: list[Location] = [
        Location(
            name=name,
            address=geo.get("address", ""),
            coordinates=Coordinates(lat=geo["lat"], lng=geo["lng"]),
            borough=geo.get("borough"),
            place_id=geo.get("place_id"),
        )
        for name, geo in zip(request.locations, geo_results)
    ]
    if any(geo.get("source") == "google_maps" for geo in geo_results):
        transit_source = "google_maps"
    logger.info(f"  Geocoded {len(resolved_locations)} locations")

    # ─── Step 2: Batch LLM enrichment (single call for all) ───────────────
    logger.info("Step 2: Enriching locations via LLM batch call...")
    if settings.has_llm:
        enriched_list = await llm_service.enrich_locations([
            {"name": loc.name, "address": loc.address}
            for loc in resolved_locations
        ])
        seed_entries: list[tuple[str, dict]] = []
        for loc, enriched in zip(resolved_locations, enriched_list):
            if enriched:
                details = _llm_to_places(enriched)
            else:
                details = _safe_default()
            _apply_details_to_location(loc, details)
            seed_entries.append((loc.name, details))
        places_service.seed_cache(seed_entries)
    else:
        logger.warning("No LLM key — falling back to per-location enrichment")
        enrichment_tasks = [
            places_service.get_place_details(loc.name, loc.place_id, loc.address)
            for loc in resolved_locations
        ]
        results = await asyncio.gather(*enrichment_tasks, return_exceptions=True)
        for loc, details in zip(resolved_locations, results):
            if isinstance(details, Exception):
                logger.warning(f"Enrichment failed for {loc.name}: {details}")
                continue
            _apply_details_to_location(loc, details)

    # ─── Step 2b: Budget cap — triage locations whose admission cost alone
    # would push the per-person running total over the cap. ────────────────
    if preferences.budget_per_person_usd is not None:
        cap = preferences.budget_per_person_usd
        must_see_lower = {n.lower().strip() for n in preferences.must_see_locations}
        running = 0.0
        kept: list[Location] = []
        budget_triaged: list[TriagedLocation] = []
        # Sort: must-see first, then cheapest-first to maximize stops within cap.
        sorted_locs = sorted(
            resolved_locations,
            key=lambda location: (
                location.name.lower().strip() not in must_see_lower,
                location.estimated_admission_cost_usd,
            ),
        )
        for loc in sorted_locs:
            cost = loc.estimated_admission_cost_usd or 0.0
            if loc.name.lower().strip() in must_see_lower or running + cost <= cap:
                kept.append(loc)
                running += cost
            else:
                budget_triaged.append(TriagedLocation(
                    location=loc,
                    reason=(
                        f"Over budget — adding ${cost:.0f}/person would bring "
                        f"admission total to ${running + cost:.0f} (cap: ${cap:.0f})"
                    ),
                    criteria=TriageCriteria.USER_PREFERENCE,
                ))
        if budget_triaged:
            logger.info(
                f"  Budget cap ${cap:.0f}/person: kept {len(kept)}, "
                f"triaged {len(budget_triaged)}"
            )
        # Restore original relative order for kept locations.
        name_order = {loc.name: i for i, loc in enumerate(resolved_locations)}
        resolved_locations = sorted(
            kept, key=lambda location: name_order.get(location.name, 999)
        )
        # Budget-triaged locations will be added to each day plan at the end.
        _budget_triaged = budget_triaged
    else:
        _budget_triaged = []

    # ─── Step 2c: Visit history warning ──────────────────────────────────
    repeat_names = check_repeats(request.locations)
    if repeat_names:
        logger.warning(format_repeat_warning(repeat_names))

    # ─── Step 2d: Group scaling (rough multiplier — see approach.md) ──────
    if preferences.group_size > 1:
        scale = 1.0 + min(0.4, 0.08 * (preferences.group_size - 1))
        for loc in resolved_locations:
            loc.typical_visit_duration_minutes = int(
                loc.typical_visit_duration_minutes * scale
            )
        logger.info(
            f"  Group size {preferences.group_size}: scaling visits by {scale:.2f}x"
        )

    # ─── Step 2c: Accessibility heads-up ──────────────────────────────────
    if preferences.accessibility_needs:
        inaccessible = [
            location.name
            for location in resolved_locations
            if location.wheelchair_accessible is False
        ]
        if inaccessible:
            logger.warning(
                f"  Accessibility flag set; these may have limitations: {', '.join(inaccessible)}"
            )

    # ─── Step 3: Weather ────────────────────────────────────────────────
    logger.info("Step 3: Checking weather...")
    weather = await weather_service.get_current_weather()
    if weather:
        logger.info(f"  Weather: {weather_service.get_weather_recommendation(weather)}")
        if weather.condition.value in ("rain", "snow", "extreme"):
            resolved_locations.sort(
                key=lambda location: (
                    not location.rainy_day_friendly,
                    location.is_outdoor,
                )
            )

    # ─── Step 4: Starting location ───────────────────────────────────────
    if preferences.starting_location:
        logger.info(f"Step 4: Adding starting location: {preferences.starting_location}")
        start_geo = await geocoding_service.geocode(preferences.starting_location)
        start_loc = Location(
            name=preferences.starting_location,
            address=start_geo.get("address", ""),
            coordinates=Coordinates(lat=start_geo["lat"], lng=start_geo["lng"]),
            borough=start_geo.get("borough"),
            typical_visit_duration_minutes=0,
        )
        resolved_locations.insert(0, start_loc)

    # ─── Step 5: Multi-day or single-day ────────────────────────────────
    max_per_day = settings.max_locations_per_day
    multi_day_plans: list[DayPlan] = []

    if len(resolved_locations) > max_per_day and preferences.multi_day and settings.has_llm:
        logger.info(f"Step 5: Multi-day planning for {len(resolved_locations)} locations...")
        triage_result = await llm_service.triage_locations(
            all_locations=[
                {
                    "name": location.name,
                    "category": location.category.value if location.category else "other",
                    "borough": location.borough.value if location.borough else "unknown",
                }
                for location in resolved_locations
            ],
            max_per_day=max_per_day,
            user_interests=preferences.interests,
        )
        if isinstance(triage_result, dict) and triage_result.get("multi_day"):
            for day_group in triage_result["multi_day"]:
                day_locations = [
                    loc for loc in resolved_locations
                    if loc.name in day_group.get("locations", [])
                ]
                if day_locations:
                    day_plan = await _build_single_day(
                        locations=day_locations,
                        preferences=preferences,
                        day_number=day_group.get("day", 1),
                    )
                    day_plan.title = day_group.get("theme", day_plan.title)
                    multi_day_plans.append(day_plan)

    if not multi_day_plans:
        multi_day_plans = [
            await _build_single_day(
                locations=resolved_locations,
                preferences=preferences,
                day_number=1,
                must_see=preferences.must_see_locations,
            )
        ]

    else:
        planned = {
            name
            for plan in multi_day_plans
            for name in [s.location.name for s in plan.stops]
            + [t.location.name for t in plan.triaged_locations]
        }
        multi_day_plans[-1].triaged_locations += [
            TriagedLocation(
                location=loc,
                reason="Not assigned to any day",
                criteria=TriageCriteria.LLM_REASONING,
            )
            for loc in resolved_locations
            if loc.name not in planned and loc.name != preferences.starting_location
        ]

    # Inject budget-triaged locations into every day's triaged list.
    for day_plan in multi_day_plans:
        day_plan.triaged_locations = list(day_plan.triaged_locations) + _budget_triaged

    # ─── Step 6: Narrative + meals in parallel per day ──────────────────
    logger.info("Step 6: Generating narrative and meal suggestions...")
    for day_plan in multi_day_plans:
        if settings.has_llm and day_plan.stops:
            narrative_task = llm_service.generate_day_narrative(
                stops=[
                    {
                        "name": s.location.name,
                        "arrival": s.arrival_time,
                        "departure": s.departure_time,
                        "category": s.location.category.value if s.location.category else "other",
                    }
                    for s in day_plan.stops if not s.is_meal_stop
                ],
                title=day_plan.title,
                group_size=preferences.group_size,
                club_name=preferences.club_name,
            )
            if preferences.meal_preferences.include_meals:
                meals_task = llm_service.suggest_meals(
                    stops=[{"name": s.location.name, "arrival": s.arrival_time}
                           for s in day_plan.stops],
                    preferences={
                        "cuisine_preferences": preferences.meal_preferences.cuisine_preferences,
                        "dietary_restrictions": preferences.meal_preferences.dietary_restrictions,
                        "budget": preferences.meal_preferences.budget or "$$",
                        "group_size": preferences.group_size,
                    },
                    exclude_names=request.locations,
                )
            else:
                async def _no_meals() -> list:
                    return []
                meals_task = _no_meals()
            try:
                narrative, meals = await asyncio.gather(
                    narrative_task, meals_task, return_exceptions=True
                )
            except Exception as e:
                logger.warning(f"LLM gather failed: {e}")
                narrative, meals = {}, []

            if isinstance(narrative, dict):
                day_plan.summary = narrative.get("day_summary", "")
                descs = narrative.get("stop_descriptions", [])
                for stop in day_plan.stops:
                    matching = [
                        d for d in descs
                        if d.get("name", "").lower() in stop.location.name.lower()
                        or stop.location.name.lower() in d.get("name", "").lower()
                    ]
                    if matching:
                        stop.description = matching[0].get("description", stop.description)
                        tip = matching[0].get("insider_tip", "")
                        if tip:
                            stop.description += f"\n💡 Tip: {tip}"

            if isinstance(meals, list) and meals:
                day_plan = scheduler.insert_meals(day_plan, meals)

        if weather and day_plan.date == date.today():
            day_plan.weather = weather

        # ─── Validation: each stop is re-checked against its own close_time ─
        day_plan = scheduler.validate_and_fix_schedule(
            day_plan, preferences=preferences.model_copy(update={"trip_date": day_plan.date})
        )

        _aggregate_costs_and_walking(day_plan, preferences)

    # ─── Build response ─────────────────────────────────────────────────
    elapsed = time_module.time() - start_time
    total_scheduled = sum(
        len([s for s in dp.stops if not s.skipped]) for dp in multi_day_plans
    )
    total_triaged = sum(len(dp.triaged_locations) for dp in multi_day_plans)

    metadata = PlanMetadata(
        total_locations_input=len(request.locations),
        total_locations_scheduled=total_scheduled,
        total_locations_triaged=total_triaged,
        llm_model_used=settings.llm_primary_model if settings.has_llm else "none",
        transit_data_source=transit_source,
        generation_time_seconds=round(elapsed, 2),
    )
    logger.info(
        f"Pipeline complete in {elapsed:.1f}s: "
        f"{total_scheduled} scheduled, {total_triaged} triaged"
    )
    # Record all input locations as planned (for repeat-visit detection).
    record_visit(request.locations, multi_day_plans[0].date if multi_day_plans else preferences.trip_date)
    return PlanResponse(days=multi_day_plans, metadata=metadata)


async def _build_single_day(
    locations: list[Location],
    preferences,  # UserPreferences
    day_number: int,
    must_see: list[str] | None = None,
) -> DayPlan:
    """Build a single day plan from a list of pre-enriched locations."""
    loc_data = [
        {"name": loc.name, "coordinates": loc.coordinates}
        for loc in locations if loc.coordinates
    ]
    transit_matrix = await routing_service.build_transit_matrix(
        loc_data, preferences.transit_thresholds
    )
    start_index = 0 if preferences.starting_location else None
    max_locs = settings.max_locations_per_day

    route_order = optimizer.optimize(
        transit_matrix=transit_matrix,
        start_index=start_index,
        max_locations=max_locs if len(locations) > max_locs else None,
        must_include_names=must_see or [],
        all_location_names=[loc.name for loc in locations],
    )
    day_date = _resolve_day_date(preferences, day_number)
    day_plan = scheduler.schedule(
        locations=locations,
        route_order=route_order,
        transit_matrix=transit_matrix,
        preferences=preferences.model_copy(update={"trip_date": day_date}),
    )
    routed = set(route_order)
    day_plan.triaged_locations += [
        TriagedLocation(
            location=loc,
            reason=f"Over the {max_locs}-stop limit for one day",
            criteria=TriageCriteria.GEOGRAPHIC,
        )
        for i, loc in enumerate(locations)
        if i not in routed
    ]
    day_plan.day_number = day_number
    day_plan.date = day_date
    return day_plan


def _apply_details_to_location(loc: Location, details: dict) -> None:
    """Copy enrichment fields onto a Location object in place."""
    loc.category = details.get("category", loc.category)
    loc.is_outdoor = details.get("is_outdoor", loc.is_outdoor)
    loc.rating = details.get("rating", loc.rating)
    loc.typical_visit_duration_minutes = details.get(
        "typical_visit_duration_minutes", 60
    )
    loc.estimated_admission_cost_usd = float(
        details.get("estimated_admission_cost_usd", 0.0)
    )
    loc.photo_highlight = details.get("photo_highlight", "") or ""
    loc.wheelchair_accessible = details.get("wheelchair_accessible")
    loc.rainy_day_friendly = bool(details.get("rainy_day_friendly", False))
    loc.enrichment_source = details.get("source", "default")

    hours_data = details.get("hours", {})
    loc.operating_hours = {}
    for day_key, hours_obj in hours_data.items():
        if isinstance(hours_obj, OperatingHours):
            loc.operating_hours[day_key] = hours_obj
        elif isinstance(hours_obj, dict):
            loc.operating_hours[day_key] = OperatingHours(**hours_obj)

    if details.get("description"):
        loc.description = details["description"]
    loc.energy_level = details.get("energy_level", "medium")
    loc.group_note = details.get("group_note", "")


# ─── Cost aggregation ────────────────────────────────────────────────────


# Cost model assumptions — documented here AND surfaced in approach.md so the
# numbers aren't quietly wrong.
#   - Admission: per-person (each visitor pays a ticket).
#   - Meals: per-person (LLM price_range × group_size).
#   - Subway/bus: per-person (each rider swipes).
#   - Rideshare: per-trip (group shares a car), with a small per-extra-rider
#     surcharge to approximate larger-car fares.
SUBWAY_FARE_USD_PER_PERSON = 2.90
BUS_FARE_USD_PER_PERSON = 2.90
RIDESHARE_BASE_USD = 12.0
RIDESHARE_PER_KM_USD = 3.0
RIDESHARE_SURCHARGE_PER_EXTRA_RIDER = 1.5


def _aggregate_costs_and_walking(day_plan: DayPlan, preferences) -> None:
    group_size = max(1, preferences.group_size)
    day_plan.group_size = group_size

    admission_total = 0.0
    meal_total = 0.0
    transit_total = 0.0
    walking_km = 0.0

    for stop in day_plan.stops:
        if stop.is_meal_stop:
            stop.estimated_cost_usd = stop.estimated_cost_usd * group_size
            meal_total += stop.estimated_cost_usd
        else:
            per_person = stop.location.estimated_admission_cost_usd or 0.0
            stop.estimated_cost_usd = per_person * group_size
            admission_total += stop.estimated_cost_usd

        leg = stop.transit_to_next
        if leg is None:
            continue
        if leg.mode == TransitMode.SUBWAY:
            transit_total += SUBWAY_FARE_USD_PER_PERSON * group_size
        elif leg.mode == TransitMode.BUS:
            transit_total += BUS_FARE_USD_PER_PERSON * group_size
        elif leg.mode == TransitMode.RIDESHARE:
            # Per-trip; extra riders add a small surcharge (bigger cars, tolls split).
            trip_cost = max(RIDESHARE_BASE_USD, RIDESHARE_PER_KM_USD * leg.distance_km)
            trip_cost += RIDESHARE_SURCHARGE_PER_EXTRA_RIDER * max(0, group_size - 1)
            transit_total += trip_cost
        elif leg.mode == TransitMode.WALK:
            walking_km += leg.distance_km

    day_plan.total_estimated_cost_usd = round(
        admission_total + meal_total + transit_total, 2
    )
    day_plan.total_walking_km = round(walking_km, 2)

    if preferences.accessibility_needs:
        inaccessible = [
            s.location.name for s in day_plan.stops
            if not s.is_meal_stop and s.location.wheelchair_accessible is False
        ]
        if inaccessible:
            day_plan.accessibility_notes = (
                f"Heads up: {', '.join(inaccessible)} may have step-free access limitations."
            )
        else:
            day_plan.accessibility_notes = (
                "All scheduled stops appear to have step-free access."
            )


__all__ = ["run_pipeline"]
