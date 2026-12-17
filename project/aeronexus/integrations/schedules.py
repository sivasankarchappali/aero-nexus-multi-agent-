"""Flight schedule external API adapter with timeout, caching, and seed fallback."""

from __future__ import annotations

from typing import Any

import requests

from aeronexus.integrations.cache import TTLCache
from aeronexus.models import Flight


class FlightScheduleClient:
    """Fetches external flight schedules or falls back cleanly to simulated DB flights."""

    def __init__(
        self,
        api_url: str = "",
        api_key: str = "",
        timeout_seconds: float = 4.0,
        cache_ttl_seconds: int = 120,
        cache: TTLCache | None = None,
    ) -> None:
        self.api_url = api_url.strip()
        self.api_key = api_key.strip()
        self.timeout_seconds = timeout_seconds
        self.cache = cache or TTLCache(default_ttl_seconds=cache_ttl_seconds)

    def get_schedules(
        self,
        airport_code: str | None = None,
        fallback_flights: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        code = airport_code.upper() if airport_code else "ALL"
        cache_key = f"schedules:{code}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return {**cached, "source": "cache"}

        if not self.api_url:
            fallback = self._build_seed_fallback(
                airport_code,
                "FLIGHT_SCHEDULE_API_URL not configured; using simulated digital twin.",
                fallback_flights=fallback_flights,
            )
            self.cache.set(cache_key, fallback)
            return fallback

        params: dict[str, str] = {}
        if airport_code:
            params["dep_iata"] = code
        if self.api_key:
            params["access_key"] = self.api_key

        try:
            resp = requests.get(self.api_url, params=params, timeout=self.timeout_seconds)
            resp.raise_for_status()
            payload = resp.json()
            raw_items = payload.get("data") if isinstance(payload, dict) else payload
            if not isinstance(raw_items, list):
                raise ValueError("Unexpected schedule API response format")

            items = []
            for row in raw_items[:20]:
                items.append(
                    {
                        "flight_number": row.get("flight", {}).get("iata")
                        or row.get("flight_number", "N/A"),
                        "origin_code": row.get("departure", {}).get("iata")
                        or row.get("origin_code", ""),
                        "destination_code": row.get("arrival", {}).get("iata")
                        or row.get("destination_code", ""),
                        "status": row.get("flight_status") or row.get("status", "scheduled"),
                        "is_simulated": False,
                    }
                )
            result = {
                "airport_code": code,
                "flights": items,
                "source": "live",
                "is_simulated": False,
                "error": None,
            }
            self.cache.set(cache_key, result)
            return result
        except Exception as exc:
            fallback = self._build_seed_fallback(
                airport_code, str(exc), fallback_flights=fallback_flights
            )
            self.cache.set(cache_key, fallback)
            return fallback

    def _build_seed_fallback(
        self,
        airport_code: str | None,
        reason: str,
        fallback_flights: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if fallback_flights is not None:
            if airport_code:
                code = airport_code.upper()
                flights = [
                    f
                    for f in fallback_flights
                    if f.get("origin_code") == code or f.get("destination_code") == code
                ]
            else:
                flights = list(fallback_flights)
        else:
            query = Flight.query
            if airport_code:
                code = airport_code.upper()
                query = query.filter((Flight.origin_code == code) | (Flight.destination_code == code))
            flights = [f.to_dict() for f in query.order_by(Flight.scheduled_dep.asc()).all()]
        return {
            "airport_code": airport_code.upper() if airport_code else "ALL",
            "flights": flights,
            "source": "simulated_fallback",
            "is_simulated": True,
            "error": reason,
        }
