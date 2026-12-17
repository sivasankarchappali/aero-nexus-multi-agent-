"""External aviation & weather integrations with timeout, caching, and seed fallback."""

from aeronexus.integrations.opensky import OpenSkyClient
from aeronexus.integrations.schedules import FlightScheduleClient
from aeronexus.integrations.weather import WeatherClient

__all__ = ["OpenSkyClient", "FlightScheduleClient", "WeatherClient"]
