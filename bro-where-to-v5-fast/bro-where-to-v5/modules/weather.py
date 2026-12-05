"""Current conditions and accurate forecasts via Open-Meteo (no API key).

Everything is requested for the exact destination coordinates in the destination's
own timezone. Each day also gets morning/afternoon/evening detail, so a rainy
afternoon doesn't ruin a whole day's plan."""
import requests

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"

# Moderate/heavy rain, heavy snow, storms -> outdoor plans are a bad idea
HEAVY_CODES = {63, 65, 66, 67, 73, 75, 77, 82, 85, 86, 95, 96, 99}
# Drizzle, light rain, light showers -> outdoor is fine with an umbrella
LIGHT_CODES = {51, 53, 55, 56, 57, 61, 71, 80, 81}

WEATHER_DESCRIPTIONS = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Depositing rime fog", 51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
    56: "Light freezing drizzle", 57: "Dense freezing drizzle", 61: "Slight rain", 63: "Moderate rain",
    65: "Heavy rain", 66: "Light freezing rain", 67: "Heavy freezing rain", 71: "Slight snow",
    73: "Moderate snow", 75: "Heavy snow", 77: "Snow grains", 80: "Slight rain showers",
    81: "Moderate rain showers", 82: "Violent rain showers", 85: "Slight snow showers",
    86: "Heavy snow showers", 95: "Thunderstorm", 96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}

PART_HOURS = {"morning": range(6, 12), "afternoon": range(12, 17), "evening": range(17, 22)}
SEVERITY_ORDER = {"good": 0, "iffy": 1, "bad": 2}


def describe_weather(code):
    return WEATHER_DESCRIPTIONS.get(code, "Unknown")


def weather_icon(code):
    if code == 0:
        return "☀️"
    if code == 1:
        return "🌤️"
    if code == 2:
        return "⛅"
    if code == 3:
        return "☁️"
    if code in (45, 48):
        return "🌫️"
    if code in (51, 53, 55, 56, 57, 80, 81, 82):
        return "🌦️"
    if code in (61, 63, 65, 66, 67):
        return "🌧️"
    if code in (71, 73, 75, 77, 85, 86):
        return "❄️"
    if code in (95, 96, 99):
        return "⛈️"
    return "🌡️"


def weather_severity(forecast):
    """'good', 'iffy' (showers possible - carry an umbrella) or 'bad' (heavy rain / storm)."""
    code = forecast.get("weather_code")
    rain_mm = forecast.get("rain_mm") or 0
    prob = forecast.get("rain_probability") or 0
    if code in HEAVY_CODES or rain_mm >= 8:
        return "bad"
    if code in LIGHT_CODES or prob >= 60 or rain_mm >= 2:
        return "iffy"
    return "good"


def is_bad_weather(forecast):
    """True only when outdoor plans really should be swapped for indoor ones."""
    return weather_severity(forecast) == "bad"


def part_of_day(time_str):
    """'09:00' -> 'morning', '14:30' -> 'afternoon', otherwise 'evening'."""
    try:
        hour = int(str(time_str)[:2])
    except ValueError:
        return "morning"
    if hour < 12:
        return "morning"
    if hour < 17:
        return "afternoon"
    return "evening"


def slot_weather(forecast, time_str):
    """Weather for the part of the day a stop happens in (falls back to the whole day)."""
    if not forecast:
        return {}
    return (forecast.get("parts") or {}).get(part_of_day(time_str)) or forecast


def _worst_code(codes):
    codes = [c for c in codes if c is not None]
    if not codes:
        return 0
    for c in codes:
        if c in HEAVY_CODES:
            return c
    for c in codes:
        if c in LIGHT_CODES:
            return c
    return max(codes)


def _build_parts(hourly, date):
    times = hourly.get("time", [])
    codes_all = hourly.get("weather_code", [])
    mm_all = hourly.get("precipitation", [])
    prob_all = hourly.get("precipitation_probability", [])
    parts = {}
    for name, hours in PART_HOURS.items():
        codes, rain_mm, prob = [], 0.0, 0
        for i, t in enumerate(times):
            if t[:10] == date and int(t[11:13]) in hours:
                codes.append(codes_all[i] if i < len(codes_all) else None)
                rain_mm += (mm_all[i] if i < len(mm_all) else 0) or 0
                prob = max(prob, (prob_all[i] if i < len(prob_all) else 0) or 0)
        part = {"weather_code": _worst_code(codes), "rain_mm": round(rain_mm, 1), "rain_probability": prob}
        part["summary"] = describe_weather(part["weather_code"])
        part["icon"] = weather_icon(part["weather_code"])
        part["severity"] = weather_severity(part)
        parts[name] = part
    return parts


def _col(daily, key, n):
    return daily.get(key) or [None] * n


def get_weather(lat, lon, days=7):
    """Return {'current', 'daily', 'hourly', 'timezone', 'source'} for the exact coordinates."""
    response = requests.get(
        WEATHER_URL,
        params={
            "latitude": lat, "longitude": lon,
            "current": ("temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,"
                        "weather_code,wind_speed_10m,wind_direction_10m,is_day"),
            "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code,wind_speed_10m",
            "daily": ("weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                      "precipitation_sum,sunrise,sunset,uv_index_max,wind_speed_10m_max"),
            "timezone": "auto", "forecast_days": max(1, min(days, 16)),
            "temperature_unit": "celsius", "wind_speed_unit": "kmh", "precipitation_unit": "mm",
        },
        timeout=25,
    )
    response.raise_for_status()
    payload = response.json()

    cur = payload.get("current", {})
    current = {
        "time": (cur.get("time") or "").replace("T", " "),
        "temperature": cur.get("temperature_2m"),
        "feels_like": cur.get("apparent_temperature"),
        "humidity": cur.get("relative_humidity_2m"),
        "precipitation": cur.get("precipitation"),
        "weather_code": cur.get("weather_code"),
        "summary": describe_weather(cur.get("weather_code")),
        "icon": weather_icon(cur.get("weather_code")),
        "wind_kmh": cur.get("wind_speed_10m"),
        "wind_direction": cur.get("wind_direction_10m"),
        "is_day": bool(cur.get("is_day", 1)),
    }

    daily, hourly = payload.get("daily", {}), payload.get("hourly", {})
    dates = daily.get("time", [])
    n = len(dates)
    forecasts = []
    for i, date in enumerate(dates):
        code = daily["weather_code"][i]
        forecast = {
            "date": date,
            "weather_code": code,
            "summary": describe_weather(code),
            "icon": weather_icon(code),
            "temp_max": daily["temperature_2m_max"][i],
            "temp_min": daily["temperature_2m_min"][i],
            "rain_probability": _col(daily, "precipitation_probability_max", n)[i] or 0,
            # precipitation_sum includes showers; rain_sum would miss them
            "rain_mm": _col(daily, "precipitation_sum", n)[i] or 0,
            "sunrise": _col(daily, "sunrise", n)[i],
            "sunset": _col(daily, "sunset", n)[i],
            "uv_index_max": _col(daily, "uv_index_max", n)[i],
            "wind_max_kmh": _col(daily, "wind_speed_10m_max", n)[i],
            "parts": _build_parts(hourly, date),
        }
        severity = weather_severity(forecast)
        for part in forecast["parts"].values():  # a heavy-rain afternoon makes it a bad day
            if SEVERITY_ORDER[part["severity"]] > SEVERITY_ORDER[severity]:
                severity = part["severity"]
        forecast["severity"] = severity
        forecasts.append(forecast)

    times = hourly.get("time", [])
    m = len(times)
    hourly_rows = [{
        "time": t.replace("T", " "),
        "temperature": _col(hourly, "temperature_2m", m)[i],
        "rain_probability": _col(hourly, "precipitation_probability", m)[i],
        "precipitation_mm": _col(hourly, "precipitation", m)[i],
        "summary": describe_weather(_col(hourly, "weather_code", m)[i]),
        "wind_kmh": _col(hourly, "wind_speed_10m", m)[i],
    } for i, t in enumerate(times)]

    return {"current": current, "daily": forecasts, "hourly": hourly_rows,
            "timezone": payload.get("timezone"), "source": "Open-Meteo"}
