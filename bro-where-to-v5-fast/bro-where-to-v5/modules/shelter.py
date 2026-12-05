"""Find nearby indoor venues to wait out bad weather."""
from modules.places import run_overpass, english_name, google_maps_url


def find_indoor_places(lat, lon, radius=3000):
    query = f"""
    [out:json][timeout:30];
    (
      nwr["amenity"~"^(hospital|cafe|restaurant|library|community_centre|cinema)$"]["name"](around:{radius},{lat},{lon});
      nwr["tourism"~"^(museum|hotel|gallery)$"]["name"](around:{radius},{lat},{lon});
      nwr["shop"~"^(supermarket|mall)$"]["name"](around:{radius},{lat},{lon});
    );
    out center 60;
    """
    results, seen = [], set()
    for element in run_overpass(query):
        tags = element.get("tags", {})
        name = english_name(tags)
        e_lat = element.get("lat") or element.get("center", {}).get("lat")
        e_lon = element.get("lon") or element.get("center", {}).get("lon")
        if not name or e_lat is None or e_lon is None or name.lower() in seen:
            continue
        seen.add(name.lower())
        results.append({
            "name": name,
            "lat": float(e_lat),
            "lon": float(e_lon),
            "category": tags.get("amenity") or tags.get("tourism") or tags.get("shop"),
            "indoor": True,
            "google_maps_url": google_maps_url(name, float(e_lat), float(e_lon)),
        })
    return results
