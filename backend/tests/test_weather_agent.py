from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.agents import tools
from app.core.database import Base
from app.models.system import User


class _Response:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def test_weather_tool_normalizes_forecast_and_risks(monkeypatch) -> None:
    payload = {
        "latitude": 33.16,
        "longitude": 115.62,
        "timezone": "Asia/Shanghai",
        "daily": {
            "time": ["2026-11-17", "2026-11-18"],
            "weather_code": [61, 0],
            "temperature_2m_max": [18, 22],
            "temperature_2m_min": [8, 9],
            "precipitation_sum": [12.5, 0],
            "precipitation_probability_max": [85, 5],
            "wind_speed_10m_max": [12, 35],
        },
    }
    monkeypatch.setattr(tools.settings, "weather_provider", "open_meteo")
    monkeypatch.setattr(
        tools.httpx,
        "get",
        lambda *args, **kwargs: _Response(payload),
    )
    tools._WEATHER_CACHE.clear()
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(
            username="operator",
            display_name="生产统计员",
            password_hash="unused",
            role="operator",
            status=1,
        )
        result = tools.get_weather_forecast(db, user, {"days": 2})
    data = result["data"]
    assert data["mode"] == "weather_forecast"
    assert data["source"] == "Open-Meteo"
    assert data["forecasts"][0]["precipitation_mm"] == 12.5
    assert data["forecasts"][0]["risk_level"] == "high"
    assert data["forecasts"][1]["risks"][0]["type"] == "wind"


def test_weather_tool_supports_amap_adcode(monkeypatch) -> None:
    payload = {
        "status": "1",
        "forecasts": [
            {
                "city": "太和县",
                "casts": [
                    {
                        "date": "2026-11-17",
                        "dayweather": "中雨",
                        "nightweather": "小雨",
                        "daytemp": "18",
                        "nighttemp": "10",
                        "daywind": "东北",
                        "daypower": "5",
                    }
                ],
            }
        ],
    }
    monkeypatch.setattr(tools.settings, "weather_provider", "amap")
    monkeypatch.setattr(tools.settings, "amap_weather_api_key", "test-key")
    monkeypatch.setattr(
        tools.httpx,
        "get",
        lambda *args, **kwargs: _Response(payload),
    )
    tools._WEATHER_CACHE.clear()
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(
            username="operator",
            display_name="生产统计员",
            password_hash="unused",
            role="operator",
            status=1,
        )
        result = tools.get_weather_forecast(db, user, {"days": 3})
    assert result["data"]["source"] == "高德天气"
    assert result["data"]["forecasts"][0]["weather"] == "中雨/小雨"
    assert result["data"]["forecasts"][0]["risk_level"] == "medium"
