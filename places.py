"""
Places service: retrieves hours, categories, ratings, and enrichment metadata
for locations.

Resolution order (works for ANY NYC location — no hardcoded venue list):
  1. In-memory session cache
  2. Google Places API (when place_id is known and GOOGLE_MAPS_API_KEY set)
  3. LLM enrichment (batched upstream — see llm.py::enrich_locations)
  4. Safe default with minimal metadata

The old NYC_PLACES_DATA hardcoded dict was deleted: it silently broke for the
21st location and gave the demo a false sense of coverage.
"""
from __future__ import annotations

import logging
from datetime import time

import httpx

from llm import llm_service
from models import LocationCategory, OperatingHours, settings

logger = logging.getLogger(__name__)


class PlacesService:
    """Retrieves operating hours, ratings, and metadata for ANY location."""

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._cache: dict[str, dict] = {}

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=10.0)
        return self._client

    def seed_cache(self, entries: list[tuple[str, dict]]) -> None:
        """Pre-populate the cache with batch-enriched entries so individual
        get_place_details calls short-circuit. Used by pipeline.py after it
        calls llm_service.enrich_locations."""
        for name, entry in entries:
            self._cache[name.lower().strip()] = entry

    async def get_place_details(
        self,
        location_name: str,
        place_id: str | None = None,
        address: str = "",
    ) -> dict:
        cache_key = location_name.lower().strip()
        if cache_key in self._cache:
            return self._cache[cache_key]

        if settings.has_google_maps and place_id:
            try:
                result = await self._fetch_google_places(place_id)
                if result:
                    self._cache[cache_key] = result
                    return result
            except Exception as e:
                logger.warning(f"Google Places API failed for '{location_name}': {e}")

        # Per-location LLM fallback (when batch enrichment missed this one).
        if settings.has_llm:
            try:
                result = await self._llm_enrich_single(location_name, address)
                if result:
                    self._cache[cache_key] = result
                    return result
            except Exception as e:
                logger.warning(f"LLM enrichment failed for '{location_name}': {e}")

        # Absolute last resort — never breaks the pipeline, but flagged as default.
        result = _safe_default()
        self._cache[cache_key] = result
        return result

    async def _llm_enrich_single(self, location_name: str, address: str) -> dict | None:
        enriched_list = await llm_service.enrich_locations(
            [{"name": location_name, "address": address}]
        )
        if not enriched_list or not enriched_list[0]:
            return None
        return _llm_to_places(enriched_list[0])

    async def _fetch_google_places(self, place_id: str) -> dict | None:
        client = await self._get_client()
        headers = {
            "X-Goog-Api-Key": settings.google_maps_api_key,
            "X-Goog-FieldMask": (
                "displayName,currentOpeningHours,rating,types,editorialSummary,photos"
            ),
        }
        resp = await client.get(
            f"https://places.googleapis.com/v1/places/{place_id}", headers=headers
        )
        resp.raise_for_status()
        data = resp.json()

        hours: dict[str, OperatingHours] = {}
        if "currentOpeningHours" in data:
            day_names = ["sunday", "monday", "tuesday", "wednesday",
                         "thursday", "friday", "saturday"]
            for period in data["currentOpeningHours"].get("periods", []):
                if "open" in period and "close" in period:
                    day_idx = period["open"].get("day", 0)
                    day_name = day_names[day_idx]
                    hours[day_name] = OperatingHours(
                        open_time=time(period["open"].get("hour", 9),
                                       period["open"].get("minute", 0)),
                        close_time=time(period["close"].get("hour", 17),
                                        period["close"].get("minute", 0)),
                    )
            # Google lists only open days, so an absent weekday is a closed one.
            if hours:
                for day_name in day_names:
                    hours.setdefault(day_name, OperatingHours(is_closed=True))

        types = data.get("types", [])
        category = _classify_place_type(types)
        outdoor_types = {"park", "natural_feature", "beach", "amusement_park"}
        is_outdoor = bool(set(types) & outdoor_types)

        return {
            "category": category,
            "is_outdoor": is_outdoor,
            "hours": hours if hours else {"default": OperatingHours()},
            "rating": data.get("rating"),
            "description": data.get("editorialSummary", {}).get("text", ""),
            "typical_visit_duration_minutes": _estimate_visit_duration(category),
            "estimated_admission_cost_usd": 0.0,
            "photo_highlight": "",
            "wheelchair_accessible": None,
            "rainy_day_friendly": not is_outdoor,
            "source": "google_places",
        }

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()


# ─── Helpers ────────────────────────────────────────────────────────────────


def _safe_default() -> dict:
    return {
        "category": LocationCategory.OTHER,
        "is_outdoor": False,
        "hours": {"default": OperatingHours()},
        "rating": None,
        "description": "",
        "typical_visit_duration_minutes": 60,
        "estimated_admission_cost_usd": 0.0,
        "photo_highlight": "",
        "wheelchair_accessible": None,
        "rainy_day_friendly": False,
        "source": "default",
    }


def _classify_place_type(types: list[str]) -> LocationCategory:
    type_map = {
        "museum": LocationCategory.MUSEUM,
        "park": LocationCategory.PARK,
        "tourist_attraction": LocationCategory.LANDMARK,
        "restaurant": LocationCategory.FOOD,
        "shopping_mall": LocationCategory.SHOPPING,
        "amusement_park": LocationCategory.ENTERTAINMENT,
        "neighborhood": LocationCategory.NEIGHBORHOOD,
        "beach": LocationCategory.BEACH,
    }
    for t in types:
        if t in type_map:
            return type_map[t]
    return LocationCategory.OTHER


def _estimate_visit_duration(category: LocationCategory) -> int:
    durations = {
        LocationCategory.MUSEUM: 120,
        LocationCategory.PARK: 60,
        LocationCategory.LANDMARK: 45,
        LocationCategory.FOOD: 60,
        LocationCategory.SHOPPING: 60,
        LocationCategory.ENTERTAINMENT: 120,
        LocationCategory.NEIGHBORHOOD: 75,
        LocationCategory.BEACH: 90,
        LocationCategory.MARKET: 75,
        LocationCategory.OTHER: 60,
    }
    return durations.get(category, 60)


def _parse_llm_hours(hours_dict: dict) -> dict[str, OperatingHours]:
    """Parse 'HH:MM-HH:MM' or 'closed' per-weekday into OperatingHours."""
    parsed: dict[str, OperatingHours] = {}
    for day, spec in (hours_dict or {}).items():
        if not isinstance(spec, str):
            continue
        spec_lower = spec.strip().lower()
        if spec_lower == "closed":
            parsed[day] = OperatingHours(is_closed=True)
            continue
        try:
            open_s, close_s = spec_lower.split("-")
            oh, om = [int(x) for x in open_s.strip().split(":")]
            ch, cm = [int(x) for x in close_s.strip().split(":")]
            if ch >= 24:
                ch, cm = 23, 59
            parsed[day] = OperatingHours(
                open_time=time(oh, om),
                close_time=time(ch, cm),
            )
        except (ValueError, IndexError):
            continue
    return parsed


def _llm_to_places(enriched: dict) -> dict:
    """Adapt an LLM enrichment dict to the PlacesService result shape."""
    hours = _parse_llm_hours(enriched.get("operating_hours", {}))
    cat_str = enriched.get("category", "other")
    try:
        category = LocationCategory(cat_str)
    except ValueError:
        category = LocationCategory.OTHER
    duration = int(enriched.get("typical_visit_duration_minutes", 60))
    duration = max(20, min(240, duration))
    return {
        "category": category,
        "is_outdoor": bool(enriched.get("is_outdoor", False)),
        "hours": hours if hours else {"default": OperatingHours()},
        "rating": enriched.get("rating_estimate"),
        "description": enriched.get("description", ""),
        "typical_visit_duration_minutes": duration,
        "estimated_admission_cost_usd": float(enriched.get("estimated_admission_cost_usd", 0.0)),
        "photo_highlight": enriched.get("photo_highlight", ""),
        "wheelchair_accessible": enriched.get("wheelchair_accessible"),
        "rainy_day_friendly": bool(enriched.get("rainy_day_friendly", False)),
        "energy_level": enriched.get("energy_level", "medium"),
        "group_note": enriched.get("group_note", ""),
        "source": "llm_enrichment",
    }


places_service = PlacesService()
