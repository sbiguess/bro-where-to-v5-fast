"""Swap outdoor activities for indoor ones when the weather is bad."""
from modules.weather import is_bad_weather


def replan_day(day, forecast, places):
    activities = day.get("activities", [])

    if not (forecast.get("severity") == "bad" or is_bad_weather(forecast)):
        return {
            "changed": False,
            "message": "Weather looks suitable. No changes needed.",
            "activities": activities,
        }

    already_planned = {a.get("place") for a in activities}
    indoor_places = [
        p for p in places
        if p.get("indoor") and p.get("name") not in already_planned
        and p.get("category") not in ("hospital", "hotel")
    ]

    revised, indoor_index, changed = [], 0, False
    for activity in activities:
        if activity.get("type", "").lower() == "outdoor" and indoor_index < len(indoor_places):
            replacement = indoor_places[indoor_index]
            indoor_index += 1
            revised.append({
                "time": activity.get("time"),
                "place": replacement["name"],
                "reason": f"Moved indoors because of bad weather (replaces {activity.get('place')}).",
                "type": "indoor",
            })
            changed = True
        else:
            revised.append(activity)

    if changed:
        message = "Bad weather detected. Outdoor activities were replaced with indoor ones."
    else:
        message = "Bad weather detected, but no indoor alternatives were available."
    return {"changed": changed, "message": message, "activities": revised}
