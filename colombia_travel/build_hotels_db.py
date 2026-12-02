#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the SQLite hotel database the accommodation agent queries.

    python build_hotels_db.py                      # nights 2026-12-01 .. 2027-12-31
    python build_hotels_db.py --start 2027-06-01 --end 2028-06-30

The properties are real places listed in the Sleep sections of the Wikivoyage guides that the
travel-info agent searches. Room availability and prices are generated demo data: they follow
Colombia's travel seasons (Christmas to mid-January, Holy Week, the mid-year school break) and
weekends, but they are not live rates.
"""
import argparse
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from config import DB_PATH

# (hotel_name, city, neighborhood, property_type, price_category, base USD per room per night, rooms)
HOTELS = [
    # Bogotá
    ("The Cranky Croc", "Bogotá", "La Candelaria", "hostel", "budget", 38, 10),
    ("Hotel Casa Deco", "Bogotá", "La Candelaria", "boutique hotel", "mid-range", 85, 21),
    ("12:12 Hostels", "Bogotá", "Chapinero (Zona G)", "hostel", "budget", 35, 12),
    ("Hotel Casona del Patio", "Bogotá", "Chapinero (Zona G)", "hotel", "mid-range", 70, 24),
    ("Hotel Estelar Parque de la 93", "Bogotá", "Parque 93", "hotel", "mid-range", 130, 120),
    ("Click Clack Hotel Bogotá", "Bogotá", "Parque 93", "boutique hotel", "splurge", 165, 60),
    ("Hotel B3 Virrey", "Bogotá", "Parque del Virrey", "hotel", "splurge", 115, 90),
    ("Four Seasons Hotel Bogotá", "Bogotá", "Zona Rosa", "hotel", "splurge", 380, 60),
    ("W Bogotá", "Bogotá", "Usaquén", "hotel", "splurge", 290, 160),
    ("Grand Hyatt Bogotá", "Bogotá", "Teusaquillo-Salitre", "hotel", "splurge", 230, 300),
    # Medellín
    ("Hotel Nutibara", "Medellín", "El Centro", "hotel", "budget", 55, 90),
    ("The Wandering Paisa Hostel", "Medellín", "Laureles", "hostel", "budget", 32, 10),
    ("Hotel Casa Laureles", "Medellín", "Laureles", "hotel", "mid-range", 60, 30),
    ("Casa Kiwi Hostel", "Medellín", "El Poblado", "hostel", "budget", 38, 12),
    ("Park 10 Hotel", "Medellín", "El Poblado", "hotel", "mid-range", 105, 55),
    ("Art Hotel", "Medellín", "El Poblado (Parque Lleras)", "boutique hotel", "mid-range", 95, 30),
    ("Hotel Dann Carlton Medellín", "Medellín", "El Poblado", "hotel", "splurge", 135, 200),
    ("InterContinental Medellín", "Medellín", "El Poblado (Las Palmas)", "hotel", "splurge", 160, 290),
    # Cartagena
    ("Casa Viena", "Cartagena", "Getsemaní (Old City)", "hostel", "budget", 30, 10),
    ("Hostel Mamallena", "Cartagena", "Getsemaní (Old City)", "hostel", "budget", 35, 12),
    ("Hotel 3 Banderas", "Cartagena", "San Diego (Old City)", "boutique hotel", "mid-range", 120, 14),
    ("Casa India Catalina", "Cartagena", "El Centro (Old City)", "guesthouse", "mid-range", 95, 10),
    ("Hotel Bahía", "Cartagena", "Bocagrande", "hotel", "mid-range", 75, 60),
    ("Casa Marta Cartagena", "Cartagena", "Getsemaní (Old City)", "boutique hotel", "splurge", 180, 8),
    ("Charleston Santa Teresa", "Cartagena", "El Centro (Old City)", "hotel", "splurge", 390, 90),
    ("Sofitel Legend Santa Clara", "Cartagena", "San Diego (Old City)", "hotel", "splurge", 450, 120),
    ("Hilton Cartagena", "Cartagena", "El Laguito (Bocagrande)", "hotel", "splurge", 210, 300),
    # Cali
    ("Casa Blanca Hostel", "Cali", "Santa Mónica", "hostel", "budget", 28, 10),
    ("The Green House", "Cali", "San Antonio", "hostel", "budget", 32, 8),
    ("Hotel Astoria Real", "Cali", "Centro (Plaza de Caicedo)", "hotel", "mid-range", 45, 40),
    ("Cali Plaza Hotel", "Cali", "Granada", "hotel", "mid-range", 60, 50),
    ("Hotel Dann Carlton Cali", "Cali", "El Peñón", "hotel", "mid-range", 110, 150),
    ("NOW Hotel", "Cali", "Granada", "boutique hotel", "splurge", 120, 40),
    ("Hotel InterContinental Cali", "Cali", "El Peñón", "hotel", "splurge", 150, 280),
    # Santa Marta and around
    ("Hostal Casamart", "Santa Marta", "El Rodadero", "hostel", "budget", 30, 10),
    ("Hotel Nueva Granada", "Santa Marta", "Centro Histórico", "hotel", "budget", 48, 20),
    ("Hotel Palma Blanca", "Santa Marta", "El Rodadero", "hotel", "mid-range", 70, 40),
    ("Hotel Boutique Don Pepe", "Santa Marta", "Centro Histórico", "boutique hotel", "mid-range", 130, 12),
    ("Camping Cabo San Juan de la Guía", "Tayrona National Park", "Cabo San Juan", "campsite", "budget", 18, 40),
    ("Ecohabs Tayrona", "Tayrona National Park", "Cañaveral", "eco-lodge", "splurge", 215, 14),
    ("Casa Elemento", "Minca", "Hills above Minca", "hostel", "budget", 30, 10),
    ("Finca Hostal Bolívar", "Minca", "Minca village", "guesthouse", "mid-range", 75, 8),
    # Coffee Region
    ("Plantation House", "Salento", "Town center", "hostel", "budget", 35, 10),
    ("Hostal La Floresta", "Salento", "Near the yellow bridge", "guesthouse", "budget", 30, 8),
    ("Hostal Ciudad de Segorbe", "Salento", "Town center", "guesthouse", "budget", 45, 9),
    ("La Serrana Eco Farm & Hostel", "Salento", "Vía Palestina (1.5 km outside town)", "hostel", "mid-range", 60, 14),
    # Boyacá and Santander
    ("Hostal Rana", "Villa de Leyva", "Near Plaza Mayor", "hostel", "budget", 28, 8),
    ("Hospedería La Villa", "Villa de Leyva", "Plaza Mayor", "guesthouse", "budget", 50, 12),
    ("Mirari Glamping", "Villa de Leyva", "Near the market square", "glamping", "mid-range", 85, 8),
    ("Duruelo Hotel", "Villa de Leyva", "Hillside above town", "hotel", "splurge", 140, 90),
    ("La Mansión de San Gil Hostel", "San Gil", "Main square", "hostel", "budget", 25, 10),
    ("Macondo Hostel", "San Gil", "Centro", "hostel", "budget", 28, 10),
    ("Hotel Capri", "San Gil", "Centro", "hotel", "mid-range", 40, 20),
    # Islands and the Amazon
    ("Sol Caribe Centro", "San Andrés", "North End", "hotel", "mid-range", 120, 130),
    ("Hotel Lord Pierre", "San Andrés", "North End", "hotel", "mid-range", 135, 60),
    ("Decameron Aquarium", "San Andrés", "North End", "all-inclusive resort", "splurge", 260, 250),
    ("Decameron San Luis", "San Andrés", "San Luis", "all-inclusive resort", "splurge", 240, 120),
    ("Anaira Hostel", "Leticia", "Downtown", "hostel", "budget", 30, 10),
    ("Hotel Anaconda", "Leticia", "Downtown", "hotel", "mid-range", 70, 50),
    ("Reserva Natural Tanimboca", "Leticia", "Km 11 on the road to Tarapacá", "eco-lodge", "mid-range", 120, 10),
    ("Waira Suites Hotel", "Leticia", "Downtown", "hotel", "splurge", 110, 30),
]

SCHEMA = """
CREATE TABLE hotels (
    hotel_id       INTEGER PRIMARY KEY,
    hotel_name     TEXT NOT NULL,
    city           TEXT NOT NULL,
    neighborhood   TEXT NOT NULL,
    property_type  TEXT NOT NULL,
    price_category TEXT NOT NULL CHECK (price_category IN ('budget', 'mid-range', 'splurge'))
);
CREATE TABLE room_availability (
    hotel_id            INTEGER NOT NULL REFERENCES hotels (hotel_id),
    night               DATE NOT NULL,
    available_rooms     INTEGER NOT NULL CHECK (available_rooms >= 0),
    price_per_night_usd REAL NOT NULL CHECK (price_per_night_usd >= 0),
    PRIMARY KEY (hotel_id, night)
);
CREATE INDEX idx_room_availability_night ON room_availability (night);
"""

DEFAULT_START = date(2026, 12, 1)
DEFAULT_END = date(2027, 12, 31)


def easter_sunday(year: int) -> date:
    """Gregorian Easter Sunday (the anonymous Gregorian algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    g = (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    weekday_shift = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * weekday_shift) // 451
    month, day = divmod(h + weekday_shift - 7 * m + 114, 31)
    return date(year, month, day + 1)


def season(night: date) -> tuple[float, float]:
    """(price multiplier, extra occupancy) for the travel season a night falls in."""
    if (night.month == 12 and night.day >= 15) or (night.month == 1 and night.day <= 15):
        return 1.40, 0.25  # Christmas, New Year and the January school holidays
    easter = easter_sunday(night.year)
    if easter - timedelta(days=8) <= night <= easter - timedelta(days=1):
        return 1.30, 0.20  # Holy Week (Semana Santa)
    if (night.month == 6 and night.day >= 15) or night.month == 7:
        return 1.15, 0.12  # mid-year school break
    return 1.0, 0.0


def build_hotels_db(path: Path = DB_PATH, start: date = DEFAULT_START, end: date = DEFAULT_END,
                    seed: int = 438) -> Path:
    rng = random.Random(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)

    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    nights = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    for hotel_id, (name, city, hood, kind, category, base, rooms) in enumerate(HOTELS, start=1):
        con.execute("INSERT INTO hotels VALUES (?, ?, ?, ?, ?, ?)", (hotel_id, name, city, hood, kind, category))
        base_occupancy = rng.uniform(0.50, 0.70)
        rows = []
        for night in nights:
            price_mult, extra_occupancy = season(night)
            weekend = night.weekday() in (4, 5)  # Friday and Saturday nights
            occupancy = base_occupancy + extra_occupancy + (0.12 if weekend else 0.0) + rng.gauss(0, 0.08)
            available = max(0, round(rooms * (1 - min(max(occupancy, 0.05), 1.0))))
            price = base * price_mult * (1.10 if weekend else 1.0) * rng.uniform(0.94, 1.06)
            rows.append((hotel_id, night.isoformat(), available, round(price)))
        con.executemany("INSERT INTO room_availability VALUES (?, ?, ?, ?)", rows)
    con.commit()
    con.close()
    tmp.replace(path)
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", type=date.fromisoformat, default=DEFAULT_START, help="first night (YYYY-MM-DD)")
    parser.add_argument("--end", type=date.fromisoformat, default=DEFAULT_END, help="last night (YYYY-MM-DD)")
    args = parser.parse_args()
    out = build_hotels_db(start=args.start, end=args.end)
    print(f"Wrote {len(HOTELS)} properties in {len({h[1] for h in HOTELS})} cities, "
          f"nights {args.start} to {args.end}, to {out}")
