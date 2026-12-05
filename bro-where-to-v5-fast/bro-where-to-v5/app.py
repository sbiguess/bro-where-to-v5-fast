"""Bro, Where To? - Streamlit app."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from math import log2
from pathlib import Path

import pandas as pd
import streamlit as st

try:
    import pydeck as pdk
except ImportError:
    pdk = None
try:
    from streamlit_geolocation import streamlit_geolocation
except ImportError:
    streamlit_geolocation = None
from dotenv import load_dotenv

from modules.budget import daily_budget_pp
from modules.itinerary import (
    ai_configured, build_basic_itinerary, enrich_itinerary, generate_itinerary, provider_label,
)
from modules.places import geocode_location, google_maps_url, search_places
from modules.replanner import replan_day
from modules.routes import get_route, google_directions_url
from modules.scoring import INTEREST_MAPPING, rank_places
from modules.shelter import find_indoor_places
from modules.weather import get_weather, is_bad_weather

load_dotenv(Path(__file__).parent / ".env", override=True)
TRIPS_FILE = Path(__file__).parent / "data" / "trips.json"

st.set_page_config(page_title="Bro, Where To?", page_icon="🗺️", layout="wide")

SEVERITY_TEXT = {
    "good": "☀️ Good weather for outdoor plans",
    "iffy": "🌦️ Showers possible - carry an umbrella",
    "bad": "⛈️ Heavy rain expected - indoor plan recommended",
}


# ---------------- cached lookups (same input = instant) ----------------
@st.cache_data(ttl=3600, show_spinner=False)
def cached_geocode(query):
    return geocode_location(query)


@st.cache_data(ttl=600, show_spinner=False)
def cached_shelter(lat, lon, radius):
    return find_indoor_places(lat, lon, radius)


@st.cache_data(ttl=3600, show_spinner=False)
def cached_route(slat, slon, elat, elon):
    return get_route({"lat": slat, "lon": slon}, {"lat": elat, "lon": elon})


# ---------------- helpers ----------------
def load_trips():
    try:
        return json.loads(TRIPS_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"trips": []}


def save_trip(plan):
    data = load_trips()
    data["trips"].append({
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "destination": plan["location"]["name"],
        "days": plan["inputs"]["days"],
        "people": plan["inputs"]["people"],
        "budget": plan["inputs"]["budget"],
        "itinerary": plan["itinerary"],
    })
    TRIPS_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


def md_escape(text):
    return re.sub(r"([\\`*_\[\]])", r"\\\1", str(text))


def auto_zoom(rows):
    """Pick a zoom level that fits all the points."""
    lats = [r["lat"] for r in rows]
    lons = [r["lon"] for r in rows]
    span = max(max(lats) - min(lats), max(lons) - min(lons), 0.004)
    return max(8, min(15, log2(1125 / (span * 1.4))))


def show_point_map(rows):
    """Map of points ({'name','lat','lon','kind'}), centred and zoomed to fit them."""
    if not rows:
        return
    lat = sum(r["lat"] for r in rows) / len(rows)
    lon = sum(r["lon"] for r in rows) / len(rows)
    zoom = auto_zoom(rows)
    if pdk is not None:
        view = pdk.ViewState(latitude=lat, longitude=lon, zoom=zoom, pitch=0)
        dots = pdk.Layer("ScatterplotLayer", data=rows, get_position="[lon, lat]", get_radius=90,
                         get_fill_color=[40, 110, 220, 190], pickable=True, auto_highlight=True)
        labels = pdk.Layer("TextLayer", data=rows, get_position="[lon, lat]", get_text="name",
                           get_size=13, get_color=[20, 20, 20, 255], get_text_anchor="middle",
                           get_alignment_baseline="bottom", pickable=True)
        st.pydeck_chart(pdk.Deck(layers=[dots, labels], initial_view_state=view,
                                 tooltip={"text": "{name}\n{kind}"}, map_style="light"),
                        width="stretch")
    else:
        st.map(pd.DataFrame(rows)[["lat", "lon"]], zoom=int(zoom))


def show_path_map(path, latitude, longitude, zoom=10):
    """Render a route path with PyDeck, falling back to its sampled points."""
    step = max(1, len(path) // 200)
    sampled = path[::step]
    if pdk is not None:
        layer = pdk.Layer("PathLayer", data=[{"path": sampled}], get_path="path", get_width=5,
                          get_color=[40, 110, 220, 220])
        st.pydeck_chart(pdk.Deck(layers=[layer], initial_view_state=pdk.ViewState(
            latitude=latitude, longitude=longitude, zoom=zoom), map_style="light"),
            width="stretch")
    else:
        st.map(pd.DataFrame(sampled, columns=["lon", "lat"]), zoom=zoom)


def inr(value):
    return f"₹{value:,.0f}"


# ---------------- header ----------------
st.title("Bro, Where To? 🗺️")
st.caption("Weather-aware trip planner with a budget. Tell me where, and I'll sort out the rest.")

# ---------------- sidebar ----------------
with st.sidebar:
    st.header("Plan your trip")
    if streamlit_geolocation is not None:
        st.caption("📍 Start from where you are (optional): click the button, allow location, then tick the box below.")
        geo = streamlit_geolocation()
        if geo and geo.get("latitude") is not None and geo.get("longitude") is not None:
            st.session_state.my_loc = (float(geo["latitude"]), float(geo["longitude"]))
    my_loc = st.session_state.get("my_loc")
    with st.form("plan_form", border=False):
        city = st.text_input("City / town *", placeholder="e.g. Mysuru")
        state = st.text_input("State / region (optional)", placeholder="e.g. Karnataka")
        country = st.text_input("Country", value="India")
        start_point = st.text_input("Starting point / where you stay (optional)", placeholder="e.g. Vijayanagar, or your hotel name")
        use_my_loc = st.checkbox("Plan around my current location", value=my_loc is not None,
                                 disabled=my_loc is None, key=f"use_loc_{my_loc is not None}")
        people = st.number_input("Number of travellers", min_value=1, max_value=30, value=2)
        days = st.slider("Number of days", 1, 7, 3)
        budget = st.number_input("Total budget for the group (INR)", min_value=500, value=15000, step=500)
        interests = st.multiselect("Interests", list(INTEREST_MAPPING.keys()),
                                   default=["nature", "history", "food"])
        travel_style = st.selectbox("Travel style", ["Relaxed", "Balanced", "Packed", "Budget", "Luxury"], index=1)
        travel_mode = st.selectbox("Travel mode", ["Car", "Bike", "Public transport", "Walking"])
        radius_km = st.slider("Search radius (km)", 2, 30, 6)
        use_ai = st.checkbox("Use Gemini AI (falls back to the offline planner)", value=ai_configured())
        plan_clicked = st.form_submit_button("Plan my trip", type="primary", width="stretch")
    st.caption(f"≈ {inr(daily_budget_pp(budget, people, days))} per person per day "
               "for activities, food and local travel (stay not included).")

# ---------------- build plan ----------------
if plan_clicked:
    if not city.strip():
        st.sidebar.error("Please enter a city.")
    else:
        destination = ", ".join(x.strip() for x in (city, state, country) if x.strip())
        try:
            with st.spinner("Finding your destination..."):
                location = cached_geocode(destination)
                label = "city centre"
                if use_my_loc and my_loc:
                    location = {**location, "lat": my_loc[0], "lon": my_loc[1]}
                    label = "your current location"
                elif start_point.strip():
                    try:
                        spot = cached_geocode(", ".join(x.strip() for x in (start_point, city, state, country) if x.strip()))
                        location = {**location, "lat": spot["lat"], "lon": spot["lon"]}
                        label = start_point.strip()
                    except Exception:
                        st.sidebar.warning("Couldn't find that starting point, so the city centre is used.")
                location["start_label"] = label
                location["google_maps_url"] = google_maps_url(label, location["lat"], location["lon"])
                origin = (location["lat"], location["lon"])
            with st.spinner("Getting weather and places..."):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    weather_job = pool.submit(get_weather, location["lat"], location["lon"], days)
                    places_job = pool.submit(search_places, location["lat"], location["lon"],
                                             interests, radius_km * 1000)
                    weather = weather_job.result()
                    places = places_job.result()
                places = rank_places(places, interests, origin)
            if not places:
                st.error("No places found. Try a bigger radius or different interests.")
            else:
                notice = None
                itinerary, source = None, "smart offline planner"
                with st.spinner("Planning your itinerary..."):
                    if use_ai:
                        try:
                            itinerary = generate_itinerary(
                                location["short"], days, budget, interests, travel_style,
                                travel_mode, places, weather["daily"], people,
                            )
                            source = f"{provider_label()} AI"
                        except Exception as exc:
                            notice = f"AI planner unavailable ({exc}). Used the smart offline planner instead."
                    if itinerary is None:
                        itinerary = build_basic_itinerary(
                            places, days, weather["daily"], travel_style, origin,
                            people, budget, travel_mode,
                        )
                    enrich_itinerary(itinerary, places, people, travel_mode, travel_style,
                                     budget, weather["daily"])
                st.session_state.plan = {
                    "inputs": {"days": days, "budget": budget, "people": people,
                               "mode": travel_mode, "style": travel_style, "radius_km": radius_km},
                    "location": location,
                    "weather": weather,
                    "places": places,
                    "itinerary": itinerary,
                    "source": source,
                    "notice": notice,
                }
        except Exception as exc:
            st.error(f"Something went wrong: {exc}")

plan = st.session_state.get("plan")

if not plan:
    st.info("👈 Enter a city in the sidebar and click **Plan my trip**.")
    st.stop()

inputs = plan["inputs"]
daily_weather = plan["weather"]["daily"]

# ---------------- results header ----------------
st.subheader(f"📍 {plan['location']['name']}")
st.markdown(f"[📍 Open destination in Google Maps]({plan['location']['google_maps_url']})  ·  "
            f"Itinerary by: **{plan['source']}**")
st.caption("Wrong city? Add the state and country in the sidebar and plan again.")
st.caption(f"📍 Places are searched around: {plan['location'].get('start_label', 'city centre')}")
if plan["notice"]:
    st.warning(plan["notice"])

current = plan["weather"].get("current") or {}
if current:
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Right now", f"{current.get('icon', '')} {current.get('summary', 'N/A')}")
    c2.metric("Temperature", f"{current.get('temperature', 'N/A')}°C")
    c3.metric("Feels like", f"{current.get('feels_like', 'N/A')}°C")
    c4.metric("Humidity", f"{current.get('humidity', 'N/A')}%")
    c5.metric("Wind", f"{current.get('wind_kmh', 'N/A')} km/h")

tab_plan, tab_weather, tab_places, tab_route, tab_shelter, tab_saved = st.tabs(
    ["🗓️ Itinerary", "🌦️ Weather", "📌 Places", "🚗 Routes", "🏠 Shelter", "💾 Saved trips"]
)

# ----- itinerary -----
@st.fragment
def itinerary_tab():
    summary = plan["itinerary"].get("summary")
    if summary:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Travellers", summary["people"])
        m2.metric("Estimated total", inr(summary["total"]))
        m3.metric("Per person", inr(summary["per_person"]))
        if summary["remaining"] is not None:
            m4.metric("Budget left", inr(summary["remaining"]))
        if summary["within_budget"] is False:
            st.warning(f"Estimated cost is {inr(-summary['remaining'])} over your {inr(summary['budget'])} budget. "
                       "Try the **Budget** style, fewer days, or a smaller radius.")
        st.caption("Estimates cover entry fees, meals and local transport between stops. "
                   "Stay and travel to the destination are not included.")

    for i, day in enumerate(plan["itinerary"]["days"]):
        forecast = daily_weather[i] if i < len(daily_weather) else None
        header = f"Day {day['day']}"
        if forecast:
            header += f" - {forecast['date']} - {forecast.get('icon', '')} {forecast['summary']}"
        st.markdown(f"### {header}")

        if forecast:
            severity = forecast.get("severity", "good")
            st.caption(
                f"{forecast['temp_min']}°C - {forecast['temp_max']}°C | "
                f"Rain chance {forecast['rain_probability']}% | Rain {forecast['rain_mm']} mm | "
                f"Sunrise {str(forecast.get('sunrise') or 'N/A')[-5:]} | Sunset {str(forecast.get('sunset') or 'N/A')[-5:]}"
            )
            parts = forecast.get("parts") or {}
            if parts:
                st.caption("  ·  ".join(f"{n.title()} {parts[n]['icon']} {parts[n]['summary']}"
                                        for n in ("morning", "afternoon", "evening") if n in parts))
            (st.warning if severity == "bad" else st.info if severity == "iffy" else st.success)(SEVERITY_TEXT[severity])
            if severity == "bad" or is_bad_weather(forecast):
                if st.button(f"Replan Day {day['day']} for weather", key=f"replan_{i}"):
                    result = replan_day(day, forecast, plan["places"])
                    if result["changed"]:
                        day["activities"] = result["activities"]
                        enrich_itinerary(plan["itinerary"], plan["places"], inputs["people"], inputs["mode"],
                                         inputs["style"], inputs["budget"], daily_weather)
                        st.rerun(scope="fragment")
                    else:
                        st.info(result["message"])

        if day["activities"]:
            for act in day["activities"]:
                star = "⭐ " if act.get("famous") else ""
                link = f" · [📍 Google Maps]({act['google_maps_url']})" if act.get("google_maps_url") else ""
                st.markdown(f"**{act.get('time', '')}** {act.get('weather_icon', '')} — "
                            f"{star}**{md_escape(act.get('place', ''))}**{link}")
                bits = [act.get("type", ""), str(act.get("category", "")).replace("_", " ")]
                if act.get("travel_min") is not None:
                    bits.append(f"~{act['travel_min']} min from previous stop ({act['distance_km']} km)")
                bits.append(f"{inr(act.get('cost_per_person', 0))} per person")
                st.caption(" · ".join(b for b in bits if b))
                if act.get("reason"):
                    st.markdown(f"*{md_escape(act['reason'])}*")
            st.caption(f"Day estimate: activities & food {inr(day.get('activity_cost', 0))} + "
                       f"local transport {inr(day.get('transport_cost', 0))}")
            if day.get("route_url"):
                st.markdown(f"[🗺️ Open this day's route in Google Maps]({day['route_url']})")
            pts = [{"name": f"{n}. {a['place']}", "lat": a["lat"], "lon": a["lon"], "kind": a.get("category", "")}
                   for n, a in enumerate(day["activities"], 1) if a.get("lat") is not None]
            if pts and st.toggle("Show this day on the map", key=f"map_{i}"):
                show_point_map(pts)
        else:
            st.write("Nothing planned (no suitable places left).")

    if plan["itinerary"].get("tips"):
        st.markdown("### 💡 Tips")
        for tip in plan["itinerary"]["tips"]:
            st.write(f"- {tip}")

    if st.button("💾 Save this trip"):
        save_trip(plan)
        st.success("Trip saved to data/trips.json")

with tab_plan:
    itinerary_tab()

# ----- weather -----
with tab_weather:
    wdf = pd.DataFrame(daily_weather)
    if not wdf.empty:
        st.markdown("### Daily forecast")
        show_cols = [c for c in ["date", "summary", "temp_min", "temp_max", "rain_probability", "rain_mm",
                                 "wind_max_kmh", "uv_index_max", "sunrise", "sunset"] if c in wdf.columns]
        st.dataframe(wdf[show_cols], width="stretch", hide_index=True)
        st.line_chart(wdf.set_index("date")[["temp_min", "temp_max"]])
        st.markdown("### Morning / afternoon / evening")
        rows = []
        for f in daily_weather:
            row = {"date": f["date"]}
            for n in ("morning", "afternoon", "evening"):
                p = (f.get("parts") or {}).get(n)
                row[n] = f"{p['icon']} {p['summary']} ({p['rain_mm']} mm)" if p else "N/A"
            rows.append(row)
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    hdf = pd.DataFrame(plan["weather"].get("hourly", []))
    if not hdf.empty:
        st.markdown("### Hourly forecast (next 48 hours)")
        st.dataframe(hdf.head(48), width="stretch", hide_index=True)
    st.caption(f"Source: {plan['weather'].get('source', 'Open-Meteo')}, for the destination's exact coordinates in "
               f"its local timezone ({plan['weather'].get('timezone', 'local')}). Current conditions are "
               "model-based, not a station reading; forecasts can change.")

# ----- places -----
@st.fragment
def places_tab():
    places = plan["places"]
    outdoor = sum(1 for p in places if not p["indoor"])
    famous = [p for p in places if p.get("famous")]
    st.caption(f"{len(places)} places within {inputs["radius_km"]} km: {outdoor} outdoor, {len(places) - outdoor} indoor, "
               f"{len(famous)} famous landmarks.")
    if st.toggle("Show map of the top places", key="places_map"):
        top = places[:40]
        rows = [{"name": plan["location"].get("start_label", plan["location"]["short"]), "lat": plan["location"]["lat"],
                 "lon": plan["location"]["lon"], "kind": "Destination"}]
        rows += [{"name": p["name"], "lat": p["lat"], "lon": p["lon"], "kind": p.get("category", "place")} for p in top]
        show_point_map(rows)
    st.markdown("### Places and Google Maps links (top 40)")
    for place in places[:40]:
        link = place.get("google_maps_url") or google_maps_url(place["name"], place["lat"], place["lon"])
        star = "⭐ " if place.get("famous") else ""
        st.markdown(f"{star}**{md_escape(place['name'])}** · {place.get('category', 'place').replace('_', ' ')} · "
                    f"{'indoor' if place['indoor'] else 'outdoor'} · {place.get('distance_km', 'N/A')} km · "
                    f"[📍 Google Maps]({link})")
    if not places:
        st.info("No places found in this radius. Increase the radius or choose other interests.")

with tab_places:
    places_tab()

# ----- routes -----
@st.fragment
def route_tab():
    names = [p["name"] for p in plan["places"]]
    if len(names) < 2:
        st.info("At least two mapped places are needed to calculate a route.")
    else:
        c1, c2 = st.columns(2)
        start_name = c1.selectbox("From", names, index=0)
        end_name = c2.selectbox("To", names, index=min(1, len(names) - 1))
        st.caption("Routes are calculated for driving (public OSRM server). Walking and transit routing are not "
                   "provided by this route engine.")
        if st.button("Get route"):
            start = next(p for p in plan["places"] if p["name"] == start_name)
            end = next(p for p in plan["places"] if p["name"] == end_name)
            try:
                route = cached_route(start["lat"], start["lon"], end["lat"], end["lon"])
                m1, m2 = st.columns(2)
                m1.metric("Distance", f"{route['distance_km']} km")
                m2.metric("Drive time", f"{route['duration_min']} min")
                st.markdown(f"[🗺️ Open this route in Google Maps]"
                            f"({google_directions_url([(start['lat'], start['lon']), (end['lat'], end['lon'])])})")
                show_path_map(route["geometry"], start["lat"], start["lon"], zoom=10)
            except Exception as exc:
                st.error(f"Could not get route: {exc}")

with tab_route:
    route_tab()

# ----- shelter -----
@st.fragment
def shelter_tab():
    st.write("Find cafes, museums, malls and more nearby to wait out the rain.")
    shelter_radius = st.slider("Radius (m)", 500, 5000, 2000, step=500)
    if st.button("Find indoor places"):
        try:
            with st.spinner("Searching..."):
                found = cached_shelter(plan["location"]["lat"], plan["location"]["lon"], shelter_radius)
            if found:
                for item in found:
                    st.markdown(f"**{md_escape(item['name'])}** · {str(item.get('category', '')).replace('_', ' ')} · "
                                f"[📍 Google Maps]({item['google_maps_url']})")
                show_point_map([{**item, "kind": item.get("category", "")} for item in found])
            else:
                st.info("Nothing found. Try a larger radius.")
        except Exception as exc:
            st.error(f"Search failed: {exc}")

with tab_shelter:
    shelter_tab()

# ----- saved trips -----
with tab_saved:
    trips = load_trips()["trips"]
    if not trips:
        st.info("No saved trips yet.")
    for trip in reversed(trips):
        with st.expander(f"{trip['destination']} - {trip['days']} days (saved {trip['saved_at']})"):
            st.write(f"Travellers: {trip.get('people', 1)} · Budget: INR {trip['budget']}")
            for day in trip["itinerary"]["days"]:
                st.markdown(f"**Day {day['day']}**")
                for a in day["activities"]:
                    st.write(f"- {a.get('time', '')} {a.get('place', '')} ({a.get('type', '')})")
