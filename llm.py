"""
LLM service via OpenRouter, using `instructor` for structured Pydantic output
and `diskcache` for persistent response caching.

Why instructor:
- Replaces a hand-rolled JSON-retry-on-validation-error loop. Instructor wraps
  the OpenAI-compatible client and validates responses against Pydantic models
  automatically, with built-in retries.

Why diskcache:
- Identical prompts to the same model return identical enrichments. Caching
  them on disk (SQLite-backed) makes iterative development free — regen a plan
  without re-hitting OpenRouter. Set DISABLE_LLM_CACHE=1 to bypass.

Why OpenRouter via the OpenAI client:
- OpenRouter is OpenAI-compatible; we just override base_url. This lets
  instructor work unchanged (it targets the OpenAI SDK).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Any, Literal, Optional, Type, TypeVar

import diskcache
import instructor
from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from models import PROJECT_ROOT, settings

logger = logging.getLogger(__name__)

OPENROUTER_BASE = "https://openrouter.ai/api/v1"

_CACHE_DIR = PROJECT_ROOT / ".llm_cache"
_cache = diskcache.Cache(str(_CACHE_DIR))


def _cache_disabled() -> bool:
    return bool(os.environ.get("DISABLE_LLM_CACHE"))


def _cache_key(model: str, messages: list[dict], response_model_name: str) -> str:
    payload = json.dumps(
        {"model": model, "messages": messages, "schema": response_model_name},
        sort_keys=True, default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ─── Pydantic response models (replace inline JSON schemas) ──────────────────


class StopDescription(BaseModel):
    name: str
    description: str = Field(
        description="2-3 vivid sentences mentioning actual features, not generic praise"
    )
    insider_tip: str = Field(description="One specific, actionable tip for visitors")


class DayNarrative(BaseModel):
    day_summary: str = Field(description="A 2-3 sentence engaging summary of the day")
    stop_descriptions: list[StopDescription]


class MealSuggestion(BaseModel):
    meal_type: Literal["breakfast", "lunch", "dinner", "snack"]
    name: str
    address: str
    description: str
    price_range: str = Field(description="One of $, $$, $$$, $$$$")
    cuisine: str
    why: str = Field(description="Why this place near the route")
    insider_tip: str


class MealSuggestions(BaseModel):
    meals: list[MealSuggestion]


OperatingHoursDict = dict[
    Literal["monday", "tuesday", "wednesday", "thursday",
            "friday", "saturday", "sunday"],
    str,
]


class EnrichedLocation(BaseModel):
    name: str
    category: Literal[
        "museum", "park", "landmark", "food", "shopping",
        "entertainment", "neighborhood", "beach", "market", "other",
    ]
    is_outdoor: bool
    rainy_day_friendly: bool
    wheelchair_accessible: bool
    typical_visit_duration_minutes: int = Field(ge=20, le=240)
    rating_estimate: float = Field(ge=0, le=5)
    description: str
    estimated_admission_cost_usd: float = Field(ge=0)
    photo_highlight: str
    operating_hours: OperatingHoursDict
    # Energy curve: high = best in morning (parks, active spots),
    # medium = midday (museums, galleries), low = afternoon/evening (markets, waterfronts).
    energy_level: Literal["high", "medium", "low"] = "medium"
    # Group suitability note for club outings (e.g. "no advance booking for 10+")
    group_note: str = ""


class LocationBatchEnrichment(BaseModel):
    locations: list[EnrichedLocation]


class MultiDayGroup(BaseModel):
    day: int
    locations: list[str]
    theme: str


class TriageResult(BaseModel):
    selected: list[str]
    reasoning: str
    multi_day: list[MultiDayGroup]


T = TypeVar("T", bound=BaseModel)


# ─── Service ──────────────────────────────────────────────────────────────────


class LLMService:
    """Handles all LLM interactions via OpenRouter + instructor."""

    def __init__(self) -> None:
        self._client: Optional[Any] = None  # instructor-wrapped AsyncOpenAI

    def _get_client(self) -> Any:
        if self._client is None:
            base = AsyncOpenAI(
                base_url=OPENROUTER_BASE,
                api_key=settings.openrouter_api_key or "no-key",
                default_headers={
                    "HTTP-Referer": "https://github.com/tech-at-nyu/day-planner",
                    "X-Title": "NYC Day Trip Planner",
                },
            )
            # JSON mode works across Claude, GPT, Llama on OpenRouter.
            self._client = instructor.from_openai(base, mode=instructor.Mode.JSON)
        return self._client

    async def _structured(
        self,
        messages: list[dict],
        response_model: Type[T],
        model: Optional[str] = None,
        max_retries: int = 2,
    ) -> Optional[T]:
        """Call the LLM and return a validated Pydantic model (or None on total failure)."""
        if not settings.has_llm:
            logger.warning("No OpenRouter API key — returning None for LLM call")
            return None

        target_model = model or settings.llm_primary_model
        key = _cache_key(target_model, messages, response_model.__name__)

        if not _cache_disabled() and key in _cache:
            cached = _cache[key]
            try:
                return response_model.model_validate(cached)
            except Exception:
                # Cache drift on schema change — fall through to re-fetch.
                del _cache[key]

        client = self._get_client()
        for attempt in range(2):  # primary + fallback model
            try:
                result: T = await client.chat.completions.create(
                    model=target_model,
                    messages=messages,
                    response_model=response_model,
                    max_retries=max_retries,
                    temperature=0.7,
                    max_tokens=4096,
                )
                if not _cache_disabled():
                    _cache[key] = result.model_dump()
                return result
            except Exception as e:
                if attempt == 0 and target_model != settings.llm_fallback_model:
                    logger.warning(
                        f"LLM primary model failed ({type(e).__name__}: {e}); "
                        f"trying fallback {settings.llm_fallback_model}"
                    )
                    target_model = settings.llm_fallback_model
                    continue
                logger.error(f"LLM call failed on both models: {e}")
                return None
        return None

    async def generate_day_narrative(
        self,
        stops: list[dict],
        title: str,
        triaged: list[dict] | None = None,
        group_size: int = 1,
        club_name: str = "",
    ) -> dict:
        stops_text = "\n".join(
            f"{i+1}. {s['name']} ({s.get('arrival', 'TBD')} - {s.get('departure', 'TBD')})"
            for i, s in enumerate(stops)
        )
        group_context = (
            f"This is a group outing for {club_name or 'a student club'} "
            f"with {group_size} people. " if group_size > 1 else ""
        )
        prompt = f"""You are a witty, knowledgeable NYC local writing a day trip guide.
Write engaging descriptions for each stop in this NYC day trip itinerary.

{group_context}Title: {title}

Stops:
{stops_text}

Style guidelines:
- Write like a knowledgeable NYC friend, not a tour brochure
- Be specific: mention actual features, not generic praise
- Include one actionable insider tip per stop (especially useful for groups)
- Keep each description to 2-3 sentences
- The day summary should make a group excited to follow this plan
- If this is a group outing, mention anything specifically useful for groups
  (e.g. "great for large groups", "grab tickets in advance")"""

        result = await self._structured(
            messages=[{"role": "user", "content": prompt}],
            response_model=DayNarrative,
        )
        return result.model_dump() if result else {}

    async def suggest_meals(
        self,
        stops: list[dict],
        preferences: dict,
        exclude_names: list[str] | None = None,
    ) -> list[dict]:
        areas = [s.get("name", "") for s in stops]
        cuisine_prefs = preferences.get("cuisine_preferences", [])
        dietary = preferences.get("dietary_restrictions", [])
        budget = preferences.get("budget", "$$")
        group_size = preferences.get("group_size", 1)

        exclusions = ""
        if exclude_names:
            exclusions = (
                f"\nDo NOT suggest any of these itinerary locations as a restaurant: "
                f"{', '.join(exclude_names)}"
            )
        dietary_line = (
            f"\nDietary restrictions (MUST accommodate all of these): "
            f"{', '.join(dietary)}" if dietary else ""
        )
        group_line = (
            f"\nThis is a group of {group_size} people — suggest places that can "
            f"accommodate a group of this size without advance reservations if possible."
            if group_size > 4 else ""
        )
        prompt = f"""You are a NYC food expert. Suggest real restaurants for meals during this day trip.

Itinerary stops (in order): {', '.join(areas)}

Requirements:
- Suggest restaurants that are actually near or between the listed stops
- Budget level: {budget}
- Cuisine preferences: {', '.join(cuisine_prefs) if cuisine_prefs else 'open to anything'}
- Only suggest real, currently-operating restaurants in NYC
- Include the actual street address
- For each restaurant, include an insider_tip: a specific, actionable tip{dietary_line}{group_line}{exclusions}

Suggest 1-3 meals depending on the itinerary timing."""

        result = await self._structured(
            messages=[{"role": "user", "content": prompt}],
            response_model=MealSuggestions,
        )
        return [m.model_dump() for m in result.meals] if result else []

    async def enrich_locations(self, queries: list[dict]) -> list[dict]:
        """Batch-enrich many locations in a single LLM round-trip.

        Returns a list aligned to the input order; missing items are empty dicts.
        """
        if not queries:
            return []

        locations_list = "\n".join(
            f"- {q['name']}" + (f" ({q['address']})" if q.get("address") else "")
            for q in queries
        )
        prompt = f"""You are an NYC tourism knowledge oracle. Return accurate, structured
facts about each listed location. Use your best knowledge of each specific place
(not generic category defaults). Works for ANY NYC location, not just famous ones.

Locations to enrich (return one object per input, in the SAME order):
{locations_list}

Per-location rules:
- Match each output's "name" field to the input name exactly.
- operating_hours: use actual posted hours if known. Format "HH:MM-HH:MM" (24h)
  or "closed". For 24/7 places, use "00:00-23:59".
- estimated_admission_cost_usd: adult ticket price. Parks/public landmarks = 0.
- typical_visit_duration_minutes: realistic average (museums 90-180, landmarks
  30-60, parks 45-90). Clamp to 20-240.
- photo_highlight: one specific spot (e.g. "The Great Hall staircase"), not generic.
- description: single sentence; concrete, not marketing fluff.
- energy_level: "high" for active/outdoor stops best visited in the morning
  (parks, boardwalks, markets), "medium" for cerebral stops best midday
  (museums, galleries, historic sites), "low" for relaxed spots good late
  afternoon/evening (waterfronts, neighborhoods, food halls).
- group_note: any practical note relevant to groups of 8-20 people (e.g.
  "advance group tickets required", "no large bag storage", "great for groups",
  "can get crowded — arrive early"). Empty string if nothing notable."""

        result = await self._structured(
            messages=[{"role": "user", "content": prompt}],
            response_model=LocationBatchEnrichment,
        )
        if not result:
            return [{} for _ in queries]

        by_name = {loc.name.strip().lower(): loc.model_dump() for loc in result.locations}
        aligned: list[dict] = []
        for q in queries:
            key = q["name"].strip().lower()
            match = by_name.get(key)
            if match is None:
                for k, v in by_name.items():
                    if k in key or key in k:
                        match = v
                        break
            aligned.append(match or {})
        return aligned

    async def triage_locations(
        self,
        all_locations: list[dict],
        max_per_day: int,
        user_interests: list[str],
    ) -> dict:
        locations_text = "\n".join(
            f"- {loc['name']} ({loc.get('category', 'unknown')}, {loc.get('borough', 'unknown')})"
            for loc in all_locations
        )
        prompt = f"""You are planning NYC day trips. There are too many locations for one day.

Available locations:
{locations_text}

Constraints:
- Maximum {max_per_day} locations per day
- User interests: {', '.join(user_interests) if user_interests else 'general sightseeing'}

Select the best subset for day 1 based on:
1. Geographic proximity (minimize transit time)
2. Thematic coherence (group similar activities)
3. User interests
4. Popularity/rating

Also suggest how to split into multiple days if appropriate."""

        result = await self._structured(
            messages=[{"role": "user", "content": prompt}],
            response_model=TriageResult,
        )
        return result.model_dump() if result else {}

    async def close(self) -> None:
        # AsyncOpenAI cleans up on process exit; nothing to do here.
        pass


llm_service = LLMService()
