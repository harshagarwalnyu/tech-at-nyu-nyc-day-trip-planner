"""
Routing service: calculates transit times and distances between locations.
Primary: Google Maps Routes API. Fallback: haversine with NYC speed calibration.
"""
from __future__ import annotations

import asyncio
import logging
import math

import httpx

from models import (
    Coordinates,
    TransitLeg,
    TransitMatrix,
    TransitMode,
    TransitThresholds,
    settings,
)

logger = logging.getLogger(__name__)

NYC_TRANSIT_SPEEDS: dict[TransitMode, float] = {
    TransitMode.WALK: 3.0,      # mph — ~20 min/mile
    TransitMode.SUBWAY: 17.0,   # including wait + transfers
    TransitMode.RIDESHARE: 12.0,
    TransitMode.BUS: 8.0,
}

TRANSIT_OVERHEAD: dict[TransitMode, int] = {
    TransitMode.WALK: 0,
    TransitMode.SUBWAY: 8,      # walk to station + wait + walk out
    TransitMode.RIDESHARE: 5,
    TransitMode.BUS: 10,
}


class RoutingService:
    """Calculates transit times and distances between locations."""

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=15.0)
        return self._client

    def select_transit_mode(
        self,
        distance_miles: float,
        thresholds: TransitThresholds | None = None,
    ) -> TransitMode:
        t = thresholds or TransitThresholds()
        if distance_miles <= t.walk_max_miles:
            return TransitMode.WALK
        if distance_miles <= t.subway_max_miles:
            return TransitMode.SUBWAY
        return TransitMode.RIDESHARE

    def haversine_distance_miles(self, a: Coordinates, b: Coordinates) -> float:
        R = 3959.0
        lat1, lon1 = math.radians(a.lat), math.radians(a.lng)
        lat2, lon2 = math.radians(b.lat), math.radians(b.lng)
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        return R * 2 * math.asin(math.sqrt(h))

    def estimate_transit_time(self, distance_miles: float, mode: TransitMode) -> int:
        speed = NYC_TRANSIT_SPEEDS[mode]
        travel_minutes = (distance_miles / speed) * 60
        overhead = TRANSIT_OVERHEAD[mode]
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
        if settings.has_google_maps:
            try:
                result = await self._google_routes(
                    origin_coords, dest_coords, origin_name, dest_name, thresholds
                )
                if result:
                    return result
            except Exception as e:
                logger.warning(f"Google Routes API failed: {e}")

        return self._haversine_estimate(
            origin_name, dest_name, origin_coords, dest_coords, thresholds
        )

    async def _google_routes(
        self,
        origin: Coordinates,
        destination: Coordinates,
        origin_name: str,
        dest_name: str,
        thresholds: TransitThresholds | None = None,
    ) -> TransitLeg | None:
        client = await self._get_client()
        headers = {
            "X-Goog-Api-Key": settings.google_maps_api_key,
            "X-Goog-FieldMask": "routes.duration,routes.distanceMeters,routes.legs",
            "Content-Type": "application/json",
        }
        body = {
            "origin": {"location": {"latLng": {"latitude": origin.lat, "longitude": origin.lng}}},
            "destination": {"location": {"latLng": {"latitude": destination.lat, "longitude": destination.lng}}},
            "travelMode": "TRANSIT",
            "computeAlternativeRoutes": False,
        }
        resp = await client.post(
            "https://routes.googleapis.com/directions/v2:computeRoutes",
            json=body, headers=headers,
        )
        resp.raise_for_status()
        data = resp.json()
        routes = data.get("routes", [])
        if not routes:
            return None

        route = routes[0]
        duration_seconds = int(route.get("duration", "0s").rstrip("s"))
        duration_minutes = max(1, round(duration_seconds / 60))
        distance_km = route.get("distanceMeters", 0) / 1000
        distance_miles = distance_km * 0.621371
        mode = self.select_transit_mode(distance_miles, thresholds)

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
        distance_miles = self.haversine_distance_miles(origin_coords, dest_coords)
        distance_km = distance_miles * 1.60934
        mode = self.select_transit_mode(distance_miles, thresholds)
        duration = self.estimate_transit_time(distance_miles, mode)

        emoji = {"walk": "🚶", "subway": "🚇", "rideshare": "🚗", "bus": "🚌"}.get(mode.value, "🚶")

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
        """Build a complete transit-time matrix between all locations."""
        n = len(locations)
        names = [loc["name"] for loc in locations]
        matrix: list[list[TransitLeg | None]] = [[None] * n for _ in range(n)]

        # Bounded concurrency keeps us under Google Maps QPS when a key is set.
        sem = asyncio.Semaphore(10)

        async def leg_for(i: int, j: int) -> tuple[int, int, TransitLeg]:
            async with sem:
                leg = await self.get_transit_leg(
                    origin_name=locations[i]["name"],
                    dest_name=locations[j]["name"],
                    origin_coords=locations[i]["coordinates"],
                    dest_coords=locations[j]["coordinates"],
                    thresholds=thresholds,
                )
            return i, j, leg

        tasks = [leg_for(i, j) for i in range(n) for j in range(n) if i != j]
        for i, j, leg in await asyncio.gather(*tasks):
            matrix[i][j] = leg

        return TransitMatrix(locations=names, matrix=matrix)

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()


routing_service = RoutingService()
