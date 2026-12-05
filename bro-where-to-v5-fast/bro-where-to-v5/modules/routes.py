"""Driving routes via the public OSRM server, plus Google Maps links."""
from urllib.parse import quote, quote_plus

import requests

OSRM_URL = "https://router.project-osrm.org/route/v1/driving"

GOOGLE_TRAVEL_MODES = {
    "Car": "driving",
    "Bike": "two-wheeler",
    "Public transport": "transit",
    "Walking": "walking",
}


def get_route(start, end):
    """start/end are dicts with 'lat' and 'lon'."""
    coordinates = f"{start['lon']},{start['lat']};{end['lon']},{end['lat']}"
    response = requests.get(
        f"{OSRM_URL}/{coordinates}",
        params={"overview": "full", "geometries": "geojson"},
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    if data.get("code") != "Ok" or not data.get("routes"):
        raise ValueError("Route could not be calculated.")
    route = data["routes"][0]
    return {
        "distance_km": round(route["distance"] / 1000, 2),
        "duration_min": round(route["duration"] / 60, 1),
        "geometry": route["geometry"]["coordinates"],  # [[lon, lat], ...]
    }


def google_maps_url(name, lat=None, lon=None):
    """Google Maps link. With coordinates it drops a pin on the exact spot
    (the documented `query=lat,lon` format), so it can never land on a random
    place with a similar name. Without coordinates it falls back to a name search."""
    if lat is not None and lon is not None:
        return f"https://www.google.com/maps/search/?api=1&query={float(lat):.6f},{float(lon):.6f}"
    return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(str(name))


def google_directions_url(points, travel_mode="Car"):
    """Multi-stop Google Maps route. `points` = [(lat, lon), ...] (needs 2+)."""
    if len(points) < 2:
        return None

    def fmt(p):
        return f"{float(p[0]):.6f},{float(p[1]):.6f}"

    url = (
        "https://www.google.com/maps/dir/?api=1"
        f"&origin={fmt(points[0])}&destination={fmt(points[-1])}"
        f"&travelmode={GOOGLE_TRAVEL_MODES.get(travel_mode, 'driving')}"
    )
    middle = points[1:-1][:8]  # Google allows a limited number of waypoints
    if middle:
        url += "&waypoints=" + quote("|".join(fmt(p) for p in middle), safe=",")
    return url
