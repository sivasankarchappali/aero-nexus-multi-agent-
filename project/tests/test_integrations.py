"""Phase 1 tests: External API integrations (timeouts, caching, fallback to seed data)."""

from __future__ import annotations

import requests

from aeronexus.integrations.cache import TTLCache
from aeronexus.integrations.opensky import OpenSkyClient
from aeronexus.integrations.schedules import FlightScheduleClient
from aeronexus.integrations.weather import WeatherClient


class _DummyResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_opensky_live_and_cache(app, monkeypatch):
    calls = {"count": 0}

    def fake_get(url, params=None, timeout=None):
        calls["count"] += 1
        assert timeout == 3.0
        return _DummyResponse(
            {
                "states": [
                    ["800abc", "AN101   ", "India", 0, 0, 78.43, 17.24, 3000.0, False, 190.0]
                ]
            }
        )

    monkeypatch.setattr(requests, "get", fake_get)
    client = OpenSkyClient(timeout_seconds=3.0, cache=TTLCache(60))

    live = client.get_airport_telemetry("HYD")
    assert live["source"] == "live"
    assert live["is_simulated"] is False
    assert live["aircraft_count"] == 1
    assert live["aircraft"][0]["callsign"] == "AN101"

    cached = client.get_airport_telemetry("HYD")
    assert cached["source"] == "cache"
    assert calls["count"] == 1


def test_opensky_timeout_falls_back_to_seed(app, monkeypatch):
    def fake_timeout(url, params=None, timeout=None):
        raise requests.Timeout("timed out")

    monkeypatch.setattr(requests, "get", fake_timeout)
    client = OpenSkyClient(timeout_seconds=1.5, cache=TTLCache(60))
    res = client.get_airport_telemetry("BOM")
    assert res["source"] == "simulated_fallback"
    assert res["is_simulated"] is True
    assert res["aircraft_count"] > 0
    assert "timed out" in res["error"]


def test_schedule_client_unconfigured_and_live(app, monkeypatch):
    unconfigured = FlightScheduleClient(api_url="", cache=TTLCache(60))
    fallback = unconfigured.get_schedules("HYD")
    assert fallback["source"] == "simulated_fallback"
    assert fallback["is_simulated"] is True
    assert len(fallback["flights"]) > 0

    def fake_get(url, params=None, timeout=None):
        return _DummyResponse(
            {
                "data": [
                    {
                        "flight": {"iata": "6E401"},
                        "departure": {"iata": "HYD"},
                        "arrival": {"iata": "BOM"},
                        "flight_status": "active",
                    }
                ]
            }
        )

    monkeypatch.setattr(requests, "get", fake_get)
    live_client = FlightScheduleClient(
        api_url="https://api.example.com/flights", api_key="k", cache=TTLCache(60)
    )
    live = live_client.get_schedules("HYD")
    assert live["source"] == "live"
    assert live["flights"][0]["flight_number"] == "6E401"


def test_weather_client_live_cache_and_failure_fallback(app, monkeypatch):
    def fake_get(url, params=None, timeout=None):
        return _DummyResponse(
            {"current": {"temperature_2m": 31.2, "wind_speed_10m": 26.0, "weather_code": 63}}
        )

    monkeypatch.setattr(requests, "get", fake_get)
    client = WeatherClient(timeout_seconds=2.0, cache=TTLCache(60))
    live = client.get_airport_weather("BOM")
    assert live["source"] == "live"
    assert live["visibility_risk"] == "medium"
    assert live["condition"] == "Moderate rain"

    cached = client.get_airport_weather("BOM")
    assert cached["source"] == "cache"

    def fake_fail(url, params=None, timeout=None):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(requests, "get", fake_fail)
    client_fail = WeatherClient(timeout_seconds=2.0, cache=TTLCache(60))
    fallback = client_fail.get_airport_weather("VTZ")
    assert fallback["source"] == "simulated_fallback"
    assert fallback["is_simulated"] is True
