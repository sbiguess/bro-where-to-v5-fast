"""English-first geocoding and place discovery using OpenStreetMap."""
import hashlib
import json
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from functools import lru_cache
from pathlib import Path

import requests

try:
    from unidecode import unidecode
except ImportError:  # optional: only used to romanise names that exist in a local script only
    unidecode = None

from modules.routes import google_maps_url  # re-exported for the rest of the app
from modules.scoring import INTEREST_MAPPING, haversine_km

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
# Public Overpass servers are often busy, so we try several in turn.
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
HEADERS = {
    "User-Agent": "BroWhereTo/2.0 (student travel planner; contact via project README)",
    "Accept-Language": "en,en-US;q=0.9",
}
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 25          # a server silent this long is not going to answer
HEDGE_DELAY = 4            # start the next mirror if the current one is silent for this long
QUERY_TIMEOUT = 20         # Overpass-side limit; small queries get scheduled sooner
MAX_PARALLEL = 3           # public servers allow only a few slots per IP, so stay polite
CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"
CACHE_TTL = 7 * 24 * 3600  # map data barely changes: reuse a result for a week

OSM_KEYS = ["tourism", "leisure", "amenity", "historic", "shop", "natural", "waterway"]
INDOOR_CATEGORIES = {
    "museum", "mall", "department_store", "cafe", "restaurant", "fast_food",
    "library", "cinema", "theatre", "gallery", "aquarium", "arts_centre",
    "nightclub", "bar", "pub", "supermarket", "community_centre", "food_court",
    "hospital", "hotel",
}
ALL_KNOWN_VALUES = {v for values in INTEREST_MAPPING.values() for v in values}
FAMOUS_FAME = 12  # fame score at/above which a place counts as a famous landmark


# ---------------- English-only names ----------------
def is_latin(text):
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and all("LATIN" in unicodedata.name(c, "") for c in letters)


def _is_foreign_char(c):
    """True for letters or combining marks that are not Latin (e.g. Devanagari vowel signs)."""
    if "\u0300" <= c <= "\u036f":  # accents on Latin letters are fine
        return False
    if c.isalpha():
        return "LATIN" not in unicodedata.name(c, "")
    return unicodedata.category(c).startswith("M")


def to_english(text):
    """Latin-letter version of a name, or None.
    'Gateway of India (गेटवे ऑफ इंडिया)' -> 'Gateway of India'.
    Local-script-only names are romanised when the optional Unidecode package is installed."""
    text = (text or "").strip()
    if not text:
        return None
    if is_latin(text) and not any(_is_foreign_char(c) for c in text):
        return text
    kept = "".join(c for c in text if not _is_foreign_char(c))
    kept = re.sub(r"[(\[]\s*[)\]]", "", kept)
    kept = " ".join(kept.split()).strip(" -/,|()[]")
    if len(kept) >= 3 and is_latin(kept):
        return kept
    if unidecode:
        romanised = " ".join(unidecode(text).split()).title()
        if len(romanised) >= 3:
            return romanised
    return None


def english_name(tags, fallback=""):
    """Best English name from OSM tags ('' if there isn't one)."""
    for key in ("name:en", "official_name:en", "int_name", "name:latin", "alt_name:en",
                "name", "official_name", "alt_name"):
        name = to_english(tags.get(key, ""))
        if name:
            return name
    return to_english(fallback) or ""


# ---------------- geocoding ----------------
def geocode_location(location):
    """Resolve a destination; English labels, and the best match for what was typed."""
    response = requests.get(
        NOMINATIM_URL,
        params={
            "q": location, "format": "jsonv2", "limit": 5,
            "addressdetails": 1, "namedetails": 1, "accept-language": "en",
        },
        headers=HEADERS,
        timeout=20,
    )
    response.raise_for_status()
    results = response.json()
    if not results:
        raise ValueError(f"Location not found: {location}")

    query_words = set(location.casefold().replace(",", " ").split())

    def relevance(result):
        tags = result.get("namedetails", {})
        address = result.get("address", {})
        candidate = " ".join([
            english_name(tags, result.get("name", "")),
            address.get("city", ""), address.get("town", ""),
            address.get("state", ""), address.get("country", ""),
        ]).casefold()
        overlap = sum(word in candidate for word in query_words)
        return (overlap, float(result.get("importance", 0)))

    result = max(results, key=relevance)
    address = result.get("address", {})
    name = english_name(result.get("namedetails", {}), result.get("name", ""))
    if not name:
        name = next((address.get(k) for k in ("city", "town", "village", "county", "state")
                     if address.get(k)), location)
    parts = [name]
    for key in ("state", "country"):
        value = address.get(key)
        if value and value.casefold() != name.casefold() and value not in parts:
            parts.append(value)
    lat, lon = float(result["lat"]), float(result["lon"])
    return {
        "name": ", ".join(parts),
        "short": name,
        "lat": lat,
        "lon": lon,
        "google_maps_url": google_maps_url(name, lat, lon),
        "osm_display_name": result.get("display_name", ""),
    }


# ---------------- Overpass ----------------
def _query_server(url, query):
    response = requests.post(url, data={"data": query}, headers=HEADERS,
                             timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
    response.raise_for_status()
    return response.json().get("elements", [])


def run_overpass(query):
    """Run an Overpass query without hammering the public servers.

    One mirror at a time is asked. The next is only started when the current one fails or
    stays silent for HEDGE_DELAY seconds (so at most 2 are in flight), and the first good
    answer wins and cancels the rest."""
    errors, pending, urls = [], {}, list(OVERPASS_URLS)
    pool = ThreadPoolExecutor(max_workers=len(urls))
    start_next = True                      # start a mirror now?
    try:
        while urls or pending:
            if urls and start_next and len(pending) < 2:
                url = urls.pop(0)
                pending[pool.submit(_query_server, url, query)] = url
            start_next = False
            done, _ = wait(pending, timeout=HEDGE_DELAY, return_when=FIRST_COMPLETED)
            for fut in done:
                url = pending.pop(fut)
                try:
                    return fut.result()
                except (requests.RequestException, ValueError) as exc:
                    errors.append(f"{url.split('/')[2]}: {type(exc).__name__}")
                    start_next = True      # one failed: bring in the next mirror straight away
            if not done:
                start_next = True          # silent for HEDGE_DELAY: hedge with the next mirror
        raise RuntimeError(
            "All map servers are busy or not responding (" + "; ".join(errors) + "). "
            "Wait a minute and try again, or lower the search radius."
        )
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def run_overpass_cached(query):
    """run_overpass with a small on-disk cache: a repeat search is instant, and a search still
    works from a saved copy when every server is down."""
    path = CACHE_DIR / (hashlib.sha1(query.encode()).hexdigest() + ".json")
    stale = None
    try:
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - saved["time"] < CACHE_TTL:
                return saved["elements"]
            stale = saved["elements"]
    except (OSError, ValueError, KeyError):
        pass
    try:
        elements = run_overpass(query)
    except RuntimeError:
        if stale is not None:
            return stale
        raise
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"time": time.time(), "elements": elements}), encoding="utf-8")
    except OSError:
        pass
    return elements


def _famous_block(lat, lon, radius, limit=30):
    """Well-known landmarks: places with a Wikidata entry are almost always famous."""
    around = f"(around:{radius},{lat},{lon})"
    parts = [
        f'nwr["wikidata"]["name"]["tourism"~"^(attraction|museum|viewpoint|zoo|theme_park|aquarium|gallery|artwork)$"]{around};',
        f'nwr["wikidata"]["name"]["historic"]{around};',
        f'nwr["wikidata"]["name"]["leisure"~"^(park|garden|nature_reserve|water_park|stadium)$"]{around};',
        f'nwr["wikidata"]["name"]["amenity"~"^(place_of_worship|theatre|arts_centre|marketplace)$"]{around};',
        f'nwr["wikidata"]["name"]["natural"~"^(beach|peak)$"]{around};',
        f'nwr["wikidata"]["name"]["waterway"="waterfall"]{around};',
    ]
    return "(" + "".join(parts) + f")->.gF;.gF out center {limit};"


def build_query(lat, lon, groups, radius, limit=15, famous=True, timeout=50):
    """One Overpass query with a SEPARATE result cap per interest group, plus famous landmarks.

    With a single shared cap, hundreds of cafes and restaurants fill the limit and
    parks, viewpoints and monuments never reach the results."""
    blocks = []
    for i, values in enumerate(groups):
        regex = "^(" + "|".join(sorted(values)) + ")$"
        parts = "".join(
            f'nwr["{key}"~"{regex}"]["name"](around:{radius},{lat},{lon});' for key in OSM_KEYS
        )
        blocks.append(f"({parts})->.g{i};.g{i} out center {limit};")
    if famous:
        blocks.append(_famous_block(lat, lon, radius))
    return f"[out:json][timeout:{timeout}];" + "".join(blocks)


def build_small_queries(lat, lon, groups, radius, limit=15):
    """The same search as build_query, as several SMALL queries (one per interest, one for
    famous landmarks). Small queries are scheduled quickly by the servers, run side by side,
    and one failing does not lose the rest."""
    queries = []
    for values in groups:
        regex = "^(" + "|".join(sorted(values)) + ")$"
        parts = "".join(
            f'nwr["{key}"~"{regex}"]["name"](around:{radius},{lat},{lon});' for key in OSM_KEYS
        )
        queries.append(f"[out:json][timeout:{QUERY_TIMEOUT}];({parts});out center {limit};")
    queries.append(f"[out:json][timeout:{QUERY_TIMEOUT}];" + _famous_block(lat, lon, radius))
    return queries


class _PartialResults(Exception):
    """Some queries failed. Carries what we did get, so it is shown but never cached."""
    def __init__(self, result):
        super().__init__("partial")
        self.result = result


def fame_score(tags):
    """How well-known a place is, judged by how well documented it is on OpenStreetMap."""
    fame = 0
    if tags.get("wikidata") or tags.get("wikipedia"):
        fame += FAMOUS_FAME
    if tags.get("heritage") or tags.get("heritage:operator"):
        fame += 4
    if tags.get("tourism") == "attraction":
        fame += 3
    if tags.get("website") or tags.get("contact:website"):
        fame += 2
    if tags.get("opening_hours") or tags.get("phone") or tags.get("contact:phone"):
        fame += 1
    return fame


def element_to_place(element):
    """Convert an Overpass element to a place dict (or None if unusable)."""
    tags = element.get("tags", {})
    name = english_name(tags)
    lat = element.get("lat") or element.get("center", {}).get("lat")
    lon = element.get("lon") or element.get("center", {}).get("lon")
    if not name or lat is None or lon is None:
        return None
    # Prefer the tag whose value is one we actually searched for
    category = next((tags[k] for k in OSM_KEYS if tags.get(k) in ALL_KNOWN_VALUES),
                    next((tags[k] for k in OSM_KEYS if k in tags), "attraction"))
    if category in ("yes", "building"):
        category = "landmark"
    lat, lon = float(lat), float(lon)
    fame = fame_score(tags)
    return {
        "name": name,
        "lat": lat,
        "lon": lon,
        "category": category,
        "indoor": category in INDOOR_CATEGORIES,
        "fame": fame,
        "famous": fame >= FAMOUS_FAME,
        "google_maps_url": google_maps_url(name, lat, lon),
        "name_language": ("English name" if any(tags.get(k) for k in
                          ("name:en", "official_name:en", "int_name", "name:latin")) else "OSM name"),
    }


@lru_cache(maxsize=32)
def _search_cached(lat, lon, interests, radius, per_interest):
    """Cached per area so Streamlit reruns/retries don't hit the servers again.
    (Failures raise, and exceptions are never cached.)"""
    groups = [set(INTEREST_MAPPING[i]) for i in interests]
    queries = build_small_queries(lat, lon, groups, radius, per_interest)
    elements, failures = [], []
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        for fut in [pool.submit(run_overpass_cached, q) for q in queries]:
            try:
                elements.extend(fut.result())
            except RuntimeError as exc:
                failures.append(exc)
    if len(failures) == len(queries):
        raise failures[0]
    best = {}
    for element in elements:
        place = element_to_place(element)
        if place:
            key = place["name"].casefold()
            if key not in best or place["fame"] > best[key]["fame"]:
                best[key] = place
    result = tuple(tuple(p.items()) for p in best.values())
    if failures:
        raise _PartialResults(result)
    return result


def search_places(lat, lon, interests, radius=10000, per_interest=15):
    """Nearby places for the chosen interests plus famous landmarks, strictly inside the radius."""
    chosen = sorted({i.lower() for i in (interests or []) if i.lower() in INTEREST_MAPPING})
    if not chosen:
        chosen = sorted(INTEREST_MAPPING)
    try:
        cached = _search_cached(round(lat, 3), round(lon, 3), tuple(chosen), int(radius), per_interest)
    except _PartialResults as partial:   # some queries failed: use what we have, retry next time
        cached = partial.result
    places = [dict(items) for items in cached]
    return [p for p in places if haversine_km(lat, lon, p["lat"], p["lon"]) <= radius / 1000 + 0.25]
