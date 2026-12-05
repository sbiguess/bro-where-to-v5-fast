from modules.replanner import replan_day


def test_replaces_outdoor_activity():
    day = {
        "day": 1,
        "activities": [
            {"time": "10:00", "place": "Waterfall", "reason": "Enjoy the scenery", "type": "outdoor"}
        ],
    }
    forecast = {"rain_mm": 15, "rain_probability": 90, "weather_code": 61}
    places = [{"name": "Local Museum", "lat": 12.0, "lon": 77.0, "indoor": True}]

    result = replan_day(day, forecast, places)

    assert result["changed"] is True
    assert result["activities"][0]["place"] == "Local Museum"


def test_no_change_in_good_weather():
    day = {
        "day": 1,
        "activities": [
            {"time": "10:00", "place": "Waterfall", "reason": "Enjoy the scenery", "type": "outdoor"}
        ],
    }
    forecast = {"rain_mm": 0, "rain_probability": 10, "weather_code": 0}

    result = replan_day(day, forecast, [])

    assert result["changed"] is False
