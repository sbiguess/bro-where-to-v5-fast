import pytest
import requests

import modules.places as places
from modules.places import (
    build_query, element_to_place, english_name, google_maps_url, to_english,
)
from modules.routes import google_directions_url


def test_prefers_english_osm_name_and_creates_maps_link():
    element = {
        "type": "node", "lat": 19.0760, "lon": 72.8777,
        "tags": {"name": "मुंबई", "name:en": "Mumbai", "tourism": "attraction"},
    }
    place = element_to_place(element)
    assert place["name"] == "Mumbai"
    assert "google.com/maps" in place["google_maps_url"]


def test_google_maps_url_pins_exact_coordinates():
    url = google_maps_url("Gateway of India", 18.9220, 72.8347)
    assert url.endswith("query=18.922000,72.834700")


def test_google_maps_url_falls_back_to_name():
    assert "Gateway+of+India" in google_maps_url("Gateway of India")


def test_directions_url_has_waypoints():
    url = google_directions_url([(1, 2), (3, 4), (5, 6)], "Car")
    assert "origin=1.000000,2.000000" in url and "waypoints=3.000000,4.000000" in url
    assert google_directions_url([(1, 2)]) is None


def test_strips_local_script_from_mixed_names():
    assert to_english("Gateway of India (गेटवे ऑफ इंडिया)") == "Gateway of India"
    assert to_english("Café Coffee Day") == "Café Coffee Day"


def test_name_falls_back_to_latin_name_tag():
    assert english_name({"name": "ಮೈಸೂರು ಅರಮನೆ", "int_name": "Mysore Palace"}) == "Mysore Palace"


def test_query_caps_each_interest_separately_and_adds_famous_group():
    q = build_query(12.3, 76.6, [{"park"}, {"cafe"}], 5000, 25)
    assert q.count("out center 25") == 2          # one cap per interest, not one shared cap
    assert '["wikidata"]' in q and ".gF out center" in q


def test_famous_places_are_flagged():
    famous = element_to_place({"lat": 1, "lon": 2, "tags": {"name": "Big Fort", "historic": "fort", "wikidata": "Q1"}})
    plain = element_to_place({"lat": 1, "lon": 2, "tags": {"name": "Corner Cafe", "amenity": "cafe"}})
    assert famous["famous"] is True and plain["famous"] is False
    assert famous["fame"] > plain["fame"]


class FakeResponse:
    def __init__(self, elements):
        self._elements = elements

    def raise_for_status(self):
        pass

    def json(self):
        return {"elements": self._elements}


def test_run_overpass_falls_back_to_next_server(monkeypatch):
    calls = []

    def fake_post(url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            raise requests.exceptions.ReadTimeout("slow")
        return FakeResponse([{"id": 1}])

    monkeypatch.setattr(places.requests, "post", fake_post)
    assert places.run_overpass("q") == [{"id": 1}]
    assert len(calls) >= 2


def test_run_overpass_all_fail_gives_friendly_error(monkeypatch):
    def fake_post(url, **kwargs):
        raise requests.exceptions.ConnectTimeout("down")

    monkeypatch.setattr(places.requests, "post", fake_post)
    with pytest.raises(RuntimeError, match="try again"):
        places.run_overpass("q")


def test_search_places_dedupes_filters_radius_and_marks_indoor(monkeypatch):
    places._search_cached.cache_clear()
    elements = [
        {"lat": 12.0, "lon": 77.0, "tags": {"name": "City Museum", "tourism": "museum"}},
        {"lat": 12.001, "lon": 77.001, "tags": {"name": "City Museum", "tourism": "museum"}},
        {"center": {"lat": 12.002, "lon": 77.002}, "tags": {"name": "Green Park", "leisure": "park"}},
        {"lat": 20.0, "lon": 80.0, "tags": {"name": "Faraway Fort", "historic": "fort"}},
    ]
    monkeypatch.setattr(places, "run_overpass", lambda q: elements)
    result = places.search_places(12.0, 77.0, ["history", "nature"], 5000)
    assert sorted(p["name"] for p in result) == ["City Museum", "Green Park"]
    by_name = {p["name"]: p for p in result}
    assert by_name["City Museum"]["indoor"] is True and by_name["Green Park"]["indoor"] is False
