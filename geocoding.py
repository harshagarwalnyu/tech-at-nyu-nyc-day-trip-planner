"""
Geocoding service: resolves location names to coordinates and addresses via
Google Maps. No hardcoded landmark cache — if Google Maps is unavailable we
degrade to a best-effort "center of NYC" default rather than pretending to
know 20 specific places and silently breaking on the 21st.
"""
from __future__ import annotations

import logging
from typing import Optional

import httpx

from models import Borough, settings

logger = logging.getLogger(__name__)

_NYC_CENTER = {"lat": 40.7128, "lng": -74.0060}


class GeocodingError(RuntimeError):
    """Raised when geocoding fails and no fallback is safe to return."""


class GeocodingService:
    """Resolves location names to coordinates and addresses via Google Maps."""

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None
        self._cache: dict[str, dict] = {}

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=10.0)
        return self._client

    async def geocode(self, location_name: str) -> dict:
        """Geocode a location name → dict with lat/lng/address/borough/place_id/source."""
        cache_key = location_name.lower().strip()
        if cache_key in self._cache:
            return self._cache[cache_key]

        if settings.has_google_maps:
            try:
                result = await self._geocode_google(location_name)
                if result:
                    self._cache[cache_key] = result
                    return result
            except Exception as e:
                logger.warning(f"Google Maps geocoding failed for '{location_name}': {e}")

        # No-key / API-error path: mark as approximate. Pipeline surfaces this
        # via transit_data_source so the user knows the coords are untrusted.
        logger.warning(
            f"No geocoding result for '{location_name}' — using NYC center as placeholder. "
            "Set GOOGLE_MAPS_API_KEY for real coordinates."
        )
        result = {
            "lat": _NYC_CENTER["lat"],
            "lng": _NYC_CENTER["lng"],
            "address": f"{location_name}, New York, NY",
            "borough": None,
            "place_id": None,
            "source": "approximate",
        }
        self._cache[cache_key] = result
        return result

    async def _geocode_google(self, location_name: str) -> Optional[dict]:
        client = await self._get_client()
        params = {
            "address": f"{location_name}, New York City, NY",
            "key": settings.google_maps_api_key,
            "bounds": "40.4774|-74.2591|40.9176|-73.7004",
        }
        resp = await client.get(
            "https://maps.googleapis.com/maps/api/geocode/json",
            params=params,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") != "OK" or not data.get("results"):
            logger.warning(
                f"Google geocoding status={data.get('status')} for '{location_name}'"
            )
            return None

        result = data["results"][0]
        geo = result["geometry"]["location"]

        borough = None
        for component in result.get("address_components", []):
            if "sublocality_level_1" in component.get("types", []):
                try:
                    borough = Borough(component["long_name"])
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

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()


geocoding_service = GeocodingService()
