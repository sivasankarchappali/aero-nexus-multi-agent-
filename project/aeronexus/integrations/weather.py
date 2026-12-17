"""Weather API client (Open-Meteo compatible) with timeout, caching, and seed fallback."""

from __future__ import annotations

from typing import Any

import requests

from aeronexus.config import AIRPORTS_CONFIG
from aeronexus.integrations.cache import TTLCache

_WMO_CODE_SUMMARY = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    80: "Rain showers",
    95: "Thunderstorm",
}

_SIMULATED_WEATHER = {
    "HYD": {"temp_c": 29.5, "wind_kmh": 14.0, "condition": "Partly cloudy [SIMULATED]", "visibility_risk": "low"},
    "BOM": {"temp_c": 30.8, "wind_kmh": 24.5, "condition": "Coastal crosswinds [SIMULATED]", "visibility_risk": "medium"},
    "VTZ": {"temp_c": 28.2, "wind_kmh": 18.0, "condition": "Humid scattered clouds [SIMULATED]", "visibility_risk": "low"},
}


class WeatherClient:
    """Fetches current weather for HYD, BOM, VTZ with timeout, TTL cache, and fallback."""

    def __init__(
        self,
        api_url: str = "https://api.open-meteo.com/v1/forecast",
        timeout_seconds: float = 4.0,
        cache_ttl_seconds: int = 120,
        cache: TTLCache | None = None,
    ) -> None:
        self.api_url = api_url
        self.timeout_seconds = timeout_seconds
        self.cache = cache or TTLCache(default_ttl_seconds=cache_ttl_seconds)

    def get_airport_weather(self, airport_code: str) -> dict[str, Any]:
        code = airport_code.upper()
        meta = AIRPORTS_CONFIG.get(code)
        if not meta:
            raise ValueError(f"Unsupported airport code: {airport_code}")

        cache_key = f"weather:{code}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return {**cached, "source": "cache"}

        params = {
            "latitude": meta.latitude,
            "longitude": meta.longitude,
            "current": "temperature_2m,wind_speed_10m,weather_code",
        }
        try:
            resp = requests.get(self.api_url, params=params, timeout=self.timeout_seconds)
            resp.raise_for_status()
            data = resp.json()
            current = data.get("current") or {}
            wmo = int(current.get("weather_code", 0))
            wind = float(current.get("wind_speed_10m", 0.0))
            risk = "high" if wmo >= 65 or wind >= 35 else ("medium" if wmo >= 45 or wind >= 22 else "low")
            result = {
                "airport_code": code,
                "temp_c": float(current.get("temperature_2m", 28.0)),
                "wind_kmh": wind,
                "weather_code": wmo,
                "condition": _WMO_CODE_SUMMARY.get(wmo, f"WMO code {wmo}"),
                "visibility_risk": risk,
                "source": "live",
                "is_simulated": False,
                "error": None,
            }
            self.cache.set(cache_key, result)
            return result
        except Exception as exc:
            sim = _SIMULATED_WEATHER[code]
            fallback = {
                "airport_code": code,
                "temp_c": sim["temp_c"],
                "wind_kmh": sim["wind_kmh"],
                "weather_code": None,
                "condition": sim["condition"],
                "visibility_risk": sim["visibility_risk"],
                "source": "simulated_fallback",
                "is_simulated": True,
                "error": str(exc),
            }
            self.cache.set(cache_key, fallback)
            return fallback
