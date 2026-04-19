"""
Weather service: fetches current weather from OpenWeatherMap, with a graceful
no-op fallback when the key is not set.
"""
from __future__ import annotations

import logging
from typing import Optional

import httpx

from models import WeatherCondition, WeatherInfo, settings

logger = logging.getLogger(__name__)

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
                    "lat": NYC_LAT, "lon": NYC_LON,
                    "appid": settings.openweather_api_key,
                    "units": "imperial",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            condition = self._map_condition(
                data.get("weather", [{}])[0].get("main", "").lower()
            )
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

    @staticmethod
    def _map_condition(weather_main: str) -> WeatherCondition:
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

    @staticmethod
    def get_weather_recommendation(weather: WeatherInfo) -> str:
        if weather.condition == WeatherCondition.RAIN:
            return "🌧️ Rainy day — we've prioritized indoor locations where possible."
        if weather.condition == WeatherCondition.SNOW:
            return "❄️ Snow expected — dress warmly and allow extra transit time."
        if weather.condition == WeatherCondition.EXTREME:
            return "⚠️ Extreme weather alert — consider rescheduling outdoor activities."
        if weather.temperature_f > 90:
            return "🌡️ Hot day — stay hydrated and take advantage of air-conditioned venues."
        if weather.temperature_f < 32:
            return "🥶 Freezing temperatures — bundle up and limit outdoor exposure."
        return f"☀️ {weather.description.title()} — {weather.temperature_f:.0f}°F. Great day for exploring!"

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()


weather_service = WeatherService()
