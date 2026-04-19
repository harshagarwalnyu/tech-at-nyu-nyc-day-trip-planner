"""
All data models and configuration for the NYC Day Trip Planner.
Uses pydantic for type safety and pydantic-settings for .env config.
"""

from __future__ import annotations

from datetime import date as date_cls, time
from enum import Enum
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


# ─── Configuration ────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parent

class Settings(BaseSettings):
    """All application settings, loaded from .env file or environment."""
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openrouter_api_key: str = ""
    google_maps_api_key: str = ""
    openweather_api_key: str = ""

    llm_primary_model: str = "anthropic/claude-sonnet-4"
    llm_fallback_model: str = "meta-llama/llama-3.3-70b-instruct:free"

    default_start_time: str = "09:00"
    default_end_time: str = "21:00"
    default_pace: Literal["relaxed", "moderate", "fast"] = "moderate"
    max_locations_per_day: int = 8

    @property
    def samples_dir(self) -> Path:
        return PROJECT_ROOT / "email_ready_samples"

    @property
    def output_dir(self) -> Path:
        return PROJECT_ROOT / "out"

    @property
    def has_google_maps(self) -> bool:
        return bool(self.google_maps_api_key)

    @property
    def has_weather(self) -> bool:
        return bool(self.openweather_api_key)

    @property
    def has_llm(self) -> bool:
        return bool(self.openrouter_api_key)

settings = Settings()


# ─── Enums ────────────────────────────────────────────────────────────────────

class TransitMode(str, Enum):
    WALK = "walk"
    SUBWAY = "subway"
    RIDESHARE = "rideshare"
    BUS = "bus"

class Pace(str, Enum):
    RELAXED = "relaxed"
    MODERATE = "moderate"
    FAST = "fast"

class Borough(str, Enum):
    MANHATTAN = "Manhattan"
    BROOKLYN = "Brooklyn"
    QUEENS = "Queens"
    BRONX = "Bronx"
    STATEN_ISLAND = "Staten Island"

class LocationCategory(str, Enum):
    MUSEUM = "museum"
    PARK = "park"
    LANDMARK = "landmark"
    FOOD = "food"
    SHOPPING = "shopping"
    ENTERTAINMENT = "entertainment"
    NEIGHBORHOOD = "neighborhood"
    BEACH = "beach"
    MARKET = "market"
    OTHER = "other"

class WeatherCondition(str, Enum):
    CLEAR = "clear"
    CLOUDY = "cloudy"
    RAIN = "rain"
    SNOW = "snow"
    EXTREME = "extreme"

class TriageCriteria(str, Enum):
    GEOGRAPHIC = "geographic"
    POPULARITY = "popularity"
    USER_PREFERENCE = "user_preference"
    LLM_REASONING = "llm_reasoning"


# ─── Core Location Models ────────────────────────────────────────────────────

class Coordinates(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)

class OperatingHours(BaseModel):
    open_time: time = Field(default=time(9, 0))
    close_time: time = Field(default=time(21, 0))
    is_closed: bool = False

class Location(BaseModel):
    name: str
    address: str = ""
    coordinates: Optional[Coordinates] = None
    borough: Optional[Borough] = None
    category: Optional[LocationCategory] = None
    operating_hours: Optional[dict[str, OperatingHours]] = None
    rating: Optional[float] = Field(None, ge=0, le=5)
    description: str = ""
    place_id: Optional[str] = None
    is_outdoor: bool = False
    typical_visit_duration_minutes: int = 60
    photo_url: Optional[str] = None
    # Cost + photo + accessibility enrichment (filled by LLM or Places API)
    estimated_admission_cost_usd: float = 0.0
    photo_highlight: str = ""
    wheelchair_accessible: Optional[bool] = None
    rainy_day_friendly: bool = False
    enrichment_source: str = "default"
    # Energy curve scheduling: high=morning, medium=midday, low=afternoon/evening
    energy_level: Literal["high", "medium", "low"] = "medium"
    # Practical note for groups (e.g. "advance tickets required for 10+")
    group_note: str = ""


# ─── Transit Models ─────────────────────────────────────────────────────────

class TransitLeg(BaseModel):
    origin: str
    destination: str
    mode: TransitMode
    duration_minutes: int
    distance_km: float
    instructions: str = ""
    is_estimated: bool = False

class TransitMatrix(BaseModel):
    locations: list[str]
    matrix: list[list[Optional[TransitLeg]]]


# ─── Schedule Models ─────────────────────────────────────────────────────────

class ScheduleStop(BaseModel):
    order: int
    location: Location
    arrival_time: str
    departure_time: str
    duration_minutes: int
    transit_to_next: Optional[TransitLeg] = None
    description: str = ""
    is_meal_stop: bool = False
    meal_type: Optional[str] = None
    skipped: bool = False
    estimated_cost_usd: float = 0.0

class TriagedLocation(BaseModel):
    location: Location
    reason: str
    criteria: TriageCriteria
    suggested_day: Optional[int] = None

class WeatherInfo(BaseModel):
    condition: WeatherCondition
    temperature_f: float
    description: str = ""
    icon: str = ""
    humidity: Optional[int] = None
    wind_speed_mph: Optional[float] = None

class DayPlan(BaseModel):
    day_number: int = 1
    date: Optional[date_cls] = None
    title: str = ""
    summary: str = ""
    stops: list[ScheduleStop] = Field(default_factory=list)
    total_transit_minutes: int = 0
    total_visit_minutes: int = 0
    start_time: str = "09:00"
    end_time: str = "21:00"
    weather: Optional[WeatherInfo] = None
    triaged_locations: list[TriagedLocation] = Field(default_factory=list)
    # Aggregates
    total_estimated_cost_usd: float = 0.0
    total_walking_km: float = 0.0
    accessibility_notes: str = ""
    group_size: int = 1


# ─── User Preferences ───────────────────────────────────────────────────────

class TransitThresholds(BaseModel):
    walk_max_miles: float = 0.5
    subway_max_miles: float = 8.0

class MealPreferences(BaseModel):
    include_meals: bool = True
    breakfast: bool = True
    lunch: bool = True
    dinner: bool = False
    cuisine_preferences: list[str] = Field(default_factory=list)
    dietary_restrictions: list[str] = Field(default_factory=list)
    budget: Optional[str] = None

class UserPreferences(BaseModel):
    start_time: str = "09:00"
    end_time: str = "21:00"
    pace: Pace = Pace.MODERATE
    starting_location: Optional[str] = None
    starting_coordinates: Optional[Coordinates] = None
    interests: list[str] = Field(default_factory=list)
    transit_thresholds: TransitThresholds = Field(default_factory=TransitThresholds)
    meal_preferences: MealPreferences = Field(default_factory=MealPreferences)
    trip_date: Optional[date_cls] = None
    multi_day: bool = False
    num_days: int = 1
    group_size: int = 1
    group_notes: str = ""
    accessibility_needs: bool = False
    # Budget cap: per-person admission+transit budget. Expensive locations are
    # triaged with a "over budget" reason until the total fits.
    budget_per_person_usd: Optional[float] = None
    # Must-see: these location names are never triaged regardless of time/budget.
    must_see_locations: list[str] = Field(default_factory=list)
    # Club name surfaces in the narrative prompt and PDF header.
    club_name: str = ""


# ─── API Request/Response Models ─────────────────────────────────────────────

class PlanRequest(BaseModel):
    locations: list[str]
    preferences: UserPreferences = Field(default_factory=UserPreferences)

class PlanMetadata(BaseModel):
    total_locations_input: int
    total_locations_scheduled: int
    total_locations_triaged: int
    llm_model_used: str = ""
    transit_data_source: str = ""
    generation_time_seconds: float = 0.0

class PlanResponse(BaseModel):
    days: list[DayPlan]
    metadata: PlanMetadata

DayPlan.model_rebuild()
