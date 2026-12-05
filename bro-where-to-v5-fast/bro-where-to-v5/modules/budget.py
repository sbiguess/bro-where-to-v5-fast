"""Budget system: rough INR estimates for activities, food and local transport.

Estimates cover entry fees, meals and getting between stops. They do NOT include
accommodation or travel to the destination."""
from math import ceil

# Typical spend per person (INR) by place category
COST_PER_PERSON = {
    "restaurant": 450, "cafe": 250, "fast_food": 200, "food_court": 250, "ice_cream": 100,
    "bar": 600, "pub": 600, "nightclub": 900,
    "museum": 100, "gallery": 100, "aquarium": 400, "zoo": 150, "theme_park": 1200,
    "water_park": 900, "attraction": 150, "castle": 50, "fort": 50, "palace": 100,
    "monument": 20, "memorial": 0, "ruins": 20, "archaeological_site": 50, "tomb": 20,
    "city_gate": 0, "landmark": 30, "park": 0, "garden": 30, "nature_reserve": 100,
    "viewpoint": 0, "beach": 0, "peak": 0, "waterfall": 30, "camp_site": 300,
    "sports_centre": 300, "stadium": 100, "mall": 300, "market": 300, "marketplace": 300,
    "department_store": 400, "cinema": 250, "theatre": 300, "arts_centre": 100,
    "place_of_worship": 20, "artwork": 0,
}
DEFAULT_COST = 100
STYLE_MULTIPLIER = {"Budget": 0.7, "Luxury": 1.8}

SPEED_KMH = {"Car": 28, "Bike": 25, "Public transport": 16, "Walking": 4.5}
ROAD_FACTOR = 1.35  # straight-line distance -> typical road distance


def activity_cost_pp(category, style="Balanced"):
    """Estimated cost per person for one stop."""
    return round(COST_PER_PERSON.get(category, DEFAULT_COST) * STYLE_MULTIPLIER.get(style, 1.0))


def road_km(straight_km):
    return straight_km * ROAD_FACTOR


def travel_minutes(km_by_road, mode="Car"):
    return round(km_by_road / SPEED_KMH.get(mode, 28) * 60)


def transport_cost(km_by_road, mode="Car", people=1):
    """Total local transport cost for the whole group over one leg."""
    people = max(1, int(people))
    if mode == "Car":        # a cab fits 4
        return 14 * km_by_road * ceil(people / 4)
    if mode == "Bike":       # a rented bike fits 2
        return 5 * km_by_road * ceil(people / 2)
    if mode == "Public transport":
        return max(10, 3 * km_by_road) * people
    return 0.0               # walking


def daily_budget_pp(budget, people, days):
    """How much each person can spend per day."""
    if not budget:
        return None
    return budget / max(1, people) / max(1, days)


def build_summary(activity_total, transport_total, budget, people, days):
    people = max(1, int(people))
    total = round(activity_total + transport_total)
    return {
        "people": people,
        "days": days,
        "budget": budget,
        "activity_cost": round(activity_total),
        "transport_cost": round(transport_total),
        "total": total,
        "per_person": round(total / people),
        "remaining": round(budget - total) if budget else None,
        "within_budget": (total <= budget) if budget else None,
        "daily_budget_per_person": round(daily_budget_pp(budget, people, days) or 0),
    }
