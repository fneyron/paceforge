"""Climate normals for a race beyond the forecast horizon (weather._fetch_climate)."""

import asyncio
import logging
from datetime import date, timedelta

import httpx
import pytest

from app.services import weather


@pytest.fixture(autouse=True)
def _empty_cache():
    weather._CLIMATE_CACHE.clear()
    yield
    weather._CLIMATE_CACHE.clear()


def _daily(start: str, end: str, mean: float = 17.0, spread: float = 5.0) -> dict:
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    times = [(date.fromisoformat(start) + timedelta(days=i)).isoformat() for i in range(days)]
    return {"daily": {"time": times, "temperature_2m_mean": [mean] * days,
                      "temperature_2m_max": [mean + spread] * days, "temperature_2m_min": [mean - spread] * days,
                      "relative_humidity_2m_mean": [70.0] * days, "wind_speed_10m_mean": [4.0] * days}}


def test_climate_reads_short_daily_windows_on_sampled_years(monkeypatch):
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        asked.append((p["start_date"], p["end_date"]))
        return httpx.Response(200, json=_daily(p["start_date"], p["end_date"]))

    monkeypatch.setattr(weather, "_transport", httpx.MockTransport(handler))
    out = asyncio.run(weather._fetch_climate(45.92, 6.87, date(2027, 8, 25)))
    # one short request per sampled year (Open-Meteo counts long ranges as many calls)
    assert len(asked) == len(weather.CLIMATE_YEARS)
    assert all((date.fromisoformat(e) - date.fromisoformat(s)).days == 14 for s, e in asked)
    assert ("1992-08-18", "1992-09-01") in asked
    assert out["source"] == "moyennes climatiques"
    assert out["temperature_c"] == 17.0
    assert out["heat_factor"] == round(weather.compute_heat_factor(17.0, 70.0), 3)
    temps = out["hourly"]["temps"]
    assert max(temps) == 22.0 and min(temps) == 12.0
    # the normals are kept: a second plan at the same place and date asks nothing
    asked.clear()
    again = asyncio.run(weather._fetch_climate(45.92, 6.87, date(2028, 8, 25)))
    assert asked == [] and again["date"] == "2028-08-25" and again["temperature_c"] == 17.0


def test_climate_window_wraps_new_year(monkeypatch):
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.params
        asked.append(p["start_date"])
        return httpx.Response(200, json=_daily(p["start_date"], p["end_date"]))

    monkeypatch.setattr(weather, "_transport", httpx.MockTransport(handler))
    asyncio.run(weather._fetch_climate(45.92, 6.87, date(2027, 1, 2)))
    assert "1991-12-26" in asked


def test_open_meteo_quota_is_a_warning_and_falls_back(monkeypatch, caplog):
    monkeypatch.setattr(weather, "_transport", httpx.MockTransport(lambda r: httpx.Response(429, json={"error": True})))
    with caplog.at_level(logging.WARNING, logger=weather.logger.name):
        out = asyncio.run(weather._fetch_climate(45.92, 6.87, date(2027, 8, 25)))
    assert out["source"] == "estimation"
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert weather._CLIMATE_CACHE == {}


def test_refused_request_is_an_error(monkeypatch, caplog):
    monkeypatch.setattr(weather, "_transport", httpx.MockTransport(lambda r: httpx.Response(400, json={"error": True})))
    with caplog.at_level(logging.WARNING, logger=weather.logger.name):
        out = asyncio.run(weather._fetch_climate(45.92, 6.87, date(2027, 8, 25)))
    assert out["source"] == "estimation"
    assert [r for r in caplog.records if r.levelno >= logging.ERROR]
