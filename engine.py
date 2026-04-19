from __future__ import annotations
from collections import defaultdict
from datetime import datetime, timedelta, time
from datetime import time
from datetime import time, datetime, timedelta
from models import *
from ortools.constraint_solver import pywrapcp
from ortools.constraint_solver import routing_enums_pb2
from pydantic import BaseModel
from typing import Any, Optional
from typing import Any, Optional, Dict, List, Tuple
from typing import Optional
import asyncio
import httpx
import json
import logging
import math
import itertools
import time as time_module

"""
Geocoding service: resolves location names to coordinates and addresses.
Primary: Google Maps Geocoding API
Fallback: Hardcoded NYC landmarks (for demo reliability)
"""





logger = logging.getLogger(__name__)

# ─── Hardcoded NYC landmarks for fallback ─────────────────────────────────────
# These ensure the demo works even without a Google Maps API key.
NYC_LANDMARKS: dict[str, dict] = {
    "wall street": {
        "lat": 40.7068, "lng": -74.0090,
        "address": "Wall Street, New York, NY 10005",
        "borough": Borough.MANHATTAN,
    },
    "battery park": {
        "lat": 40.7033, "lng": -74.0170,
        "address": "Battery Park, New York, NY 10004",
        "borough": Borough.MANHATTAN,
    },
    "south street seaport": {
        "lat": 40.7063, "lng": -74.0032,
        "address": "12 Fulton St, New York, NY 10038",
        "borough": Borough.MANHATTAN,
    },
    "times square": {
        "lat": 40.7580, "lng": -73.9855,
        "address": "Times Square, Manhattan, NY 10036",
        "borough": Borough.MANHATTAN,
    },
    "bryant park": {
        "lat": 40.7536, "lng": -73.9832,
        "address": "Bryant Park, New York, NY 10018",
        "borough": Borough.MANHATTAN,
    },
    "grand central terminal": {
        "lat": 40.7527, "lng": -73.9772,
        "address": "89 E 42nd St, New York, NY 10017",
        "borough": Borough.MANHATTAN,
    },
    "rockefeller center": {
        "lat": 40.7587, "lng": -73.9787,
        "address": "45 Rockefeller Plaza, New York, NY 10111",
        "borough": Borough.MANHATTAN,
    },
    "koreatown": {
        "lat": 40.7479, "lng": -73.9877,
        "address": "W 32nd St, New York, NY 10001",
        "borough": Borough.MANHATTAN,
    },
    "museum of modern art (moma)": {
        "lat": 40.7614, "lng": -73.9776,
        "address": "11 W 53rd St, New York, NY 10019",
        "borough": Borough.MANHATTAN,
    },
    "moma": {
        "lat": 40.7614, "lng": -73.9776,
        "address": "11 W 53rd St, New York, NY 10019",
        "borough": Borough.MANHATTAN,
    },
    "the metropolitan museum of art": {
        "lat": 40.7794, "lng": -73.9632,
        "address": "1000 5th Ave, New York, NY 10028",
        "borough": Borough.MANHATTAN,
    },
    "neue galerie new york": {
        "lat": 40.7813, "lng": -73.9604,
        "address": "1048 5th Ave, New York, NY 10028",
        "borough": Borough.MANHATTAN,
    },
    "the frick collection": {
        "lat": 40.7710, "lng": -73.9673,
        "address": "1 E 70th St, New York, NY 10021",
        "borough": Borough.MANHATTAN,
    },
    "cooper hewitt smithsonian design museum": {
        "lat": 40.7842, "lng": -73.9578,
        "address": "2 E 91st St, New York, NY 10128",
        "borough": Borough.MANHATTAN,
    },
    "the morgan library & museum": {
        "lat": 40.7491, "lng": -73.9813,
        "address": "225 Madison Ave, New York, NY 10016",
        "borough": Borough.MANHATTAN,
    },
    "whitney museum of american art": {
        "lat": 40.7396, "lng": -74.0089,
        "address": "99 Gansevoort St, New York, NY 10014",
        "borough": Borough.MANHATTAN,
    },
    "coney island boardwalk": {
        "lat": 40.5742, "lng": -73.9712,
        "address": "Riegelmann Boardwalk, Brooklyn, NY 11224",
        "borough": Borough.BROOKLYN,
    },
    "brighton beach": {
        "lat": 40.5776, "lng": -73.9597,
        "address": "Brighton Beach, Brooklyn, NY 11235",
        "borough": Borough.BROOKLYN,
    },
    "prospect park": {
        "lat": 40.6602, "lng": -73.9690,
        "address": "Prospect Park, Brooklyn, NY 11225",
        "borough": Borough.BROOKLYN,
    },
    "dumbo": {
        "lat": 40.7033, "lng": -73.9883,
        "address": "DUMBO, Brooklyn, NY 11201",
        "borough": Borough.BROOKLYN,
    },
    "smorgasburg williamsburg": {
        "lat": 40.7218, "lng": -73.9619,
        "address": "90 Kent Ave, Brooklyn, NY 11249",
        "borough": Borough.BROOKLYN,
    },
}


class GeocodingService:
    """Resolves location names to coordinates and addresses."""

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None
        self._cache: dict[str, dict] = {}

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=10.0)
        return self._client

    async def geocode(self, location_name: str) -> dict:
        """
        Geocode a location name to coordinates and address.

        Returns dict with keys: lat, lng, address, borough, place_id
        Falls back to hardcoded data if Google Maps API is unavailable.
        """
        # Check cache first
        cache_key = location_name.lower().strip()
        if cache_key in self._cache:
            logger.debug(f"Cache hit for '{location_name}'")
            return self._cache[cache_key]

        # Try Google Maps API first
        if settings.has_google_maps:
            try:
                result = await self._geocode_google(location_name)
                if result:
                    self._cache[cache_key] = result
                    return result
            except Exception as e:
                logger.warning(f"Google Maps geocoding failed for '{location_name}': {e}")

        # Fallback to hardcoded landmarks
        result = self._geocode_hardcoded(location_name)
        if result:
            self._cache[cache_key] = result
            return result

        # Last resort: return empty result (pipeline will handle this)
        logger.error(f"Could not geocode '{location_name}' — no API key and not in hardcoded list")
        return {
            "lat": 40.7128,  # Default to NYC center
            "lng": -74.0060,
            "address": f"{location_name}, New York, NY",
            "borough": None,
            "place_id": None,
            "source": "default",
        }

    async def _geocode_google(self, location_name: str) -> Optional[dict]:
        """Geocode using Google Maps Geocoding API."""
        client = await self._get_client()
        # Bias results towards NYC
        query = f"{location_name}, New York City, NY"
        params = {
            "address": query,
            "key": settings.google_maps_api_key,
            "bounds": "40.4774|-74.2591|40.9176|-73.7004",  # NYC bounding box
        }

        resp = await client.get(
            "https://maps.googleapis.com/maps/api/geocode/json",
            params=params,
        )
        resp.raise_for_status()
        data = resp.json()

        if data.get("status") != "OK" or not data.get("results"):
            logger.warning(f"Google geocoding returned status={data.get('status')} for '{location_name}'")
            return None

        result = data["results"][0]
        geo = result["geometry"]["location"]

        # Determine borough from address components
        borough = None
        for component in result.get("address_components", []):
            if "sublocality_level_1" in component.get("types", []):
                borough_name = component["long_name"]
                try:
                    borough = Borough(borough_name)
                except ValueError:
                    pass

        return {
            "lat": geo["lat"],
            "lng": geo["lng"],
            "address": result.get("formatted_address", ""),
            "borough": borough,
            "place_id": result.get("place_id"),
            "source": "google_maps",
        }

    def _geocode_hardcoded(self, location_name: str) -> Optional[dict]:
        """Look up location in hardcoded NYC landmarks."""
        key = location_name.lower().strip()

        # Exact match
        if key in NYC_LANDMARKS:
            data = NYC_LANDMARKS[key]
            return {**data, "place_id": None, "source": "hardcoded"}

        # Fuzzy match: check if any landmark name is contained in the query
        for landmark_key, data in NYC_LANDMARKS.items():
            if landmark_key in key or key in landmark_key:
                return {**data, "place_id": None, "source": "hardcoded"}

        return None

    async def close(self) -> None:
        """Clean up HTTP client."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()


# Singleton
geocoding_service = GeocodingService()

"""
Places service: retrieves operating hours, ratings, and metadata for locations.
Primary: Google Places API (New)
Fallback: Hardcoded NYC venue data
"""





logger = logging.getLogger(__name__)

# ─── Hardcoded operating hours and metadata for sample locations ─────────────
# Day keys: "monday" through "sunday"
_DEFAULT_HOURS = {
    "open_time": time(9, 0),
    "close_time": time(17, 0),
}

NYC_PLACES_DATA: dict[str, dict] = {
    "wall street": {
        "category": LocationCategory.LANDMARK,
        "is_outdoor": True,
        "typical_visit_duration_minutes": 45,
        "hours": {"default": OperatingHours(open_time=time(0, 0), close_time=time(23, 59))},
        "description": "The epicenter of American finance, home to the New York Stock Exchange and the iconic Charging Bull sculpture.",
        "rating": 4.3,
    },
    "battery park": {
        "category": LocationCategory.PARK,
        "is_outdoor": True,
        "typical_visit_duration_minutes": 60,
        "hours": {"default": OperatingHours(open_time=time(6, 0), close_time=time(1, 0))},
        "description": "A 25-acre waterfront park at Manhattan's southern tip with stunning views of the Statue of Liberty and New York Harbor.",
        "rating": 4.5,
    },
    "south street seaport": {
        "category": LocationCategory.LANDMARK,
        "is_outdoor": True,
        "typical_visit_duration_minutes": 75,
        "hours": {"default": OperatingHours(open_time=time(10, 0), close_time=time(21, 0))},
        "description": "A historic district and shopping complex on the East River waterfront, blending maritime heritage with modern dining and retail.",
        "rating": 4.2,
    },
    "times square": {
        "category": LocationCategory.LANDMARK,
        "is_outdoor": True,
        "typical_visit_duration_minutes": 45,
        "hours": {"default": OperatingHours(open_time=time(0, 0), close_time=time(23, 59))},
        "description": "The dazzling commercial intersection and entertainment hub known as 'The Crossroads of the World,' famous for its massive LED billboards.",
        "rating": 4.4,
    },
    "bryant park": {
        "category": LocationCategory.PARK,
        "is_outdoor": True,
        "typical_visit_duration_minutes": 45,
        "hours": {"default": OperatingHours(open_time=time(7, 0), close_time=time(23, 0))},
        "description": "A lush 9.6-acre public park behind the New York Public Library, offering free Wi-Fi, seasonal markets, and a reading room.",
        "rating": 4.7,
    },
    "grand central terminal": {
        "category": LocationCategory.LANDMARK,
        "is_outdoor": False,
        "typical_visit_duration_minutes": 45,
        "hours": {"default": OperatingHours(open_time=time(5, 15), close_time=time(2, 0))},
        "description": "A Beaux-Arts masterpiece and one of the world's most iconic train stations, featuring a celestial ceiling mural and a world-class dining concourse.",
        "rating": 4.7,
    },
    "rockefeller center": {
        "category": LocationCategory.LANDMARK,
        "is_outdoor": True,
        "typical_visit_duration_minutes": 60,
        "hours": {"default": OperatingHours(open_time=time(8, 0), close_time=time(0, 0))},
        "description": "A sprawling Art Deco complex spanning 22 acres, home to NBC Studios, Top of the Rock observation deck, and the famous ice-skating rink.",
        "rating": 4.6,
    },
    "koreatown": {
        "category": LocationCategory.NEIGHBORHOOD,
        "is_outdoor": True,
        "typical_visit_duration_minutes": 90,
        "hours": {"default": OperatingHours(open_time=time(10, 0), close_time=time(23, 0))},
        "description": "A vibrant strip along 32nd Street packed with authentic Korean BBQ restaurants, karaoke bars, spas, and specialty shops.",
        "rating": 4.4,
    },
    "museum of modern art (moma)": {
        "category": LocationCategory.MUSEUM,
        "is_outdoor": False,
        "typical_visit_duration_minutes": 150,
        "hours": {
            "default": OperatingHours(open_time=time(10, 30), close_time=time(17, 30)),
            "friday": OperatingHours(open_time=time(10, 30), close_time=time(21, 0)),
            "saturday": OperatingHours(open_time=time(10, 30), close_time=time(19, 0)),
        },
        "description": "One of the world's most influential modern art museums, housing masterpieces by Van Gogh, Picasso, Warhol, and Monet.",
        "rating": 4.6,
    },
    "the metropolitan museum of art": {
        "category": LocationCategory.MUSEUM,
        "is_outdoor": False,
        "typical_visit_duration_minutes": 180,
        "hours": {
            "default": OperatingHours(open_time=time(10, 0), close_time=time(17, 0)),
            "friday": OperatingHours(open_time=time(10, 0), close_time=time(21, 0)),
            "saturday": OperatingHours(open_time=time(10, 0), close_time=time(21, 0)),
        },
        "description": "The largest art museum in the Americas, spanning 5,000 years of art across two million square feet of gallery space.",
        "rating": 4.8,
    },
    "neue galerie new york": {
        "category": LocationCategory.MUSEUM,
        "is_outdoor": False,
        "typical_visit_duration_minutes": 90,
        "hours": {
            "default": OperatingHours(open_time=time(11, 0), close_time=time(18, 0)),
            "tuesday": OperatingHours(is_closed=True),
            "wednesday": OperatingHours(is_closed=True),
        },
        "description": "An intimate museum dedicated to early 20th-century German and Austrian art, home to Klimt's famous 'Woman in Gold.'",
        "rating": 4.6,
    },
    "the frick collection": {
        "category": LocationCategory.MUSEUM,
        "is_outdoor": False,
        "typical_visit_duration_minutes": 90,
        "hours": {
            "default": OperatingHours(open_time=time(10, 0), close_time=time(18, 0)),
            "tuesday": OperatingHours(is_closed=True),
            "friday": OperatingHours(open_time=time(10, 0), close_time=time(21, 0)),
        },
        "description": "A world-class collection of Old Masters and European fine arts displayed in the elegant former mansion of industrialist Henry Clay Frick.",
        "rating": 4.7,
    },
    "cooper hewitt smithsonian design museum": {
        "category": LocationCategory.MUSEUM,
        "is_outdoor": False,
        "typical_visit_duration_minutes": 90,
        "hours": {
            "default": OperatingHours(open_time=time(10, 0), close_time=time(18, 0)),
            "tuesday": OperatingHours(is_closed=True),
        },
        "description": "The only museum in the US devoted exclusively to historic and contemporary design, housed in Andrew Carnegie's former mansion.",
        "rating": 4.4,
    },
    "the morgan library & museum": {
        "category": LocationCategory.MUSEUM,
        "is_outdoor": False,
        "typical_visit_duration_minutes": 90,
        "hours": {
            "default": OperatingHours(open_time=time(10, 30), close_time=time(17, 0)),
            "monday": OperatingHours(is_closed=True),
            "friday": OperatingHours(open_time=time(10, 30), close_time=time(19, 0)),
        },
        "description": "A museum and research library with a breathtaking collection of rare books, manuscripts, and drawings in a stunning Renzo Piano-designed complex.",
        "rating": 4.7,
    },
    "whitney museum of american art": {
        "category": LocationCategory.MUSEUM,
        "is_outdoor": False,
        "typical_visit_duration_minutes": 120,
        "hours": {
            "default": OperatingHours(open_time=time(10, 30), close_time=time(18, 0)),
            "tuesday": OperatingHours(is_closed=True),
            "friday": OperatingHours(open_time=time(10, 30), close_time=time(22, 0)),
        },
        "description": "A premier museum of 20th- and 21st-century American art, housed in a striking Renzo Piano building in the Meatpacking District.",
        "rating": 4.5,
    },
    "coney island boardwalk": {
        "category": LocationCategory.BEACH,
        "is_outdoor": True,
        "typical_visit_duration_minutes": 90,
        "hours": {"default": OperatingHours(open_time=time(6, 0), close_time=time(1, 0))},
        "description": "The iconic 2.7-mile seaside boardwalk with amusement parks, the original Nathan's Famous hot dogs, and sweeping ocean views.",
        "rating": 4.4,
    },
    "brighton beach": {
        "category": LocationCategory.BEACH,
        "is_outdoor": True,
        "typical_visit_duration_minutes": 60,
        "hours": {"default": OperatingHours(open_time=time(6, 0), close_time=time(1, 0))},
        "description": "Known as 'Little Odessa,' this vibrant neighborhood offers authentic Russian cuisine, a beautiful beach, and a lively boardwalk scene.",
        "rating": 4.3,
    },
    "prospect park": {
        "category": LocationCategory.PARK,
        "is_outdoor": True,
        "typical_visit_duration_minutes": 90,
        "hours": {"default": OperatingHours(open_time=time(5, 0), close_time=time(1, 0))},
        "description": "Brooklyn's 585-acre flagship park designed by Olmsted and Vaux, featuring a lake, zoo, ice rink, and miles of wooded trails.",
        "rating": 4.7,
    },
    "dumbo": {
        "category": LocationCategory.NEIGHBORHOOD,
        "is_outdoor": True,
        "typical_visit_duration_minutes": 75,
        "hours": {"default": OperatingHours(open_time=time(0, 0), close_time=time(23, 59))},
        "description": "A trendy waterfront neighborhood under the Manhattan Bridge with cobblestone streets, art galleries, and the iconic bridge-framed view.",
        "rating": 4.6,
    },
    "smorgasburg williamsburg": {
        "category": LocationCategory.MARKET,
        "is_outdoor": True,
        "typical_visit_duration_minutes": 90,
        "hours": {
            "default": OperatingHours(is_closed=True),
            "saturday": OperatingHours(open_time=time(11, 0), close_time=time(18, 0)),
            "sunday": OperatingHours(open_time=time(11, 0), close_time=time(18, 0)),
        },
        "description": "NYC's largest open-air food market, featuring 100+ local vendors serving everything from ramen burgers to artisanal ice cream.",
        "rating": 4.5,
    },
}


class PlacesService:
    """Retrieves operating hours, ratings, and metadata for locations."""

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None
        self._cache: dict[str, dict] = {}

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=10.0)
        return self._client

    async def get_place_details(
        self,
        location_name: str,
        place_id: Optional[str] = None,
        address: str = "",
    ) -> dict:
        """
        Get operating hours, category, rating, etc. for a location.

        Resolution order (when LLM available — the normal case):
          1. In-memory cache
          2. Google Places API (if configured and place_id available)
          3. LLM enrichment — scales to ANY NYC location with photo_highlight,
             admission cost, accessibility, rainy-day flag
          4. Hardcoded hot-cache (famous NYC landmarks — only if LLM fails)
          5. Safe default

        When no LLM key is present, hardcoded hot-cache moves ahead of step 3
        so the demo still works offline.

        Returns dict with keys: category, is_outdoor, hours, rating,
        description, typical_visit_duration_minutes, estimated_admission_cost_usd,
        photo_highlight, wheelchair_accessible, rainy_day_friendly, source
        """
        cache_key = location_name.lower().strip()
        if cache_key in self._cache:
            return self._cache[cache_key]

        # Try Google Places API if we have a place_id and API key
        if settings.has_google_maps and place_id:
            try:
                result = await self._fetch_google_places(place_id)
                if result:
                    self._cache[cache_key] = result
                    return result
            except Exception as e:
                logger.warning(f"Google Places API failed for '{location_name}': {e}")

        # LLM enrichment is preferred — it produces the rich fields
        # (photo_highlight, admission cost, accessibility). Hardcoded cache
        # is a fallback only if the LLM is unavailable/fails.
        if settings.has_llm:
            try:
                result = await self._llm_enrich(location_name, address)
                if result:
                    self._cache[cache_key] = result
                    return result
            except Exception as e:
                logger.warning(f"LLM enrichment failed for '{location_name}': {e}")

        # Fallback: hardcoded hot-cache for famous landmarks
        hardcoded = self._lookup_hardcoded(location_name)
        if hardcoded:
            self._cache[cache_key] = hardcoded
            return hardcoded

        # Absolute last resort
        result = {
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
        self._cache[cache_key] = result
        return result

    async def _llm_enrich(self, location_name: str, address: str) -> Optional[dict]:
        """Call LLMService.enrich_location and adapt to PlacesService shape."""
        enriched = await llm_service.enrich_location(location_name, address)
        if not enriched:
            return None

        hours = self._parse_llm_hours(enriched.get("operating_hours", {}))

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
            "source": "llm_enrichment",
        }

    @staticmethod
    def _parse_llm_hours(hours_dict: dict) -> dict[str, OperatingHours]:
        """Parse 'HH:MM-HH:MM' or 'closed' per-weekday into OperatingHours."""
        parsed: dict[str, OperatingHours] = {}
        for day, spec in (hours_dict or {}).items():
            if not isinstance(spec, str):
                continue
            spec = spec.strip().lower()
            if spec in ("closed", "", "unknown"):
                parsed[day] = OperatingHours(is_closed=True)
                continue
            try:
                open_s, close_s = spec.split("-")
                oh, om = [int(x) for x in open_s.strip().split(":")]
                ch, cm = [int(x) for x in close_s.strip().split(":")]
                # Clamp 24:00 → 23:59 (pydantic time doesn't accept 24:00)
                if ch >= 24:
                    ch, cm = 23, 59
                parsed[day] = OperatingHours(
                    open_time=time(oh, om),
                    close_time=time(ch, cm),
                )
            except (ValueError, IndexError):
                continue
        return parsed

    async def _fetch_google_places(self, place_id: str) -> Optional[dict]:
        """Fetch place details from Google Places API (New)."""
        client = await self._get_client()

        url = f"https://places.googleapis.com/v1/places/{place_id}"
        headers = {
            "X-Goog-Api-Key": settings.google_maps_api_key,
            "X-Goog-FieldMask": (
                "displayName,currentOpeningHours,rating,"
                "types,editorialSummary,photos"
            ),
        }

        resp = await client.get(url, headers=headers)
        resp.raise_for_status()
        data = resp.json()

        # Parse operating hours
        hours = {}
        if "currentOpeningHours" in data:
            periods = data["currentOpeningHours"].get("periods", [])
            day_names = ["sunday", "monday", "tuesday", "wednesday",
                         "thursday", "friday", "saturday"]
            for period in periods:
                if "open" in period and "close" in period:
                    day_idx = period["open"].get("day", 0)
                    day_name = day_names[day_idx]
                    open_h = period["open"].get("hour", 9)
                    open_m = period["open"].get("minute", 0)
                    close_h = period["close"].get("hour", 17)
                    close_m = period["close"].get("minute", 0)
                    hours[day_name] = OperatingHours(
                        open_time=time(open_h, open_m),
                        close_time=time(close_h, close_m),
                    )

        # Determine category from types
        types = data.get("types", [])
        category = self._classify_place_type(types)

        # Determine if outdoor
        outdoor_types = {"park", "natural_feature", "beach", "amusement_park"}
        is_outdoor = bool(set(types) & outdoor_types)

        return {
            "category": category,
            "is_outdoor": is_outdoor,
            "hours": hours if hours else {"default": OperatingHours()},
            "rating": data.get("rating"),
            "description": data.get("editorialSummary", {}).get("text", ""),
            "typical_visit_duration_minutes": self._estimate_visit_duration(category),
            "source": "google_places",
        }

    def _classify_place_type(self, types: list[str]) -> LocationCategory:
        """Map Google Places types to our categories."""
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

    def _estimate_visit_duration(self, category: LocationCategory) -> int:
        """Estimate typical visit duration based on category."""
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

    def _lookup_hardcoded(self, location_name: str) -> Optional[dict]:
        """
        Look up hardcoded place data. Returns None on miss so the caller
        can fall through to LLM enrichment. Do NOT return a stub dict here —
        that's what caused the 'works for 20 landmarks only' bug.
        """
        key = location_name.lower().strip()

        if key in NYC_PLACES_DATA:
            return {**NYC_PLACES_DATA[key], "source": "hardcoded_cache"}

        for place_key, data in NYC_PLACES_DATA.items():
            if place_key in key or key in place_key:
                return {**data, "source": "hardcoded_cache"}

        return None

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()


# Singleton
places_service = PlacesService()

"""
Routing service: calculates transit times and distances between locations.
Primary: Google Maps Routes API (Compute Route Matrix)
Fallback: Haversine distance + average NYC transit speeds
"""





logger = logging.getLogger(__name__)

# Average speeds in mph for NYC transit modes
NYC_TRANSIT_SPEEDS: dict[TransitMode, float] = {
    TransitMode.WALK: 3.0,      # ~20 min/mile in NYC
    TransitMode.SUBWAY: 17.0,   # Including wait + transfers (avg)
    TransitMode.RIDESHARE: 12.0,  # NYC traffic is brutal
    TransitMode.BUS: 8.0,       # Slower than subway
}

# Overhead in minutes for each mode (waiting, transfers, etc.)
TRANSIT_OVERHEAD: dict[TransitMode, int] = {
    TransitMode.WALK: 0,
    TransitMode.SUBWAY: 8,      # Walk to station + wait + walk from station
    TransitMode.RIDESHARE: 5,   # Wait for pickup
    TransitMode.BUS: 10,        # Wait at stop + slower overall
}

# 1 degree of latitude ≈ 69 miles
MILES_PER_DEG_LAT = 69.0


class RoutingService:
    """Calculates transit times and distances between locations."""

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=15.0)
        return self._client

    def select_transit_mode(
        self,
        distance_miles: float,
        thresholds: TransitThresholds | None = None,
    ) -> TransitMode:
        """
        Select the best transit mode based on distance and user thresholds.
        """
        if thresholds is None:
            thresholds = TransitThresholds()

        if distance_miles <= thresholds.walk_max_miles:
            return TransitMode.WALK
        elif distance_miles <= thresholds.subway_max_miles:
            return TransitMode.SUBWAY
        else:
            return TransitMode.RIDESHARE

    def haversine_distance_miles(
        self,
        coord1: Coordinates,
        coord2: Coordinates,
    ) -> float:
        """
        Calculate the great-circle distance between two points using
        the Haversine formula. Returns distance in miles.
        """
        R = 3959.0  # Earth's radius in miles

        lat1, lon1 = math.radians(coord1.lat), math.radians(coord1.lng)
        lat2, lon2 = math.radians(coord2.lat), math.radians(coord2.lng)

        dlat = lat2 - lat1
        dlon = lon2 - lon1

        a = (
            math.sin(dlat / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        )
        c = 2 * math.asin(math.sqrt(a))

        return R * c

    def estimate_transit_time(
        self,
        distance_miles: float,
        mode: TransitMode,
    ) -> int:
        """
        Estimate transit time in minutes using average NYC speeds.
        Includes overhead (wait times, transfers).
        """
        speed = NYC_TRANSIT_SPEEDS[mode]
        travel_minutes = (distance_miles / speed) * 60
        overhead = TRANSIT_OVERHEAD[mode]

        # Manhattan grid correction: straight-line distances underestimate
        # actual walking/driving distances by ~30% in a grid
        grid_factor = 1.3 if mode in (TransitMode.WALK, TransitMode.RIDESHARE) else 1.0

        return max(1, round(travel_minutes * grid_factor + overhead))

    async def get_transit_leg(
        self,
        origin_name: str,
        dest_name: str,
        origin_coords: Coordinates,
        dest_coords: Coordinates,
        thresholds: TransitThresholds | None = None,
    ) -> TransitLeg:
        """
        Get transit information between two locations.
        Tries Google Maps API first, falls back to haversine estimate.
        """
        # Try Google Maps Routes API
        if settings.has_google_maps:
            try:
                result = await self._google_routes(
                    origin_coords, dest_coords, origin_name, dest_name
                )
                if result:
                    return result
            except Exception as e:
                logger.warning(f"Google Routes API failed: {e}")

        # Haversine fallback
        return self._haversine_estimate(
            origin_name, dest_name, origin_coords, dest_coords, thresholds
        )

    async def _google_routes(
        self,
        origin: Coordinates,
        destination: Coordinates,
        origin_name: str,
        dest_name: str,
    ) -> Optional[TransitLeg]:
        """Use Google Maps Routes API for transit directions."""
        client = await self._get_client()

        url = "https://routes.googleapis.com/directions/v2:computeRoutes"
        headers = {
            "X-Goog-Api-Key": settings.google_maps_api_key,
            "X-Goog-FieldMask": "routes.duration,routes.distanceMeters,routes.legs",
            "Content-Type": "application/json",
        }

        body = {
            "origin": {
                "location": {
                    "latLng": {"latitude": origin.lat, "longitude": origin.lng}
                }
            },
            "destination": {
                "location": {
                    "latLng": {"latitude": destination.lat, "longitude": destination.lng}
                }
            },
            "travelMode": "TRANSIT",
            "computeAlternativeRoutes": False,
        }

        resp = await client.post(url, json=body, headers=headers)
        resp.raise_for_status()
        data = resp.json()

        routes = data.get("routes", [])
        if not routes:
            return None

        route = routes[0]
        duration_str = route.get("duration", "0s")
        # Duration is in format "Xs" (seconds)
        duration_seconds = int(duration_str.rstrip("s"))
        duration_minutes = max(1, round(duration_seconds / 60))

        distance_meters = route.get("distanceMeters", 0)
        distance_km = distance_meters / 1000
        distance_miles = distance_km * 0.621371

        # Determine mode based on distance
        mode = self.select_transit_mode(distance_miles)

        return TransitLeg(
            origin=origin_name,
            destination=dest_name,
            mode=mode,
            duration_minutes=duration_minutes,
            distance_km=distance_km,
            is_estimated=False,
        )

    def _haversine_estimate(
        self,
        origin_name: str,
        dest_name: str,
        origin_coords: Coordinates,
        dest_coords: Coordinates,
        thresholds: TransitThresholds | None = None,
    ) -> TransitLeg:
        """Estimate transit using haversine distance + average speeds."""
        distance_miles = self.haversine_distance_miles(origin_coords, dest_coords)
        distance_km = distance_miles * 1.60934
        mode = self.select_transit_mode(distance_miles, thresholds)
        duration = self.estimate_transit_time(distance_miles, mode)

        mode_emoji = {"walk": "🚶", "subway": "🚇", "rideshare": "🚗", "bus": "🚌"}
        emoji = mode_emoji.get(mode.value, "🚶")

        return TransitLeg(
            origin=origin_name,
            destination=dest_name,
            mode=mode,
            duration_minutes=duration,
            distance_km=round(distance_km, 2),
            instructions=f"{emoji} {mode.value.title()} · ~{duration} min · {distance_miles:.1f} mi",
            is_estimated=True,
        )

    async def build_transit_matrix(
        self,
        locations: list[dict],
        thresholds: TransitThresholds | None = None,
    ) -> TransitMatrix:
        """
        Build a complete transit time matrix between all locations.

        locations: list of dicts with 'name' and 'coordinates' (Coordinates) keys
        """
        n = len(locations)
        names = [loc["name"] for loc in locations]
        matrix: list[list[Optional[TransitLeg]]] = [
            [None] * n for _ in range(n)
        ]

        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                leg = await self.get_transit_leg(
                    origin_name=locations[i]["name"],
                    dest_name=locations[j]["name"],
                    origin_coords=locations[i]["coordinates"],
                    dest_coords=locations[j]["coordinates"],
                    thresholds=thresholds,
                )
                matrix[i][j] = leg

        return TransitMatrix(locations=names, matrix=matrix)

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()


# Singleton
routing_service = RoutingService()

"""
Route optimizer: finds the optimal visiting order for locations.
Primary: OR-Tools VRPTW (Vehicle Routing Problem with Time Windows)
Fallback: Brute-force permutation search for small sets (≤8 locations)
"""




logger = logging.getLogger(__name__)

# Try to import OR-Tools — graceful fallback if not installed
try:
    from ortools.constraint_solver import routing_enums_pb2, pywrapcp
    HAS_ORTOOLS = True
except ImportError:
    HAS_ORTOOLS = False
    logger.warning("OR-Tools not installed — using brute-force optimizer only")


class RouteOptimizer:
    """
    Finds the optimal visiting order for a set of locations,
    minimizing total transit time while respecting time windows.
    """

    def optimize(
        self,
        transit_matrix: TransitMatrix,
        time_windows: Optional[list[tuple[int, int]]] = None,
        start_index: Optional[int] = None,
        max_locations: Optional[int] = None,
    ) -> list[int]:
        """
        Find the optimal order of locations.

        Args:
            transit_matrix: Complete transit time matrix between locations
            time_windows: Optional list of (earliest_minutes, latest_minutes)
                         from midnight for each location
            start_index: Optional fixed starting location index
            max_locations: If set, select best subset of this size

        Returns:
            List of location indices in optimal visiting order
        """
        n = len(transit_matrix.locations)

        if n <= 1:
            return list(range(n))

        # Build duration matrix (minutes)
        duration_matrix = self._build_duration_matrix(transit_matrix)

        # If we need to limit locations, select the best subset first
        if max_locations and n > max_locations:
            indices = self._select_best_subset(
                duration_matrix, n, max_locations, start_index
            )
            # Rebuild a sub-matrix for the selected indices
            sub_matrix = [
                [duration_matrix[i][j] for j in indices]
                for i in indices
            ]
            sub_time_windows = (
                [time_windows[i] for i in indices]
                if time_windows
                else None
            )
            sub_start = 0 if start_index is not None else None
            optimal_sub = self._solve(
                sub_matrix, sub_time_windows, sub_start
            )
            return [indices[i] for i in optimal_sub]

        return self._solve(duration_matrix, time_windows, start_index)

    def _solve(
        self,
        duration_matrix: list[list[int]],
        time_windows: Optional[list[tuple[int, int]]] = None,
        start_index: Optional[int] = None,
    ) -> list[int]:
        """
        Solve TSP/VRPTW using the best available method.
        """
        n = len(duration_matrix)

        if n <= 8:
            # Brute force is guaranteed optimal for small sets
            return self._brute_force(duration_matrix, start_index)

        if HAS_ORTOOLS:
            try:
                return self._ortools_solve(
                    duration_matrix, time_windows, start_index
                )
            except Exception as e:
                logger.warning(f"OR-Tools failed, falling back to brute force: {e}")

        # Fallback: nearest neighbor + 2-opt
        return self._nearest_neighbor_2opt(duration_matrix, start_index)

    def _build_duration_matrix(
        self, transit_matrix: TransitMatrix
    ) -> list[list[int]]:
        """Extract duration-in-minutes matrix from TransitMatrix."""
        n = len(transit_matrix.locations)
        matrix = []
        for i in range(n):
            row = []
            for j in range(n):
                if i == j:
                    row.append(0)
                else:
                    leg = transit_matrix.matrix[i][j]
                    row.append(leg.duration_minutes if leg else 9999)
            matrix.append(row)
        return matrix

    def _brute_force(
        self,
        duration_matrix: list[list[int]],
        start_index: Optional[int] = None,
    ) -> list[int]:
        """
        Find optimal route by exhaustive permutation search.
        O(n!) — only suitable for n ≤ 8.
        """
        n = len(duration_matrix)
        indices = list(range(n))

        if start_index is not None:
            # Fix the starting location
            remaining = [i for i in indices if i != start_index]
            perms = itertools.permutations(remaining)
            best_route: list[int] = []
            best_cost = float("inf")

            for perm in perms:
                route = [start_index] + list(perm)
                cost = sum(
                    duration_matrix[route[i]][route[i + 1]]
                    for i in range(len(route) - 1)
                )
                if cost < best_cost:
                    best_cost = cost
                    best_route = route

            return best_route
        else:
            # Try all permutations with all possible starts
            best_route = []
            best_cost = float("inf")

            for perm in itertools.permutations(indices):
                route = list(perm)
                cost = sum(
                    duration_matrix[route[i]][route[i + 1]]
                    for i in range(len(route) - 1)
                )
                if cost < best_cost:
                    best_cost = cost
                    best_route = route

            return best_route

    def _ortools_solve(
        self,
        duration_matrix: list[list[int]],
        time_windows: Optional[list[tuple[int, int]]] = None,
        start_index: Optional[int] = None,
    ) -> list[int]:
        """
        Solve using Google OR-Tools Constraint Programming solver.
        Handles TSP and VRPTW (with time windows).
        """
        n = len(duration_matrix)
        depot = start_index if start_index is not None else 0

        # Create routing index manager
        manager = pywrapcp.RoutingIndexManager(n, 1, depot)
        routing = pywrapcp.RoutingModel(manager)

        # Distance callback
        def distance_callback(from_index: int, to_index: int) -> int:
            from_node = manager.IndexToNode(from_index)
            to_node = manager.IndexToNode(to_index)
            return duration_matrix[from_node][to_node]

        transit_callback_index = routing.RegisterTransitCallback(distance_callback)
        routing.SetArcCostEvaluatorOfAllVehicles(transit_callback_index)

        # Add time windows if provided
        if time_windows:
            routing.AddDimension(
                transit_callback_index,
                60,  # Allow 60 min slack
                24 * 60,  # Max cumulative time: 24 hours
                False,  # Don't force start cumul to zero
                "Time",
            )
            time_dimension = routing.GetDimensionOrDie("Time")

            for location_idx, (tw_start, tw_end) in enumerate(time_windows):
                index = manager.NodeToIndex(location_idx)
                time_dimension.CumulVar(index).SetRange(tw_start, tw_end)

        # Search parameters
        search_params = pywrapcp.DefaultRoutingSearchParameters()
        search_params.first_solution_strategy = (
            routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
        )
        search_params.local_search_metaheuristic = (
            routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        )
        search_params.time_limit.FromSeconds(5)

        # Solve
        solution = routing.SolveWithParameters(search_params)
        if not solution:
            logger.warning("OR-Tools found no solution, falling back")
            return self._nearest_neighbor_2opt(duration_matrix, start_index)

        # Extract route
        route = []
        index = routing.Start(0)
        while not routing.IsEnd(index):
            node = manager.IndexToNode(index)
            route.append(node)
            index = solution.Value(routing.NextVar(index))

        return route

    def _nearest_neighbor_2opt(
        self,
        duration_matrix: list[list[int]],
        start_index: Optional[int] = None,
    ) -> list[int]:
        """
        Nearest Neighbor heuristic followed by 2-opt improvement.
        Good fallback when OR-Tools is unavailable.
        """
        n = len(duration_matrix)

        # Phase 1: Nearest Neighbor construction
        start = start_index if start_index is not None else 0
        visited = {start}
        route = [start]

        while len(route) < n:
            current = route[-1]
            best_next = -1
            best_dist = float("inf")

            for j in range(n):
                if j not in visited and duration_matrix[current][j] < best_dist:
                    best_dist = duration_matrix[current][j]
                    best_next = j

            if best_next == -1:
                break
            visited.add(best_next)
            route.append(best_next)

        # Phase 2: 2-opt improvement
        improved = True
        while improved:
            improved = False
            for i in range(1, len(route) - 1):
                for j in range(i + 1, len(route)):
                    # Calculate cost of current edges vs swapped
                    # Current: ...-route[i-1]-route[i]-...-route[j]-route[j+1 if exists]-...
                    # Swapped: ...-route[i-1]-route[j]-...-route[i]-route[j+1 if exists]-...
                    old_cost = duration_matrix[route[i - 1]][route[i]]
                    new_cost = duration_matrix[route[i - 1]][route[j]]

                    if j + 1 < len(route):
                        old_cost += duration_matrix[route[j]][route[j + 1]]
                        new_cost += duration_matrix[route[i]][route[j + 1]]

                    if new_cost < old_cost:
                        route[i : j + 1] = reversed(route[i : j + 1])
                        improved = True

        return route

    def _select_best_subset(
        self,
        duration_matrix: list[list[int]],
        n: int,
        max_locations: int,
        start_index: Optional[int] = None,
    ) -> list[int]:
        """
        Select the best subset of locations when there are too many.
        Uses geographic clustering — picks the tightest group.
        """
        if n <= max_locations:
            return list(range(n))

        best_subset: list[int] = []
        best_total_dist = float("inf")

        # Include start_index in all subsets if specified
        fixed = [start_index] if start_index is not None else []
        candidates = [i for i in range(n) if i not in fixed]
        remaining_slots = max_locations - len(fixed)

        # If too many combinations, use greedy approach
        if len(candidates) > 12:
            return self._greedy_subset(
                duration_matrix, candidates, fixed, remaining_slots
            )

        # Try all combinations
        for combo in itertools.combinations(candidates, remaining_slots):
            subset = fixed + list(combo)
            # Calculate total pairwise distance (tightness of cluster)
            total = sum(
                duration_matrix[i][j]
                for i in subset
                for j in subset
                if i != j
            )
            if total < best_total_dist:
                best_total_dist = total
                best_subset = subset

        return best_subset

    def _greedy_subset(
        self,
        duration_matrix: list[list[int]],
        candidates: list[int],
        fixed: list[int],
        remaining_slots: int,
    ) -> list[int]:
        """Greedy subset selection: always add the closest location."""
        selected = list(fixed)

        if not selected:
            # Start with the location with minimum total distance to all others
            min_total = float("inf")
            best_start = candidates[0]
            for c in candidates:
                total = sum(duration_matrix[c][j] for j in candidates if j != c)
                if total < min_total:
                    min_total = total
                    best_start = c
            selected.append(best_start)
            remaining_slots -= 1

        remaining = [c for c in candidates if c not in selected]

        for _ in range(remaining_slots):
            if not remaining:
                break
            # Find the candidate closest to the current cluster
            best_candidate = remaining[0]
            best_avg_dist = float("inf")
            for c in remaining:
                avg_dist = sum(duration_matrix[c][s] for s in selected) / len(selected)
                if avg_dist < best_avg_dist:
                    best_avg_dist = avg_dist
                    best_candidate = c
            selected.append(best_candidate)
            remaining.remove(best_candidate)

        return selected


# Singleton
optimizer = RouteOptimizer()

"""
Scheduler: assigns arrival/departure times to the optimized route,
respecting operating hours and user pace preferences.
"""




logger = logging.getLogger(__name__)

# Pace multipliers for visit duration
PACE_MULTIPLIERS: dict[Pace, float] = {
    Pace.RELAXED: 1.4,
    Pace.MODERATE: 1.0,
    Pace.FAST: 0.7,
}

# Meal time windows (minutes from midnight)
MEAL_WINDOWS = {
    "breakfast": (7 * 60, 10 * 60),     # 7:00-10:00
    "lunch": (11 * 60 + 30, 14 * 60),   # 11:30-14:00
    "dinner": (17 * 60 + 30, 20 * 60),  # 17:30-20:00
}


class Scheduler:
    """Assigns times to stops in the optimized route."""

    def schedule(
        self,
        locations: list[Location],
        route_order: list[int],
        transit_matrix: TransitMatrix,
        preferences: UserPreferences,
    ) -> DayPlan:
        """
        Create a timed schedule from an optimized route.

        Returns a DayPlan with assigned arrival/departure times,
        respecting operating hours and pace preferences.
        """
        pace_mult = PACE_MULTIPLIERS[preferences.pace]

        # Parse start/end times
        start_dt = self._parse_time(preferences.start_time)
        end_dt = self._parse_time(preferences.end_time)
        current_time = start_dt

        stops: list[ScheduleStop] = []
        triaged: list[TriagedLocation] = []
        total_transit = 0
        total_visit = 0
        order_counter = 1

        for idx, loc_index in enumerate(route_order):
            location = locations[loc_index]

            # Get operating hours for today
            hours = self._get_todays_hours(location)

            # Check if we can still fit this location
            visit_duration = round(
                location.typical_visit_duration_minutes * pace_mult
            )

            # Calculate transit time from previous stop
            transit_leg: Optional[TransitLeg] = None
            if stops:
                prev_loc_index = route_order[idx - 1]
                i = transit_matrix.locations.index(
                    locations[prev_loc_index].name
                ) if locations[prev_loc_index].name in transit_matrix.locations else -1
                j = transit_matrix.locations.index(
                    location.name
                ) if location.name in transit_matrix.locations else -1

                if i >= 0 and j >= 0 and transit_matrix.matrix[i][j]:
                    transit_leg = transit_matrix.matrix[i][j]
                    current_time += timedelta(minutes=transit_leg.duration_minutes)
                    total_transit += transit_leg.duration_minutes

            # Check if location is closed
            if hours and hours.is_closed:
                triaged.append(TriagedLocation(
                    location=location,
                    reason=f"Closed today",
                    criteria=TriageCriteria.GEOGRAPHIC,
                ))
                continue

            # Check if we arrive before opening — wait if reasonable
            if hours and not hours.is_closed:
                open_dt = datetime.combine(datetime.today(), hours.open_time)
                if current_time < open_dt:
                    wait_minutes = int((open_dt - current_time).total_seconds() / 60)
                    # Allow waiting up to 90 min (museums typically open 10-10:30)
                    if wait_minutes <= 90:
                        current_time = open_dt
                    else:
                        # Too long to wait — triage
                        triaged.append(TriagedLocation(
                            location=location,
                            reason=f"Opens at {hours.open_time.strftime('%I:%M %p')} — too long to wait ({wait_minutes} min)",
                            criteria=TriageCriteria.GEOGRAPHIC,
                        ))
                        continue

            # Check if we'd finish after closing
            if hours and not hours.is_closed:
                close_dt = datetime.combine(datetime.today(), hours.close_time)
                # Handle overnight hours (close_time < open_time)
                if hours.close_time < hours.open_time:
                    close_dt += timedelta(days=1)
                departure = current_time + timedelta(minutes=visit_duration)
                if departure > close_dt:
                    # Reduce visit time to fit, but minimum 20 minutes
                    available = int((close_dt - current_time).total_seconds() / 60)
                    if available >= 20:
                        visit_duration = available
                    else:
                        triaged.append(TriagedLocation(
                            location=location,
                            reason=f"Closes at {hours.close_time.strftime('%I:%M %p')} — not enough time for a visit",
                            criteria=TriageCriteria.GEOGRAPHIC,
                        ))
                        continue

            # Check if we'd exceed end time
            departure = current_time + timedelta(minutes=visit_duration)
            if departure > end_dt:
                triaged.append(TriagedLocation(
                    location=location,
                    reason=f"Would finish at {departure.strftime('%I:%M %p')} — past end time of {end_dt.strftime('%I:%M %p')}",
                    criteria=TriageCriteria.GEOGRAPHIC,
                ))
                continue

            # This stop fits! Add it to the schedule
            arrival_str = current_time.strftime("%H:%M")
            departure_str = departure.strftime("%H:%M")

            stop = ScheduleStop(
                order=order_counter,
                location=location,
                arrival_time=arrival_str,
                departure_time=departure_str,
                duration_minutes=visit_duration,
                transit_to_next=transit_leg,
                description=location.description,
            )

            # Assign transit_to_next to the *previous* stop
            if stops and transit_leg:
                stops[-1].transit_to_next = transit_leg

            stops.append(stop)
            current_time = departure
            total_visit += visit_duration
            order_counter += 1

        # Build the final transit leg for the last stop
        # (it won't have a transit_to_next)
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
        """
        Insert meal breaks into the schedule at appropriate times.
        When a meal is inserted, all subsequent stop times are shifted
        forward so there are no scheduling overlaps.
        """
        if not day_plan.stops:
            return day_plan

        meal_duration = 45  # minutes per meal break
        new_stops: list[ScheduleStop] = []
        # Track cumulative time shift caused by inserted meals
        shift_minutes = 0
        inserted_meals: set[str] = set()

        for stop in day_plan.stops:
            # Apply accumulated shift to this stop's times
            if shift_minutes > 0:
                stop.arrival_time = self._add_minutes_to_time(
                    stop.arrival_time, shift_minutes
                )
                stop.departure_time = self._add_minutes_to_time(
                    stop.departure_time, shift_minutes
                )

            arrival_minutes = self._time_str_to_minutes(stop.arrival_time)

            # Check if a meal should be inserted before this stop
            for meal_type, (earliest, latest) in MEAL_WINDOWS.items():
                if meal_type in inserted_meals:
                    continue
                if earliest <= arrival_minutes <= latest:
                    # Find matching meal suggestion
                    suggestion = None
                    if meal_suggestions:
                        suggestion = next(
                            (s for s in meal_suggestions
                             if s.get("meal_type") == meal_type),
                            None,
                        )

                    meal_name = (
                        suggestion["name"] if suggestion
                        else f"{meal_type.title()} break"
                    )
                    meal_desc = (
                        suggestion.get("description", "")
                        if suggestion
                        else f"Time for {meal_type}!"
                    )
                    # Append insider tip in the same format as regular stops
                    meal_tip = suggestion.get("insider_tip", "") if suggestion else ""
                    if meal_tip:
                        meal_desc += f"\n💡 Tip: {meal_tip}"

                    meal_arrival = stop.arrival_time
                    meal_departure = self._add_minutes_to_time(
                        meal_arrival, meal_duration
                    )

                    # Estimate meal cost from LLM-provided price_range ($, $$, $$$, $$$$)
                    price_range = (suggestion or {}).get("price_range", "$$")
                    price_band = {"$": 15.0, "$$": 30.0, "$$$": 60.0, "$$$$": 110.0}
                    meal_cost = price_band.get(price_range.strip() if isinstance(price_range, str) else "$$", 30.0)

                    meal_stop = ScheduleStop(
                        order=0,  # Re-numbered below
                        location=Location(
                            name=meal_name,
                            description=meal_desc,
                            typical_visit_duration_minutes=meal_duration,
                            address=(
                                suggestion.get("address", "")
                                if suggestion else ""
                            ),
                        ),
                        arrival_time=meal_arrival,
                        departure_time=meal_departure,
                        duration_minutes=meal_duration,
                        description=meal_desc,
                        is_meal_stop=True,
                        meal_type=meal_type,
                        estimated_cost_usd=meal_cost,
                    )
                    new_stops.append(meal_stop)
                    inserted_meals.add(meal_type)

                    # Shift this stop and all subsequent stops
                    shift_minutes += meal_duration
                    stop.arrival_time = self._add_minutes_to_time(
                        stop.arrival_time, meal_duration
                    )
                    stop.departure_time = self._add_minutes_to_time(
                        stop.departure_time, meal_duration
                    )

            new_stops.append(stop)

        # Re-number all stops sequentially
        for i, stop in enumerate(new_stops):
            stop.order = i + 1

        # Recalculate total visit time including meals
        day_plan.stops = new_stops
        day_plan.total_visit_minutes = sum(
            s.duration_minutes for s in new_stops if not s.skipped
        )
        return day_plan

    def validate_and_fix_schedule(
        self, day_plan: DayPlan, end_time: Optional[str] = None
    ) -> DayPlan:
        """
        Final validation pass: guarantee no time overlaps exist and all stops
        fall within end_time.

        Walks every consecutive pair of stops. If stop[i+1].arrival
        is before stop[i].departure, shifts stop[i+1] (and all
        subsequent stops) forward. Then trims any stops whose arrival
        exceeds end_time (can happen when meals are inserted after scheduling).
        """
        stops = [s for s in day_plan.stops if not s.skipped]
        if len(stops) < 2:
            return day_plan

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

        # Trim stops pushed past end_time by meal insertion
        if end_time:
            end_minutes = self._time_str_to_minutes(end_time)
            kept = []
            for stop in stops:
                arr = self._time_str_to_minutes(stop.arrival_time)
                if arr <= end_minutes:
                    # Clamp departure to end_time if it overshoots
                    dep = self._time_str_to_minutes(stop.departure_time)
                    if dep > end_minutes:
                        stop.departure_time = end_time
                        stop.duration_minutes = end_minutes - arr
                    kept.append(stop)
            stops = kept

        day_plan.stops = stops
        return day_plan

    def _get_todays_hours(self, location: Location) -> Optional[OperatingHours]:
        """Get operating hours for today."""
        if not location.operating_hours:
            return None

        # Get current day name
        day_name = datetime.now().strftime("%A").lower()

        # Check day-specific hours first, then default
        if day_name in location.operating_hours:
            return location.operating_hours[day_name]
        if "default" in location.operating_hours:
            return location.operating_hours["default"]
        return None

    def _parse_time(self, time_str: str) -> datetime:
        """Parse HH:MM string to datetime (today)."""
        h, m = map(int, time_str.split(":"))
        return datetime.combine(datetime.today(), time(h, m))

    def _time_str_to_minutes(self, time_str: str) -> int:
        """Convert HH:MM string to minutes from midnight."""
        h, m = map(int, time_str.split(":"))
        return h * 60 + m

    def _add_minutes_to_time(self, time_str: str, minutes: int) -> str:
        """Add minutes to a HH:MM time string."""
        dt = self._parse_time(time_str)
        dt += timedelta(minutes=minutes)
        return dt.strftime("%H:%M")

    def _generate_title(self, stops: list[ScheduleStop]) -> str:
        """Generate a title for the day plan based on the stops."""
        if not stops:
            return "Empty Day Plan"

        # Check if all stops are in the same borough
        boroughs = set()
        for stop in stops:
            if stop.location.borough:
                boroughs.add(stop.location.borough.value)

        if len(boroughs) == 1:
            return f"A Day in {boroughs.pop()}"
        elif len(boroughs) == 2:
            return f"Exploring {' & '.join(sorted(boroughs))}"
        else:
            return "NYC Day Trip"


# Singleton
scheduler = Scheduler()

"""
LLM service: interfaces with OpenRouter for narrative generation,
triage reasoning, and meal suggestions.
Uses structured JSON output with validation + correction loop.
"""





logger = logging.getLogger(__name__)

OPENROUTER_BASE = "https://openrouter.ai/api/v1"


class LLMService:
    """Handles all LLM interactions via OpenRouter."""

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=60.0,
                base_url=OPENROUTER_BASE,
                headers={
                    "Authorization": f"Bearer {settings.openrouter_api_key}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": "https://github.com/tech-at-nyu/day-planner",
                    "X-Title": "NYC Day Trip Planner",
                },
            )
        return self._client

    async def _chat(
        self,
        messages: list[dict],
        model: Optional[str] = None,
        json_schema: Optional[dict] = None,
        max_retries: int = 2,
    ) -> dict | str:
        """
        Send a chat completion request to OpenRouter.
        Implements retry + validation loop for structured output.
        """
        if not settings.has_llm:
            logger.warning("No OpenRouter API key — returning empty LLM response")
            return {}

        client = await self._get_client()
        target_model = model or settings.llm_primary_model

        body: dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": 4096,
        }

        if json_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "response",
                    "schema": json_schema,
                    "strict": True,
                },
            }

        for attempt in range(max_retries + 1):
            try:
                resp = await client.post("/chat/completions", json=body)
                resp.raise_for_status()
                data = resp.json()

                content = data["choices"][0]["message"]["content"]

                if json_schema:
                    try:
                        parsed = json.loads(content)
                        return parsed
                    except json.JSONDecodeError as e:
                        if attempt < max_retries:
                            logger.warning(
                                f"LLM returned invalid JSON (attempt {attempt + 1}): {e}"
                            )
                            # Add error feedback to messages for correction
                            messages.append({
                                "role": "assistant",
                                "content": content,
                            })
                            messages.append({
                                "role": "user",
                                "content": (
                                    f"Your response was not valid JSON. Error: {e}. "
                                    "Please respond with valid JSON only."
                                ),
                            })
                            continue
                        return {}

                return content

            except httpx.HTTPStatusError as e:
                if e.response.status_code == 429 and attempt < max_retries:
                    logger.warning("Rate limited, retrying...")
                    import asyncio
                    await asyncio.sleep(2 ** attempt)
                    continue

                # Try fallback model
                if target_model != settings.llm_fallback_model:
                    logger.warning(
                        f"Primary model failed ({e}), trying fallback..."
                    )
                    target_model = settings.llm_fallback_model
                    body["model"] = target_model
                    continue

                logger.error(f"LLM request failed: {e}")
                return {} if json_schema else ""

            except Exception as e:
                logger.error(f"LLM request error: {e}")
                return {} if json_schema else ""

        return {} if json_schema else ""

    async def generate_day_narrative(
        self,
        stops: list[dict],
        title: str,
        triaged: list[dict] | None = None,
    ) -> dict:
        """
        Generate a cohesive narrative for the day plan.
        Returns descriptions for each stop and a day summary.
        """
        schema = {
            "type": "object",
            "properties": {
                "day_summary": {
                    "type": "string",
                    "description": "A 2-3 sentence engaging summary of the entire day trip",
                },
                "stop_descriptions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "description": {
                                "type": "string",
                                "description": "A 2-3 sentence vivid description of this stop",
                            },
                            "insider_tip": {
                                "type": "string",
                                "description": "A short insider tip for visitors",
                            },
                        },
                        "required": ["name", "description", "insider_tip"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["day_summary", "stop_descriptions"],
            "additionalProperties": False,
        }

        stops_text = "\n".join(
            f"{i+1}. {s['name']} ({s.get('arrival', 'TBD')} - {s.get('departure', 'TBD')})"
            for i, s in enumerate(stops)
        )

        prompt = f"""You are a witty, knowledgeable NYC local writing a day trip guide.
Write engaging descriptions for each stop in this NYC day trip itinerary.

Title: {title}

Stops:
{stops_text}

Style guidelines:
- Write like a friend who knows the city inside-out
- Be specific: mention actual features, not generic praise
- Include one actionable insider tip per stop
- Keep each description to 2-3 sentences
- The day summary should make someone excited to follow this plan

Respond with the structured JSON format requested."""

        return await self._chat(
            messages=[{"role": "user", "content": prompt}],
            json_schema=schema,
        )

    async def suggest_meals(
        self,
        stops: list[dict],
        preferences: dict,
        exclude_names: list[str] | None = None,
    ) -> list[dict]:
        """
        Suggest meal stops along the route based on location and preferences.
        """
        schema = {
            "type": "object",
            "properties": {
                "meals": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "meal_type": {
                                "type": "string",
                                "enum": ["breakfast", "lunch", "dinner", "snack"],
                            },
                            "name": {"type": "string"},
                            "address": {"type": "string"},
                            "description": {"type": "string"},
                            "price_range": {"type": "string"},
                            "cuisine": {"type": "string"},
                            "why": {"type": "string"},
                            "insider_tip": {"type": "string"},
                        },
                        "required": ["meal_type", "name", "address", "description", "price_range", "cuisine", "why", "insider_tip"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["meals"],
            "additionalProperties": False,
        }

        areas = [s.get("name", "") for s in stops]
        cuisine_prefs = preferences.get("cuisine_preferences", [])
        budget = preferences.get("budget", "$$")

        exclusions = ""
        if exclude_names:
            exclusions = (
                f"\nDo NOT suggest any of these itinerary locations as a restaurant: "
                f"{', '.join(exclude_names)}"
            )

        prompt = f"""You are a NYC food expert. Suggest real restaurants for meals during this day trip.

Itinerary stops (in order): {', '.join(areas)}

Requirements:
- Suggest restaurants that are actually near or between the listed stops
- Budget level: {budget}
- Cuisine preferences: {', '.join(cuisine_prefs) if cuisine_prefs else 'open to anything'}
- Only suggest real, currently-operating restaurants in NYC
- Include the actual street address
- For each restaurant, include an insider_tip: a specific, actionable tip (e.g., what to order, best seat, timing trick){exclusions}

Suggest 1-3 meals depending on the itinerary timing."""

        result = await self._chat(
            messages=[{"role": "user", "content": prompt}],
            json_schema=schema,
        )

        return result.get("meals", []) if isinstance(result, dict) else []

    async def enrich_location(
        self,
        name: str,
        address: str = "",
    ) -> dict:
        """
        LLM-driven enrichment for ANY NYC location.
        Returns typed data: category, visit duration, hours (per weekday),
        admission cost, rating estimate, description, photo highlight,
        accessibility info.

        This is what makes the planner scalable beyond a hardcoded allowlist.
        """
        schema = {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "enum": [
                        "museum", "park", "landmark", "food", "shopping",
                        "entertainment", "neighborhood", "beach", "market", "other",
                    ],
                },
                "is_outdoor": {"type": "boolean"},
                "rainy_day_friendly": {
                    "type": "boolean",
                    "description": "True if this location is enjoyable during rain (indoor or covered)",
                },
                "wheelchair_accessible": {
                    "type": "boolean",
                    "description": "True if the location has step-free access",
                },
                "typical_visit_duration_minutes": {
                    "type": "integer",
                    "description": "Realistic average time visitors spend here (20-240)",
                },
                "rating_estimate": {
                    "type": "number",
                    "description": "0-5 scale; best estimate of typical visitor rating",
                },
                "description": {
                    "type": "string",
                    "description": "One sentence describing what visitors actually do here",
                },
                "estimated_admission_cost_usd": {
                    "type": "number",
                    "description": "Adult admission in USD. 0 for free locations.",
                },
                "photo_highlight": {
                    "type": "string",
                    "description": "The single best photo spot or iconic view at this location",
                },
                "operating_hours": {
                    "type": "object",
                    "description": "Hours per weekday. Use 'HH:MM-HH:MM' format or 'closed'.",
                    "properties": {
                        "monday":    {"type": "string"},
                        "tuesday":   {"type": "string"},
                        "wednesday": {"type": "string"},
                        "thursday":  {"type": "string"},
                        "friday":    {"type": "string"},
                        "saturday":  {"type": "string"},
                        "sunday":    {"type": "string"},
                    },
                    "required": ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"],
                    "additionalProperties": False,
                },
            },
            "required": [
                "category", "is_outdoor", "rainy_day_friendly", "wheelchair_accessible",
                "typical_visit_duration_minutes", "rating_estimate", "description",
                "estimated_admission_cost_usd", "photo_highlight", "operating_hours",
            ],
            "additionalProperties": False,
        }

        prompt = f"""You are an NYC tourism knowledge oracle. Return accurate, structured facts about a real NYC location.

Location: {name}
Address: {address or "unknown"}

Requirements:
- Use your best knowledge of this specific place in NYC (not a generic estimate).
- Operating hours: use actual posted hours if you know them. Format: "HH:MM-HH:MM" (24h) or "closed".
  - For places open 24/7, use "00:00-23:59".
  - If genuinely unknown, use a reasonable default for the category (e.g., museums 10:00-17:00).
- Admission: adult ticket price in USD. Parks/public landmarks = 0. Use current typical prices.
- typical_visit_duration_minutes: realistic average, not minimum. Museums 90-180, landmarks 30-60, parks 45-90.
- photo_highlight: one specific spot (e.g., "The Great Hall staircase" not "the building").
- description: single sentence; concrete, not marketing fluff.

Respond with the structured JSON only."""

        result = await self._chat(
            messages=[{"role": "user", "content": prompt}],
            json_schema=schema,
        )
        return result if isinstance(result, dict) else {}

    async def triage_locations(
        self,
        all_locations: list[dict],
        max_per_day: int,
        user_interests: list[str],
    ) -> dict:
        """
        When there are too many locations for one day,
        use LLM reasoning to select the best subset.
        """
        schema = {
            "type": "object",
            "properties": {
                "selected": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Names of selected locations for day 1",
                },
                "reasoning": {
                    "type": "string",
                    "description": "Brief explanation of the selection logic",
                },
                "multi_day": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "day": {"type": "integer"},
                            "locations": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "theme": {"type": "string"},
                        },
                        "required": ["day", "locations", "theme"],
                        "additionalProperties": False,
                    },
                    "description": "If multi-day is appropriate, suggest a multi-day grouping",
                },
            },
            "required": ["selected", "reasoning", "multi_day"],
            "additionalProperties": False,
        }

        locations_text = "\n".join(
            f"- {loc['name']} ({loc.get('category', 'unknown')}, "
            f"{loc.get('borough', 'unknown')})"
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

        return await self._chat(
            messages=[{"role": "user", "content": prompt}],
            json_schema=schema,
        )

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()


# Singleton
llm_service = LLMService()

"""
Weather service: fetches current/forecast weather data.
Primary: OpenWeatherMap API
Fallback: Skip weather gracefully
"""





logger = logging.getLogger(__name__)

# NYC coordinates
NYC_LAT = 40.7128
NYC_LON = -74.0060


class WeatherService:
    """Fetches weather data for NYC."""

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None
        self._cache: Optional[WeatherInfo] = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=10.0)
        return self._client

    async def get_current_weather(self) -> Optional[WeatherInfo]:
        """Get current weather for NYC."""
        if self._cache:
            return self._cache

        if not settings.has_weather:
            logger.info("No OpenWeatherMap API key — skipping weather")
            return None

        try:
            client = await self._get_client()
            resp = await client.get(
                "https://api.openweathermap.org/data/2.5/weather",
                params={
                    "lat": NYC_LAT,
                    "lon": NYC_LON,
                    "appid": settings.openweather_api_key,
                    "units": "imperial",
                },
            )
            resp.raise_for_status()
            data = resp.json()

            # Parse weather condition
            weather_main = data.get("weather", [{}])[0].get("main", "").lower()
            condition = self._map_condition(weather_main)

            weather = WeatherInfo(
                condition=condition,
                temperature_f=data.get("main", {}).get("temp", 70.0),
                description=data.get("weather", [{}])[0].get("description", ""),
                icon=data.get("weather", [{}])[0].get("icon", ""),
                humidity=data.get("main", {}).get("humidity"),
                wind_speed_mph=data.get("wind", {}).get("speed"),
            )

            self._cache = weather
            return weather

        except Exception as e:
            logger.warning(f"Weather API failed: {e}")
            return None

    def _map_condition(self, weather_main: str) -> WeatherCondition:
        """Map OpenWeatherMap condition to our enum."""
        mapping = {
            "clear": WeatherCondition.CLEAR,
            "clouds": WeatherCondition.CLOUDY,
            "rain": WeatherCondition.RAIN,
            "drizzle": WeatherCondition.RAIN,
            "thunderstorm": WeatherCondition.RAIN,
            "snow": WeatherCondition.SNOW,
            "extreme": WeatherCondition.EXTREME,
        }
        return mapping.get(weather_main, WeatherCondition.CLOUDY)

    def get_weather_recommendation(self, weather: WeatherInfo) -> str:
        """Generate a weather-aware recommendation."""
        if weather.condition == WeatherCondition.RAIN:
            return "🌧️ Rainy day — we've prioritized indoor locations where possible."
        elif weather.condition == WeatherCondition.SNOW:
            return "❄️ Snow expected — dress warmly and allow extra transit time."
        elif weather.condition == WeatherCondition.EXTREME:
            return "⚠️ Extreme weather alert — consider rescheduling outdoor activities."
        elif weather.temperature_f > 90:
            return "🌡️ Hot day — stay hydrated and take advantage of air-conditioned venues."
        elif weather.temperature_f < 32:
            return "🥶 Freezing temperatures — bundle up and limit outdoor exposure."
        else:
            return f"☀️ {weather.description.title()} — {weather.temperature_f:.0f}°F. Great day for exploring!"

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()


# Singleton
weather_service = WeatherService()

"""
Pipeline: orchestrates the full flow from raw location names to a complete day plan.

Flow: Input → Geocode → Places → Transit Matrix → Optimize → Schedule → Narrate → Output
"""




logger = logging.getLogger(__name__)


async def run_pipeline(request: PlanRequest) -> PlanResponse:
    """
    Execute the full planning pipeline.

    Steps:
    1. Geocode all location names → coordinates + addresses
    2. Fetch place details → hours, categories, ratings
    3. Build transit time matrix between all locations
    4. Handle triage if too many locations for one day
    5. Optimize route order (TSP solver)
    6. Schedule with time windows
    7. Add weather awareness
    8. Generate LLM narrative
    9. Insert meal suggestions
    10. Return complete plan
    """
    start_time = time_module.time()
    preferences = request.preferences
    transit_source = "haversine_estimate"

    # ─── Step 1: Geocode all locations ────────────────────────────────────────
    logger.info(f"Step 1: Geocoding {len(request.locations)} locations...")
    resolved_locations: list[Location] = []

    for loc_name in request.locations:
        geo_data = await geocoding_service.geocode(loc_name)
        loc = Location(
            name=loc_name,
            address=geo_data.get("address", ""),
            coordinates=Coordinates(
                lat=geo_data["lat"],
                lng=geo_data["lng"],
            ),
            borough=geo_data.get("borough"),
            place_id=geo_data.get("place_id"),
        )
        resolved_locations.append(loc)
        if geo_data.get("source") == "google_maps":
            transit_source = "google_maps"

    logger.info(f"  Geocoded {len(resolved_locations)} locations")

    # ─── Step 2: Fetch place details (LLM-enriched for unknown locations) ────
    logger.info("Step 2: Fetching place details...")

    # Fetch all enrichments concurrently — big win for unknown locations
    # because each LLM call is ~1s and we'd otherwise block serially.
    enrichment_tasks = [
        places_service.get_place_details(loc.name, loc.place_id, loc.address)
        for loc in resolved_locations
    ]
    enrichment_results = await asyncio.gather(*enrichment_tasks, return_exceptions=True)

    for loc, details in zip(resolved_locations, enrichment_results):
        if isinstance(details, Exception):
            logger.warning(f"Enrichment failed for {loc.name}: {details}")
            continue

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

        # Set operating hours
        hours_data = details.get("hours", {})
        loc.operating_hours = {}
        for day_key, hours_obj in hours_data.items():
            if isinstance(hours_obj, OperatingHours):
                loc.operating_hours[day_key] = hours_obj
            elif isinstance(hours_obj, dict):
                loc.operating_hours[day_key] = OperatingHours(**hours_obj)

        if details.get("description"):
            loc.description = details["description"]

    # ─── Step 2b: Group size scaling ──────────────────────────────────────────
    # Larger groups move slower through museums, take longer at meals, have
    # trouble threading crowded landmarks. Scale visit durations accordingly.
    if preferences.group_size > 1:
        scale = 1.0 + min(0.4, 0.08 * (preferences.group_size - 1))  # cap at +40%
        for loc in resolved_locations:
            loc.typical_visit_duration_minutes = int(
                loc.typical_visit_duration_minutes * scale
            )
        logger.info(f"  Group size {preferences.group_size}: scaling visits by {scale:.2f}x")

    # ─── Step 2c: Accessibility filter ────────────────────────────────────────
    if preferences.accessibility_needs:
        inaccessible = [
            l.name for l in resolved_locations
            if l.wheelchair_accessible is False
        ]
        if inaccessible:
            logger.warning(
                f"  Accessibility flag set; these may have limitations: {', '.join(inaccessible)}"
            )

    # ─── Step 2d: Rainy-day reordering ────────────────────────────────────────
    # If it's raining, prefer rainy_day_friendly locations early in the day
    # so outdoor stops can be dropped last if time runs short.

    # ─── Step 3: Handle starting location ─────────────────────────────────────
    if preferences.starting_location:
        logger.info(f"Step 3: Adding starting location: {preferences.starting_location}")
        start_geo = await geocoding_service.geocode(preferences.starting_location)
        start_loc = Location(
            name=preferences.starting_location,
            address=start_geo.get("address", ""),
            coordinates=Coordinates(lat=start_geo["lat"], lng=start_geo["lng"]),
            borough=start_geo.get("borough"),
            typical_visit_duration_minutes=0,  # Don't spend time at start
        )
        resolved_locations.insert(0, start_loc)

    # ─── Step 4: Weather check ────────────────────────────────────────────────
    logger.info("Step 4: Checking weather...")
    weather = await weather_service.get_current_weather()
    weather_note = ""
    if weather:
        weather_note = weather_service.get_weather_recommendation(weather)
        logger.info(f"  Weather: {weather_note}")

        # If raining/snowing, front-load rain-friendly (indoor/covered) stops
        # so outdoor stops get trimmed first if the schedule overflows.
        if weather.condition.value in ("rain", "snow", "extreme"):
            resolved_locations.sort(key=lambda l: (not l.rainy_day_friendly, l.is_outdoor))

    # ─── Step 5: Triage if too many locations ─────────────────────────────────
    max_per_day = settings.max_locations_per_day
    all_triaged: list[TriagedLocation] = []
    multi_day_plans: list[DayPlan] = []

    if len(resolved_locations) > max_per_day and preferences.multi_day:
        logger.info(f"Step 5: Multi-day planning for {len(resolved_locations)} locations...")
        # Use LLM to intelligently group locations into days
        if settings.has_llm:
            triage_result = await llm_service.triage_locations(
                all_locations=[
                    {
                        "name": l.name,
                        "category": l.category.value if l.category else "other",
                        "borough": l.borough.value if l.borough else "unknown",
                    }
                    for l in resolved_locations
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
                            transit_source=transit_source,
                            weather=weather,
                        )
                        day_plan.title = day_group.get("theme", day_plan.title)
                        multi_day_plans.append(day_plan)

    if not multi_day_plans:
        # Single day: triage excess locations
        if len(resolved_locations) > max_per_day:
            logger.info(f"Step 5: Triaging {len(resolved_locations)} locations to {max_per_day}...")
            # Keep first max_per_day, triage the rest
            # The optimizer will handle subset selection
            pass

        day_plan = await _build_single_day(
            locations=resolved_locations,
            preferences=preferences,
            day_number=1,
            transit_source=transit_source,
            weather=weather,
        )
        multi_day_plans = [day_plan]

    # ─── Step 6: Generate LLM narrative ───────────────────────────────────────
    logger.info("Step 6: Generating narrative...")
    for day_plan in multi_day_plans:
        if settings.has_llm and day_plan.stops:
            try:
                narrative = await llm_service.generate_day_narrative(
                    stops=[
                        {
                            "name": s.location.name,
                            "arrival": s.arrival_time,
                            "departure": s.departure_time,
                            "category": s.location.category.value if s.location.category else "other",
                        }
                        for s in day_plan.stops
                        if not s.is_meal_stop
                    ],
                    title=day_plan.title,
                )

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
            except Exception as e:
                logger.warning(f"Narrative generation failed: {e}")

    # ─── Step 7: Add meal suggestions ─────────────────────────────────────────
    logger.info("Step 7: Adding meal suggestions...")
    for day_plan in multi_day_plans:
        if (
            settings.has_llm
            and preferences.meal_preferences.include_meals
            and day_plan.stops
        ):
            try:
                meals = await llm_service.suggest_meals(
                    stops=[
                        {"name": s.location.name, "arrival": s.arrival_time}
                        for s in day_plan.stops
                    ],
                    preferences={
                        "cuisine_preferences": preferences.meal_preferences.cuisine_preferences,
                        "budget": preferences.meal_preferences.budget or "$$",
                    },
                    exclude_names=request.locations,
                )
                day_plan = scheduler.insert_meals(day_plan, meals)
            except Exception as e:
                logger.warning(f"Meal suggestion failed: {e}")

        # Add weather info
        if weather:
            day_plan.weather = weather

        # ─── Final validation: guarantee no time overlaps, trim past end_time ──
        day_plan = scheduler.validate_and_fix_schedule(
            day_plan, end_time=preferences.end_time
        )

        # ─── Cost & walking aggregation ───────────────────────────────────────
        group_size = max(1, preferences.group_size)
        day_plan.group_size = group_size

        admission_total = 0.0
        meal_total = 0.0
        transit_total = 0.0
        walking_km = 0.0

        for stop in day_plan.stops:
            if stop.is_meal_stop:
                # meal cost is already per-person — scale by group
                stop.estimated_cost_usd = stop.estimated_cost_usd * group_size
                meal_total += stop.estimated_cost_usd
            else:
                per_person = stop.location.estimated_admission_cost_usd or 0.0
                stop.estimated_cost_usd = per_person * group_size
                admission_total += stop.estimated_cost_usd

            # Transit cost: subway $2.90/person, rideshare ~$3/km (shared across group), walk free
            leg = stop.transit_to_next
            if leg:
                if leg.mode == TransitMode.SUBWAY:
                    transit_total += 2.90 * group_size
                elif leg.mode == TransitMode.RIDESHARE:
                    transit_total += max(12.0, 3.0 * leg.distance_km) + (1.5 * max(0, group_size - 1))
                elif leg.mode == TransitMode.BUS:
                    transit_total += 2.90 * group_size
                if leg.mode == TransitMode.WALK:
                    walking_km += leg.distance_km

        day_plan.total_estimated_cost_usd = round(admission_total + meal_total + transit_total, 2)
        day_plan.total_walking_km = round(walking_km, 2)

        # Accessibility summary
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
                day_plan.accessibility_notes = "All scheduled stops appear to have step-free access."

    # ─── Build response ───────────────────────────────────────────────────────
    elapsed = time_module.time() - start_time
    total_scheduled = sum(
        len([s for s in dp.stops if not s.skipped])
        for dp in multi_day_plans
    )
    total_triaged = sum(
        len(dp.triaged_locations) for dp in multi_day_plans
    )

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

    return PlanResponse(days=multi_day_plans, metadata=metadata)


async def _build_single_day(
    locations: list[Location],
    preferences: UserPreferences,
    day_number: int,
    transit_source: str,
    weather: Optional[object] = None,
) -> DayPlan:
    """Build a single day plan from a list of locations."""

    # Build transit matrix
    loc_data = [
        {
            "name": loc.name,
            "coordinates": loc.coordinates,
        }
        for loc in locations
        if loc.coordinates
    ]

    transit_matrix = await routing_service.build_transit_matrix(
        loc_data, preferences.transit_thresholds
    )

    # Determine start index
    start_index = 0 if preferences.starting_location else None

    # Determine max locations per day
    max_locs = settings.max_locations_per_day

    # Optimize route
    route_order = optimizer.optimize(
        transit_matrix=transit_matrix,
        start_index=start_index,
        max_locations=max_locs if len(locations) > max_locs else None,
    )

    # Schedule
    day_plan = scheduler.schedule(
        locations=locations,
        route_order=route_order,
        transit_matrix=transit_matrix,
        preferences=preferences,
    )
    day_plan.day_number = day_number

    return day_plan
