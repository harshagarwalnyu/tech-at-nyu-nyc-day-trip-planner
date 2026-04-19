from __future__ import annotations

from datetime import date

from models import (
    Coordinates,
    DayPlan,
    Location,
    PlanMetadata,
    PlanResponse,
    ScheduleStop,
    TransitLeg,
    TransitMode,
    UserPreferences,
    WeatherCondition,
    WeatherInfo,
)
from output_generators import generate_markdown, render_pdf_html
from pipeline import _resolve_day_date


def _sample_plan() -> PlanResponse:
    stop_one = ScheduleStop(
        order=1,
        location=Location(
            name="Battery Park",
            address="Battery Park, New York, NY",
            coordinates=Coordinates(lat=40.7029, lng=-74.0154),
        ),
        arrival_time="09:00",
        departure_time="10:00",
        duration_minutes=60,
        transit_to_next=TransitLeg(
            origin="Battery Park",
            destination="Wall Street",
            mode=TransitMode.SUBWAY,
            duration_minutes=11,
            distance_km=1.3,
            is_estimated=False,
        ),
        description="Harbor views and space to start the day.",
    )
    stop_two = ScheduleStop(
        order=2,
        location=Location(
            name="Wall Street",
            address="Wall Street, New York, NY",
            coordinates=Coordinates(lat=40.7061, lng=-74.0089),
        ),
        arrival_time="10:11",
        departure_time="10:56",
        duration_minutes=45,
        description="Historic financial district landmarks.",
    )

    day = DayPlan(
        day_number=1,
        date=date(2026, 4, 19),
        title="Lower Manhattan Highlights",
        summary="A compact route through classic downtown landmarks.",
        stops=[stop_one, stop_two],
        total_transit_minutes=11,
        total_visit_minutes=105,
        start_time="09:00",
        end_time="18:00",
        weather=WeatherInfo(
            condition=WeatherCondition.CLEAR,
            temperature_f=67.0,
            description="clear skies",
        ),
    )
    return PlanResponse(
        days=[day],
        metadata=PlanMetadata(
            total_locations_input=2,
            total_locations_scheduled=2,
            total_locations_triaged=0,
            llm_model_used="none",
            transit_data_source="haversine_estimate",
            generation_time_seconds=1.23,
        ),
    )


def test_render_pdf_html_contains_date_weather_and_transit_text() -> None:
    html = render_pdf_html(_sample_plan())
    assert "DATE:" in html
    assert "Sunday, April 19, 2026" in html
    assert "Current NYC weather: 67" in html
    assert "Travel to next stop: SUBWAY" in html
    assert "about 11 min" in html


def test_generate_markdown_includes_date_and_weather_label() -> None:
    markdown = generate_markdown(_sample_plan())
    assert "**Date:** Sunday, April 19, 2026" in markdown
    assert "Current NYC weather" in markdown


def test_resolve_day_date_defaults_and_increments() -> None:
    assert _resolve_day_date(UserPreferences(trip_date=date(2026, 4, 19)), 2) == date(2026, 4, 20)
