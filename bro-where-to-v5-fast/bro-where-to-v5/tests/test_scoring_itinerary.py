import pytest

import modules.itinerary as it
from modules.itinerary import build_basic_itinerary, enrich_itinerary, parse_itinerary_json
from modules.scoring import balanced_shortlist, haversine_km, rank_places

GOOD = {"rain_mm": 0, "rain_probability": 5, "weather_code": 0, "temp_min": 20, "temp_max": 30, "summary": "Clear"}
RAINY = {"rain_mm": 20, "rain_probability": 90, "weather_code": 63, "temp_min": 20, "temp_max": 25, "summary": "Rain"}


def make_places():
    """A realistic mix - lots of cafes (like real OSM data) plus parks, forts and a museum."""
    items = [
        ("Lalbagh Park", "park", False, 12.950, 77.580, 12),
        ("Hill Viewpoint", "viewpoint", False, 12.955, 77.585, 0),
        ("Old Fort", "fort", False, 12.960, 77.590, 15),
        ("City Museum", "museum", True, 12.952, 77.582, 5),
        ("Art Gallery", "gallery", True, 12.953, 77.583, 0),
        ("Grand Mall", "mall", True, 12.951, 77.581, 0),
    ]
    places = [{"name": n, "category": c, "indoor": i, "lat": la, "lon": lo, "fame": f,
               "famous": f >= 12, "score": 10 + f} for n, c, i, la, lo, f in items]
    places += [{"name": f"Cafe {k}", "category": "cafe", "indoor": True, "lat": 12.95 + k / 1000,
                "lon": 77.58, "fame": 0, "famous": False, "score": 5} for k in range(10)]
    places += [{"name": "Spice Restaurant", "category": "restaurant", "indoor": True, "lat": 12.951,
                "lon": 77.581, "fame": 0, "famous": False, "score": 8}]
    return places


def test_haversine_zero():
    assert haversine_km(12.0, 77.0, 12.0, 77.0) == pytest.approx(0)


def test_rank_prefers_matching_interest():
    places = [
        {"name": "Cafe", "lat": 12.0, "lon": 77.0, "category": "cafe", "indoor": True},
        {"name": "Fort", "lat": 12.0, "lon": 77.0, "category": "fort", "indoor": False},
    ]
    assert rank_places(places, ["history"], (12.0, 77.0))[0]["name"] == "Fort"


def test_famous_places_rank_higher():
    places = [
        {"name": "Plain Park", "lat": 12.0, "lon": 77.0, "category": "park", "fame": 0},
        {"name": "Famous Park", "lat": 12.0, "lon": 77.0, "category": "park", "fame": 14},
    ]
    assert rank_places(places, ["nature"], (12.0, 77.0))[0]["name"] == "Famous Park"


def test_shortlist_is_not_dominated_by_cafes():
    ranked = sorted(make_places(), key=lambda p: p["score"], reverse=True)
    shortlist = balanced_shortlist(ranked, ["nature", "history", "food"], per_group=3, limit=8)
    assert sum(1 for p in shortlist if p["category"] == "cafe") <= 3
    assert any(p["category"] in ("park", "viewpoint") for p in shortlist)


def test_parse_json_with_code_fence():
    text = '```json\n{"days": [{"activities": [{"place": "A", "type": "Indoor"}]}]}\n```'
    data = parse_itinerary_json(text)
    assert data["days"][0]["day"] == 1
    assert data["days"][0]["activities"][0]["type"] == "indoor"


# ---------- smart offline planner ----------
def test_basic_itinerary_prefers_indoor_when_rainy():
    places = [
        {"name": "Park", "category": "park", "indoor": False},
        {"name": "Museum", "category": "museum", "indoor": True},
    ]
    result = build_basic_itinerary(places, 1, [RAINY])
    assert [a["place"] for a in result["days"][0]["activities"]] == ["Museum"]


def test_good_weather_gives_outdoor_sights_not_just_indoor():
    result = build_basic_itinerary(make_places(), 1, [GOOD])
    acts = result["days"][0]["activities"]
    assert sum(1 for a in acts if a["type"] == "outdoor") >= 2
    assert any(a["category"] in ("restaurant", "cafe") for a in acts)   # still gets a food stop
    assert acts[0]["type"] == "outdoor"                                  # morning sight is outdoors


def test_famous_landmark_is_planned():
    acts = build_basic_itinerary(make_places(), 1, [GOOD])["days"][0]["activities"]
    assert "Old Fort" in [a["place"] for a in acts] or "Lalbagh Park" in [a["place"] for a in acts]


def test_rain_only_in_afternoon_keeps_morning_outdoor():
    forecast = dict(GOOD)
    forecast["parts"] = {
        "morning": {"weather_code": 0, "rain_mm": 0, "rain_probability": 5},
        "afternoon": {"weather_code": 65, "rain_mm": 12, "rain_probability": 95},
        "evening": {"weather_code": 0, "rain_mm": 0, "rain_probability": 5},
    }
    acts = build_basic_itinerary(make_places(), 1, [forecast])["days"][0]["activities"]
    by_time = {a["time"]: a for a in acts}
    assert by_time["09:00"]["type"] == "outdoor"
    assert by_time["14:30"]["type"] == "indoor"


def test_no_place_repeats_across_days():
    result = build_basic_itinerary(make_places(), 3, [GOOD, GOOD, GOOD])
    names = [a["place"] for d in result["days"] for a in d["activities"]]
    assert len(names) == len(set(names))


def test_budget_limits_spending():
    places = make_places()
    rich = build_basic_itinerary(places, 1, [GOOD], budget=50000, people=2)
    tight = build_basic_itinerary(places, 1, [GOOD], budget=600, people=2)
    rich_cost = enrich_itinerary(rich, places, 2, "Car", "Balanced", 50000)["summary"]["activity_cost"]
    tight_cost = enrich_itinerary(tight, places, 2, "Car", "Balanced", 600)["summary"]["activity_cost"]
    assert tight_cost <= rich_cost


def test_enrich_adds_links_costs_and_summary():
    places = make_places()
    plan = build_basic_itinerary(places, 1, [GOOD], people=3, budget=20000)
    enrich_itinerary(plan, places, 3, "Car", "Balanced", 20000, [GOOD])
    act = plan["days"][0]["activities"][0]
    assert act["google_maps_url"].startswith("https://www.google.com/maps/")
    assert "cost_per_person" in act and "weather_icon" in act
    s = plan["summary"]
    assert s["people"] == 3 and s["total"] == s["activity_cost"] + s["transport_cost"]
    assert plan["days"][0]["route_url"].startswith("https://www.google.com/maps/dir/")


# ---------- Gemini ----------
def test_generate_parses_model_output(monkeypatch):
    monkeypatch.setattr(
        it, "_call_gemini",
        lambda prompt: '{"days": [{"activities": [{"time": "09:00", "place": "Fort", "type": "outdoor"}]}]}',
    )
    places = [{"name": "Fort", "category": "fort", "indoor": False}]
    weather = [{"summary": "Clear", "temp_min": 20, "temp_max": 30, "rain_probability": 0, "rain_mm": 0}]
    result = it.generate_itinerary("Mysuru", 1, 5000, ["history"], "Balanced", "Car", places, weather, 2)
    assert result["days"][0]["activities"][0]["place"] == "Fort"


def test_generate_drops_invented_places(monkeypatch):
    monkeypatch.setattr(
        it, "_call_gemini",
        lambda prompt: '{"days": [{"activities": [{"place": "Fort"}, {"place": "Totally Made Up Palace"}]}]}',
    )
    places = [{"name": "Fort", "category": "fort", "indoor": False}]
    weather = [{"summary": "Clear", "temp_min": 20, "temp_max": 30, "rain_probability": 0, "rain_mm": 0}]
    result = it.generate_itinerary("Mysuru", 1, 5000, ["history"], "Balanced", "Car", places, weather)
    assert [a["place"] for a in result["days"][0]["activities"]] == ["Fort"]


def test_prompt_includes_people_budget_and_weather_parts():
    weather = [dict(GOOD, parts={"morning": {"severity": "good"}, "afternoon": {"severity": "bad"}})]
    prompt = it.build_prompt("Mysuru", 1, 12000, ["nature"], "Balanced", "Car", make_places(), weather, 4)
    assert "Travellers: 4" in prompt and "INR 12000" in prompt and "afternoon: bad" in prompt


def test_missing_key_raises(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "YOUR_GEMINI_API_KEY")
    with pytest.raises(ValueError):
        it._call_gemini("hi")


def test_setting_strips_quotes_and_spaces(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", '  "abc123"  ')
    assert it._setting("GEMINI_API_KEY") == "abc123"
