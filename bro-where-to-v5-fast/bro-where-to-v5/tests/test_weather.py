from modules.weather import (
    is_bad_weather, part_of_day, slot_weather, weather_severity, _build_parts,
)


def test_heavy_rain():
    forecast = {"rain_mm": 10, "rain_probability": 80, "weather_code": 61}
    assert is_bad_weather(forecast) is True


def test_clear_weather():
    forecast = {"rain_mm": 0, "rain_probability": 10, "weather_code": 0}
    assert is_bad_weather(forecast) is False


def test_thunderstorm():
    forecast = {"rain_mm": 2, "rain_probability": 30, "weather_code": 95}
    assert is_bad_weather(forecast) is True


def test_overcast_with_chance_of_rain_is_not_bad():
    # used to be flagged "bad" and forced an all-indoor plan
    f = {"rain_mm": 0, "rain_probability": 70, "weather_code": 3}
    assert weather_severity(f) == "iffy"
    assert is_bad_weather(f) is False


def test_light_drizzle_is_only_iffy():
    assert weather_severity({"rain_mm": 0.2, "rain_probability": 20, "weather_code": 51}) == "iffy"


def test_part_of_day():
    assert part_of_day("09:00") == "morning"
    assert part_of_day("14:30") == "afternoon"
    assert part_of_day("19:30") == "evening"


def test_rainy_afternoon_only():
    hourly = {
        "time": [f"2026-11-27T{h:02d}:00" for h in range(24)],
        "weather_code": [0] * 12 + [65] * 5 + [0] * 7,
        "precipitation": [0] * 12 + [3] * 5 + [0] * 7,
        "precipitation_probability": [5] * 12 + [90] * 5 + [5] * 7,
    }
    parts = _build_parts(hourly, "2026-11-27")
    assert parts["morning"]["severity"] == "good"
    assert parts["afternoon"]["severity"] == "bad"
    assert parts["evening"]["severity"] == "good"
    forecast = {"parts": parts, "weather_code": 0}
    assert weather_severity(slot_weather(forecast, "14:30")) == "bad"
    assert weather_severity(slot_weather(forecast, "09:00")) == "good"
