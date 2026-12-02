"""The tools the two agents call.

travel_info_agent:           search_travel_info (Wikivoyage guides in Chroma) and weather_forecast (Open-Meteo)
accommodation_booking_agent: the SQL toolkit over the hotel database, opened read-only
"""
import re
import sqlite3
import unicodedata
from contextlib import closing
from datetime import date, timedelta
from functools import lru_cache

import requests
from langchain_community.agent_toolkits import SQLDatabaseToolkit
from langchain_community.utilities.sql_database import SQLDatabase
from langchain_core.tools import BaseTool, tool
from sqlalchemy import create_engine

from build_knowledge_base import DESTINATIONS
from config import DB_PATH, today_in_colombia


def normalize(name: str) -> str:
    """'Medellín, Colombia' -> 'medellin': no accents, case or punctuation, country name dropped."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    text = " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())
    return re.sub(r"\s+colombia$", "", text) if text != "colombia" else text


# ---------------------------------------------------------------- Wikivoyage search

EXTRA_ALIASES = {
    "Coffee Region": ["coffee triangle", "coffee axis", "eje cafetero"],
    "Salento": ["cocora", "cocora valley", "valle de cocora"],
    "Ciudad Perdida": ["teyuna", "lost city trek"],
    "Tatacoa Desert": ["tatacoa"],
    "Mompox": ["mompos"],
    "Tayrona National Park": ["tayrona"],
    "Guatapé": ["el penol", "la piedra"],
    "Zipaquirá": ["salt cathedral"],
}


def _destination_aliases() -> dict[str, str]:
    aliases = {}
    for title, destination, label in DESTINATIONS:
        names = [destination, title, label, *re.findall(r"\((.*?)\)", label), re.sub(r"\(.*?\)", "", label)]
        for name in names + EXTRA_ALIASES.get(destination, []):
            aliases.setdefault(normalize(name), destination)
    return aliases


DESTINATION_ALIASES = _destination_aliases()


def match_destination(name: str) -> str | None:
    """The guide destination a free-text place name refers to, e.g. 'Cartagena de Indias' -> 'Cartagena'."""
    key = normalize(name or "")
    if not key:
        return None
    if key in DESTINATION_ALIASES:
        return DESTINATION_ALIASES[key]
    if len(key) < 4:
        return None
    # the longest alias that appears as whole words inside the name, or the name inside an alias
    hits = [alias for alias in DESTINATION_ALIASES if f" {alias} " in f" {key} " or f" {key} " in f" {alias} "]
    return DESTINATION_ALIASES[max(hits, key=len)] if hits else None


def make_search_tool(vectorstore, k: int = 6) -> BaseTool:
    @tool(parse_docstring=True, response_format="content_and_artifact")
    def search_travel_info(query: str, destination: str = "") -> tuple[str, list[dict]]:
        """Search the Wikivoyage travel guides for Colombia: sights, activities, food, nightlife, getting there and around, safety, money, culture and side trips.

        Args:
            query: What to look for, e.g. "best things to do in the old town" or "is it safe to walk at night".
            destination: Optional town, city or area to focus on, e.g. "Medellín", "Salento" or "Tayrona National Park". Leave empty to search every guide.
        """
        matched = match_destination(destination) if destination else None
        docs = vectorstore.similarity_search(query, k=k, filter={"destination": matched}) if matched else []
        if not docs:
            docs = vectorstore.similarity_search(query, k=k)
        note = f"(No guide for '{destination}', so every guide was searched.)\n\n" if destination and not matched else ""
        content = note + "\n---\n".join(d.page_content for d in docs)
        sources = [{"label": d.metadata["label"], "section": d.metadata["section"], "url": d.metadata["source"]}
                   for d in docs]
        return content or "No matching travel information found.", sources

    return search_travel_info


# ---------------------------------------------------------------- weather (Open-Meteo, no API key needed)

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# Places the geocoder misses, or confuses with a namesake elsewhere in Colombia: (name, region, lat, lon)
KNOWN_PLACES = {
    "tayrona": ("Tayrona National Park", "Magdalena", 11.31, -73.95),
    "ciudad perdida": ("Ciudad Perdida (Lost City)", "Magdalena", 11.04, -73.93),
    "cocora valley": ("Cocora Valley", "Quindío", 4.64, -75.49),
    "providencia": ("Providencia Island", "San Andrés y Providencia", 13.35, -81.37),
    "rosario islands": ("Rosario Islands", "Bolívar", 10.17, -75.75),
    "cano cristales": ("Caño Cristales", "Meta", 2.26, -73.79),
    "tatacoa desert": ("Tatacoa Desert", "Huila", 3.23, -75.17),
    "coffee region": ("Armenia, in the Coffee Region", "Quindío", 4.53, -75.68),
}
for _alias, _key in {"tayrona national park": "tayrona", "lost city": "ciudad perdida", "teyuna": "ciudad perdida",
                     "cocora": "cocora valley", "valle de cocora": "cocora valley", "isla de providencia": "providencia",
                     "islas del rosario": "rosario islands", "tatacoa": "tatacoa desert", "zona cafetera": "coffee region",
                     "eje cafetero": "coffee region", "coffee triangle": "coffee region"}.items():
    KNOWN_PLACES[_alias] = KNOWN_PLACES[_key]

WEATHER_CODES = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light rain showers", 81: "rain showers", 82: "violent rain showers", 85: "snow showers", 86: "snow showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with heavy hail",
}


@lru_cache(maxsize=256)
def geocode(town: str) -> tuple[str, str, float, float] | None:
    """(name, region, latitude, longitude) of a place in Colombia, or None."""
    key = normalize(re.sub(r"\(.*?\)", "", town))
    if key in KNOWN_PLACES:
        return KNOWN_PLACES[key]
    names = [town.split(",")[0].strip()]
    if (guide := match_destination(town)) and guide not in names:
        names.append(guide)  # e.g. 'Cartagena de Indias' -> 'Cartagena'
    for name in names:
        resp = requests.get(GEOCODING_URL, timeout=15, params={
            "name": name, "count": 1, "language": "en", "format": "json", "countryCode": "CO"})
        resp.raise_for_status()
        if results := resp.json().get("results"):
            place = results[0]
            return place["name"], place.get("admin1", ""), place["latitude"], place["longitude"]
    return None


@tool(parse_docstring=True)
def weather_forecast(town: str, start_date: str = "", end_date: str = "") -> dict:
    """Get the live weather for a town, city or park in Colombia: current conditions and a daily forecast for up to 16 days ahead.

    Args:
        town: Place name, e.g. "Medellín", "Salento" or "Tayrona National Park".
        start_date: First day to forecast, as YYYY-MM-DD. Leave empty for today.
        end_date: Last day to forecast, as YYYY-MM-DD. Leave empty for two days after the start date.
    """
    today = today_in_colombia()
    last_day = today + timedelta(days=15)
    try:
        start = date.fromisoformat(start_date) if start_date else today
        end = date.fromisoformat(end_date) if end_date else start + timedelta(days=2)
    except ValueError:
        return {"error": "Dates must be written as YYYY-MM-DD."}
    start, end = min(start, end), max(start, end)
    note = None
    if start > last_day:
        note = (f"The requested dates are past the end of the forecast ({last_day.isoformat()}, 16 days ahead), so "
                "these are the last forecast days instead, only a rough indication. For the usual weather, call "
                "search_travel_info with destination 'Colombia' (its Climate section covers every region).")
        start, end = last_day - timedelta(days=2), last_day
    elif end > last_day:
        note = f"The forecast stops at {last_day.isoformat()}; later days are missing."
    start, end = max(start, today), min(end, last_day)

    try:
        place = geocode(town)
        if place is None:
            return {"error": f"Couldn't find a place called '{town}' in Colombia. Try the nearest town or city."}
        name, region, lat, lon = place
        resp = requests.get(FORECAST_URL, timeout=15, params={
            "latitude": lat, "longitude": lon, "timezone": "America/Bogota",
            "start_date": start.isoformat(), "end_date": end.isoformat(),
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_min,temperature_2m_max,precipitation_probability_max,precipitation_sum",
        })
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as err:
        return {"error": f"The weather service is unavailable right now ({type(err).__name__})."}

    now, daily = data["current"], data["daily"]
    return {
        "place": ", ".join(p for p in (name, region) if p),
        "elevation_m": data.get("elevation"),
        **({"note": note} if note else {}),
        "current": {
            "local_time": now["time"],
            "conditions": WEATHER_CODES.get(now["weather_code"], "unknown"),
            "temperature_c": now["temperature_2m"],
            "feels_like_c": now["apparent_temperature"],
            "humidity_pct": now["relative_humidity_2m"],
            "precipitation_mm": now["precipitation"],
            "wind_kmh": now["wind_speed_10m"],
        },
        "daily_forecast": [
            {"date": day, "weekday": f"{date.fromisoformat(day):%A}", "conditions": WEATHER_CODES.get(code, "unknown"),
             "min_c": low, "max_c": high,
             "chance_of_rain_pct": rain_pct, "rain_mm": rain_mm}
            for day, code, low, high, rain_pct, rain_mm in zip(
                daily["time"], daily["weather_code"], daily["temperature_2m_min"], daily["temperature_2m_max"],
                daily["precipitation_probability_max"], daily["precipitation_sum"])
        ],
        "source": "Open-Meteo live forecast",
    }


# ---------------------------------------------------------------- hotel database (SQLite)

def _read_only_connection() -> sqlite3.Connection:
    return sqlite3.connect(f"{DB_PATH.as_uri()}?mode=ro", uri=True, check_same_thread=False)


def open_hotel_db() -> SQLDatabase:
    """The hotel database, opened read-only so no query an agent writes can change it."""
    engine = create_engine(f"sqlite:///{DB_PATH.as_posix()}", creator=_read_only_connection)
    return SQLDatabase(engine, sample_rows_in_table_info=3)


def make_sql_tools(db: SQLDatabase, llm) -> list[BaseTool]:
    """sql_db_list_tables, sql_db_schema, sql_db_query and sql_db_query_checker, as in supervisor.ipynb."""
    return SQLDatabaseToolkit(db=db, llm=llm).get_tools()


def hotel_db_summary() -> dict:
    """What the hotel database covers, for the agent's prompt and the sidebar."""
    with closing(_read_only_connection()) as con:
        neighborhoods = {}
        for city, hood in con.execute("SELECT DISTINCT city, neighborhood FROM hotels ORDER BY city, neighborhood"):
            neighborhoods.setdefault(city, []).append(hood)
        types = [row[0] for row in con.execute("SELECT DISTINCT property_type FROM hotels ORDER BY property_type")]
        hotels = con.execute("SELECT COUNT(*) FROM hotels").fetchone()[0]
        first_night, last_night = con.execute("SELECT MIN(night), MAX(night) FROM room_availability").fetchone()
    return {"cities": list(neighborhoods), "neighborhoods": neighborhoods, "property_types": types, "hotels": hotels,
            "first_night": first_night, "last_night": last_night}
