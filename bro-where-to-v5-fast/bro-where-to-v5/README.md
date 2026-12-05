# Bro, Where To?

Weather-aware trip planner with a budget, built with Streamlit, OpenStreetMap, Open-Meteo and OSRM.
Gemini AI is optional: without a key the **smart offline planner** builds the itinerary.

## Features
- Inputs: city, state, country, number of travellers, days, group budget (INR), interests, style, travel mode.
- **Smart offline planner**: balanced mix of sights, food and evening spots; weather-aware per morning /
  afternoon / evening; stops grouped by distance; famous landmarks first; stays inside your budget.
- **Budget system**: per-stop cost estimates, local transport cost by group size and mode, per-day and
  total estimates, per-person split and over-budget warnings (stay and travel to the city not included).
- English place names (`name:en` first; local-script names cleaned or romanised).
- Google Maps link beside every place (exact pin) and a multi-stop route link per day.
- Accurate weather for the exact coordinates in local time: current conditions, daily, hourly and
  part-of-day forecast, sunrise/sunset, UV, wind.
- Replan a rainy day to indoor stops, find indoor shelter nearby, driving routes, save trips.

## Setup (Windows)
1. Open this folder in VS Code (the folder that directly contains `app.py`).
2. Optional AI: copy `.env.example` to `.env` and put your Gemini key in it.
3. In the terminal:
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```
Mac/Linux: activate with `source .venv/bin/activate`. Run tests with `pytest`.
Restart the app after changing `.env`. Never share your `.env` or API key.

## Notes
- Place data comes from OpenStreetMap; the public map servers are sometimes busy, so the app tries
  several and remembers results. If they all fail, wait a minute or lower the search radius.
- Weather is a model forecast (Open-Meteo), not a station reading. Costs are rough estimates.
- Routes use the public OSRM driving router.
