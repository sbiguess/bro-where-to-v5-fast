"""Rank places by the traveller's interests, fame and distance."""
from math import radians, sin, cos, sqrt, atan2

INTEREST_MAPPING = {
    "nature": ["park", "garden", "nature_reserve", "viewpoint", "beach", "peak", "waterfall"],
    "adventure": ["attraction", "theme_park", "sports_centre", "water_park", "camp_site"],
    "food": ["restaurant", "cafe", "fast_food", "food_court", "ice_cream"],
    "history": ["museum", "castle", "monument", "archaeological_site", "ruins", "fort", "memorial",
                "palace", "tomb", "city_gate"],
    "culture": ["place_of_worship", "artwork", "arts_centre", "theatre", "gallery"],
    "shopping": ["mall", "market", "marketplace", "department_store"],
    "photography": ["viewpoint", "attraction", "park", "artwork"],
    "nightlife": ["bar", "pub", "nightclub"],
    "indoor activities": ["museum", "cinema", "mall", "gallery", "aquarium", "theatre", "arts_centre"],
}


def haversine_km(lat1, lon1, lat2, lon2):
    """Great-circle distance between two points in km."""
    r = 6371.0
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * r * atan2(sqrt(a), sqrt(1 - a))


def score_place(place, interests, origin=None):
    """Higher = better: +10 per matching interest, + fame (well-known landmarks),
    minus a small distance penalty."""
    category = (place.get("category") or "").lower()
    score = 0.0
    for interest in interests:
        if category in INTEREST_MAPPING.get(interest.lower(), []):
            score += 10
    score += place.get("fame", 0)
    if origin:
        score -= min(haversine_km(origin[0], origin[1], place["lat"], place["lon"]) * 0.5, 15)
    return round(score, 2)


def rank_places(places, interests, origin=None):
    """Return places sorted best-first with 'score' and 'distance_km' added."""
    ranked = []
    for p in places:
        item = dict(p)
        item["score"] = score_place(p, interests, origin)
        item["distance_km"] = (
            round(haversine_km(origin[0], origin[1], p["lat"], p["lon"]), 2) if origin else None
        )
        ranked.append(item)
    return sorted(ranked, key=lambda x: x["score"], reverse=True)


def balanced_shortlist(places, interests, per_group=8, limit=30):
    """Best few places for EACH interest, so no single type (e.g. cafes) dominates.
    Expects `places` already ranked best-first."""
    chosen, seen = [], set()

    def add(place):
        if place["name"] not in seen and len(chosen) < limit:
            seen.add(place["name"])
            chosen.append(place)

    for interest in interests:
        values = INTEREST_MAPPING.get(interest.lower(), [])
        for place in [p for p in places if p.get("category") in values][:per_group]:
            add(place)
    for place in places:
        add(place)
    return chosen
