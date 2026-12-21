"""Climate normals for a race beyond the forecast horizon (weather._fetch_climate)."""

import asyncio
from datetime import date, timedelta

import httpx

from app.services import weather


def _daily(mean: float, spread: float = 5.0) -> dict:
    """Two years of daily normals: ``mean`` from mid-August to early September, 0 °C on every other day."""
    times, means, maxs, mins, hum, wind = [], [], [], [], [], []
    d = date(2019, 1, 1)
    while d <= date(2020, 12, 31):
        late_aug = (d.month == 8 and d.day >= 15) or (d.month == 9 and d.day <= 5)
        t = mean if late_aug else 0.0
        times.append(d.isoformat())
        means.append(t)
        maxs.append(t + spread)
        mins.append(t - spread)
        hum.append(70.0)
        wind.append(4.0)
        d += timedelta(days=1)
    return {"daily": {"time": times, "temperature_2m_mean": means, "temperature_2m_max": maxs,
                      "temperature_2m_min": mins, "relative_humidity_2m_mean": hum, "wind_speed_10m_mean": wind}}


def test_climate_reads_the_daily_normals_around_the_race_date(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        return httpx.Response(200, json=_daily(17.0))

    monkeypatch.setattr(weather, "_transport", httpx.MockTransport(handler))
    out = asyncio.run(weather._fetch_climate(45.92, 6.87, date(2027, 8, 25)))
    # the API has no monthly aggregation: the daily series is asked for
    assert "monthly" not in seen and "temperature_2m_mean" in seen["daily"]
    assert out["source"] == "moyennes climatiques"
    assert out["temperature_c"] == 17.0
    assert out["heat_factor"] == weather.compute_heat_factor(17.0, 70.0)
    # the day's swing comes from the normals' max and min
    temps = out["hourly"]["temps"]
    assert max(temps) == 22.0 and min(temps) == 12.0


def test_climate_window_crosses_new_year():
    times = ["2019-12-30", "2020-01-03", "2020-06-01", "2020-12-28"]
    assert weather._climate_window(times, date(2027, 1, 2)) == [0, 1, 3]


def test_climate_failure_falls_back_to_the_rough_estimate(monkeypatch):
    monkeypatch.setattr(weather, "_transport", httpx.MockTransport(lambda r: httpx.Response(400, json={"error": True})))
    out = asyncio.run(weather._fetch_climate(45.92, 6.87, date(2027, 8, 25)))
    assert out["source"] == "estimation"
