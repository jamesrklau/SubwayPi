
import csv
import io
import json
import os
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen


STOPS_URL = "https://rrgtfsfeeds.s3.amazonaws.com/gtfs_supplemented.zip"
MTA_STATIONS_URL = "https://data.ny.gov/resource/39hk-dx4f.json?$limit=5000"

BASE_DIR = Path(__file__).resolve().parent
CACHE_DIR = BASE_DIR / "data"
CACHE_FILE = CACHE_DIR / "station_configs.json"

ALLOWED_STATIONS = {
    "7 av",
    "47-50 sts-rockefeller ctr",
    "w 4 st-wash sq",
    "jay st-metrotech",
    "bergen st",
    "4 av-9 st",
}

FEED_FOR_ROUTE = {
    "1": "123456",
    "2": "123456",
    "3": "123456",
    "4": "123456",
    "5": "123456",
    "6": "123456",
    "7": "123456",
    "S": "123456",
    "A": "ACE",
    "C": "ACE",
    "E": "ACE",
    "B": "BDFM",
    "D": "BDFM",
    "F": "BDFM",
    "FX": "BDFM",
    "M": "BDFM",
    "G": "G",
    "J": "JZ",
    "Z": "JZ",
    "L": "L",
    "N": "NQRW",
    "Q": "NQRW",
    "R": "NQRW",
    "W": "NQRW",
}

def _load_station_metadata():
    """Download official MTA metadata, indexed by GTFS parent station ID."""
    print("Downloading MTA station metadata...")

    with urlopen(MTA_STATIONS_URL, timeout=30) as response:
        records = json.load(response)

    metadata = {}

    borough_names = {
        "M": "Manhattan",
        "Bk": "Brooklyn",
        "Q": "Queens",
        "Bx": "Bronx",
        "SI": "Staten Island",
    }

    for record in records:
        station_id = record.get("gtfs_stop_id")

        if not station_id:
            continue

        latitude = record.get("gtfs_latitude")
        longitude = record.get("gtfs_longitude")

        metadata[station_id] = {
            "borough": borough_names.get(
                record.get("borough"), record.get("borough")
            ),
            "mta_station_id": record.get("station_id"),
            "complex_id": record.get("complex_id"),
            "division": record.get("division"),
            "line": record.get("line"),
            "latitude": float(latitude) if latitude else None,
            "longitude": float(longitude) if longitude else None,
            "ada": record.get("ada") == "1",
            "north_direction_label": record.get(
                "north_direction_label"
            ),
            "south_direction_label": record.get(
                "south_direction_label"
            ),
        }

    print(f"MTA metadata loaded: {len(metadata)} stations")

    return metadata

def _read_csv(archive, filename):
    """Open a CSV member from the GTFS ZIP archive."""
    with archive.open(filename) as file:
        text = io.TextIOWrapper(file, encoding="utf-8")
        yield from csv.DictReader(text)


def _load_relevant_stops(archive):
    """Find supported parent stations and their platform stops."""

    parents = {}
    parent_ids = set()

    # First pass: identify supported parent stations.
    for stop in _read_csv(archive, "stops.txt"):
        name = stop.get("stop_name", "").strip()
        normalized = name.casefold()
        stop_id = stop.get("stop_id")

        if (
            stop.get("location_type") == "1"
            and normalized in ALLOWED_STATIONS
            and stop_id
        ):
            parents[stop_id] = {
                "stop_id": stop_id,
                "name": name,
            }

            parent_ids.add(stop_id)

    if not parents:
        raise RuntimeError("No supported stations were found in GTFS.")

    # Second pass: retain only platforms belonging to those parents.
    platforms = {parent_id: [] for parent_id in parent_ids}

    for stop in _read_csv(archive, "stops.txt"):
        parent_id = stop.get("parent_station")
        stop_id = stop.get("stop_id")

        if parent_id in parent_ids and stop_id:
            platforms[parent_id].append({
                "stop_id": stop_id,
                "stop_name": stop.get("stop_name", ""),
            })

    return parents, platforms

def _build_configurations(archive, station_metadata=None):
    """Build compact configurations for supported stations."""

    station_metadata = station_metadata or {}

    parents, platforms_by_parent = _load_relevant_stops(archive)

    station_data = {}

    # Each GTFS parent station gets its own configuration.
    for parent_id, parent_record in parents.items():

        platform_records = platforms_by_parent[parent_id]

        platform_ids = {
            platform["stop_id"] for platform in platform_records
        }

        directions = {
            "northbound": [],
            "southbound": [],
            "unknown": [],
        }

        for platform in platform_records:
            stop_id = platform["stop_id"]

            if stop_id.endswith("N"):
                direction = "northbound"
            elif stop_id.endswith("S"):
                direction = "southbound"
            else:
                direction = "unknown"

            directions[direction].append(platform)

        for items in directions.values():
            items.sort(key=lambda item: item["stop_id"])

        station_data[parent_id] = {
            "station_id": parent_id,
            "station_ids": [parent_id],
            "name": parent_record["name"],
            "platforms": directions,
            "platform_ids": platform_ids,
            "routes": set(),
        }

    all_platform_ids = set()
    platform_to_station = {}

    for station_id, station in station_data.items():
        for platform_id in station["platform_ids"]:
            all_platform_ids.add(platform_id)
            platform_to_station[platform_id] = station_id

    # Find only trips that serve our supported platforms.
    relevant_trip_ids = set()

    trips_by_station = {
        station_id: set() for station_id in station_data
    }

    for stop_time in _read_csv(archive, "stop_times.txt"):
        stop_id = stop_time.get("stop_id")
        trip_id = stop_time.get("trip_id")

        if stop_id not in all_platform_ids or not trip_id:
            continue

        relevant_trip_ids.add(trip_id)

        station_id = platform_to_station[stop_id]
        trips_by_station[station_id].add(trip_id)

    # Retain route IDs only for relevant trips.
    relevant_routes = {}

    for trip in _read_csv(archive, "trips.txt"):
        trip_id = trip.get("trip_id")
        route_id = trip.get("route_id")

        if trip_id in relevant_trip_ids and route_id:
            relevant_routes[trip_id] = route_id

    # Load only route records referenced by those trips.
    route_names = {}
    required_route_ids = set(relevant_routes.values())

    for route in _read_csv(archive, "routes.txt"):
        route_id = route.get("route_id")

        if route_id in required_route_ids:
            route_names[route_id] = (
                route.get("route_short_name") or route_id
            )

    # Assemble each station's final configuration.
    configurations = {}

    for station_id, station in station_data.items():
        serving_routes = set()

        for trip_id in trips_by_station[station_id]:
            route_id = relevant_routes.get(trip_id)
            route_name = route_names.get(route_id)

            if route_name:
                serving_routes.add(route_name)

        feeds = set()
        unmapped_routes = []

        for route in sorted(serving_routes):
            feed = FEED_FOR_ROUTE.get(route)

            if feed:
                feeds.add(feed)
            else:
                unmapped_routes.append(route)

        metadata = station_metadata.get(station_id, {})

        configurations[station_id] = {
            "station_id": station_id,
            "station_ids": [station_id],
            "name": station["name"],
            "borough": metadata.get("borough"),
            "mta_station_id": metadata.get("mta_station_id"),
            "complex_id": metadata.get("complex_id"),
            "division": metadata.get("division"),
            "line": metadata.get("line"),
            "latitude": metadata.get("latitude"),
            "longitude": metadata.get("longitude"),
            "ada": metadata.get("ada"),
            "north_direction_label": metadata.get(
                "north_direction_label"
            ),
            "south_direction_label": metadata.get(
                "south_direction_label"
            ),
            "platforms": station["platforms"],
            "routes": sorted(serving_routes),
            "feeds": sorted(feeds),
            "unmapped_routes": unmapped_routes,
        }

    return configurations

def build_station_cache():
    """Download GTFS once and write compact station configurations."""
    print("Downloading static GTFS data...")

    with urlopen(STOPS_URL, timeout=30) as response:
        data = response.read()

    print(f"Downloaded {len(data):,} bytes.")
    station_metadata = _load_station_metadata()

    print("Building station configurations...")

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        configurations = _build_configurations(
            archive,
            station_metadata,
        )

    if not configurations:
        raise RuntimeError("No station configurations were generated.")

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "stations": configurations,
    }

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    temporary_file = CACHE_FILE.with_suffix(".json.tmp")

    with temporary_file.open("w", encoding="utf-8") as file:
        json.dump(payload, file, separators=(",", ":"))
        file.flush()
        os.fsync(file.fileno())

    os.replace(temporary_file, CACHE_FILE)

    print(f"Station cache saved: {CACHE_FILE}")
    print(f"Stations generated: {len(configurations)}")

    for config in configurations.values():
        print(
            f"  {config['name']}: "
            f"{', '.join(config['routes'])} "
            f"(feeds: {', '.join(config['feeds'])})"
        )

    return configurations


def load_station_cache():
    """Load the compact station configuration cache."""
    if not CACHE_FILE.exists():
        raise RuntimeError(
            f"Station cache not found: {CACHE_FILE}. "
            "Run python stations.py --build-cache first."
        )

    try:
        with CACHE_FILE.open("r", encoding="utf-8") as file:
            payload = json.load(file)

        configurations = payload["stations"]

        if not configurations:
            raise ValueError("Station cache is empty.")

        return configurations

    except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
        raise RuntimeError(
            f"Could not load station cache: {error}"
        ) from error


def get_station_list(configurations):
    """Return the station list with identifying metadata."""

    return sorted(
        [
            {
                "station_id": config["station_id"],
                "name": config["name"],
                "borough": config.get("borough"),
                "line": config.get("line"),
                "routes": config["routes"],
                "latitude": config.get("latitude"),
                "longitude": config.get("longitude"),
                "ada": config.get("ada"),
            }
            for config in configurations.values()
        ],
        key=lambda station: (
            station["borough"] or "",
            station["name"].casefold(),
            station["station_id"],
        ),
    )

def get_station_config(configurations, station_id):
    """Return a cached configuration by station ID."""
    config = configurations.get(station_id)

    if config is None:
        raise ValueError(f"Unknown station ID: {station_id}")

    return config


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Build or inspect the SubwayPi station cache."
    )
    parser.add_argument(
        "--build-cache",
        action="store_true",
        help="Download GTFS and build the station cache.",
    )
    args = parser.parse_args()

    if args.build_cache:
        build_station_cache()
    else:
        print("Use: python stations.py --build-cache")
