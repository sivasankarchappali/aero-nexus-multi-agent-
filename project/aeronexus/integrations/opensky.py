"""OpenSky Network live aircraft telemetry client with caching and seed fallback."""

from __future__ import annotations

from typing import Any

import requests

from aeronexus.config import AIRPORTS_CONFIG
from aeronexus.integrations.cache import TTLCache
from aeronexus.models import Flight


class OpenSkyClient:
    """Fetches aircraft telemetry around HYD, BOM, VTZ from OpenSky Network."""

    def __init__(
        self,
        api_url: str = "https://opensky-network.org/api/states/all",
        timeout_seconds: float = 4.0,
        cache_ttl_seconds: int = 120,
        cache: TTLCache | None = None,
    ) -> None:
        self.api_url = api_url
        self.timeout_seconds = timeout_seconds
        self.cache = cache or TTLCache(default_ttl_seconds=cache_ttl_seconds)

    def get_airport_telemetry(
        self, airport_code: str, fallback_flights: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        code = airport_code.upper()
        meta = AIRPORTS_CONFIG.get(code)
        if not meta:
            raise ValueError(f"Unsupported airport code: {airport_code}")

        cache_key = f"opensky:{code}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return {**cached, "source": "cache"}

        params = {
            "lamin": round(meta.latitude - 1.2, 4),
            "lomin": round(meta.longitude - 1.2, 4),
            "lamax": round(meta.latitude + 1.2, 4),
            "lomax": round(meta.longitude + 1.2, 4),
        }

        try:
            resp = requests.get(self.api_url, params=params, timeout=self.timeout_seconds)
            resp.raise_for_status()
            payload = resp.json()
            states = payload.get("states") or []
            aircraft = []
            for row in states[:12]:
                aircraft.append(
                    {
                        "icao24": row[0],
                        "callsign": (row[1] or "").strip() or "N/A",
                        "origin_country": row[2],
                        "longitude": row[5],
                        "latitude": row[6],
                        "altitude_m": row[7],
                        "on_ground": bool(row[8]),
                        "velocity_ms": row[9],
                        "is_simulated": False,
                    }
                )
            result = {
                "airport_code": code,
                "aircraft_count": len(aircraft),
                "aircraft": aircraft,
                "source": "live",
                "is_simulated": False,
                "error": None,
            }
            self.cache.set(cache_key, result)
            return result
        except Exception as exc:
            fallback = self._build_seed_fallback(code, str(exc), fallback_flights=fallback_flights)
            self.cache.set(cache_key, fallback)
            return fallback

    def _build_seed_fallback(
        self,
        airport_code: str,
        error_reason: str,
        fallback_flights: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        meta = AIRPORTS_CONFIG[airport_code]
        if fallback_flights is not None:
            matching = [
                f
                for f in fallback_flights
                if f.get("origin_code") == airport_code or f.get("destination_code") == airport_code
            ][:8]
            aircraft = [
                {
                    "icao24": f.get("icao24", "800sim"),
                    "callsign": f.get("flight_number", "N/A"),
                    "origin_country": "India [SIMULATED]",
                    "longitude": round(meta.longitude + (idx * 0.04), 4),
                    "latitude": round(meta.latitude + (idx * 0.03), 4),
                    "altitude_m": 0.0 if f.get("origin_code") == airport_code else 8500.0,
                    "on_ground": f.get("origin_code") == airport_code,
                    "velocity_ms": 0.0 if f.get("origin_code") == airport_code else 225.0,
                    "is_simulated": True,
                }
                for idx, f in enumerate(matching)
            ]
        else:
            flights = (
                Flight.query.filter(
                    (Flight.origin_code == airport_code) | (Flight.destination_code == airport_code)
                )
                .limit(8)
                .all()
            )
            aircraft = [
                {
                    "icao24": f.icao24,
                    "callsign": f.flight_number,
                    "origin_country": "India [SIMULATED]",
                    "longitude": round(meta.longitude + (idx * 0.04), 4),
                    "latitude": round(meta.latitude + (idx * 0.03), 4),
                    "altitude_m": 0.0 if f.origin_code == airport_code else 8500.0,
                    "on_ground": f.origin_code == airport_code,
                    "velocity_ms": 0.0 if f.origin_code == airport_code else 225.0,
                    "is_simulated": True,
                }
                for idx, f in enumerate(flights)
            ]
        return {
            "airport_code": airport_code,
            "aircraft_count": len(aircraft),
            "aircraft": aircraft,
            "source": "simulated_fallback",
            "is_simulated": True,
            "error": error_reason,
        }
