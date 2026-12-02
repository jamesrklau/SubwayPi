
import csv
import io
import zipfile

import pytest

from stations import _build_configurations


@pytest.fixture
def station_archive():
    """Create a small in-memory GTFS archive for testing."""

    files = {
        "stops.txt": [
            {
                "stop_id": "JAY",
                "stop_name": "Jay St-MetroTech",
                "location_type": "1",
                "parent_station": "",
            },
            {
                "stop_id": "A41N",
                "stop_name": "Jay St-MetroTech",
                "location_type": "0",
                "parent_station": "JAY",
            },
            {
                "stop_id": "A41S",
                "stop_name": "Jay St-MetroTech",
                "location_type": "0",
                "parent_station": "JAY",
            },
            {
                "stop_id": "R29N",
                "stop_name": "Jay St-MetroTech",
                "location_type": "0",
                "parent_station": "JAY",
            },
            {
                "stop_id": "R29S",
                "stop_name": "Jay St-MetroTech",
                "location_type": "0",
                "parent_station": "JAY",
            },
            {
                "stop_id": "D14",
                "stop_name": "7 Av",
                "location_type": "1",
                "parent_station": "",
            },
            {
                "stop_id": "D14N",
                "stop_name": "7 Av",
                "location_type": "0",
                "parent_station": "D14",
            },
            {
                "stop_id": "D25",
                "stop_name": "7 Av",
                "location_type": "1",
                "parent_station": "",
            },
            {
                "stop_id": "D25N",
                "stop_name": "7 Av",
                "location_type": "0",
                "parent_station": "D25",
            },
        ],
        "routes.txt": [
            {"route_id": "A", "route_short_name": "A"},
            {"route_id": "C", "route_short_name": "C"},
            {"route_id": "R", "route_short_name": "R"},
            {"route_id": "B", "route_short_name": "B"},
            {"route_id": "Q", "route_short_name": "Q"},
        ],
        "trips.txt": [
            {"trip_id": "trip-a", "route_id": "A"},
            {"trip_id": "trip-c", "route_id": "C"},
            {"trip_id": "trip-r", "route_id": "R"},
            {"trip_id": "trip-b", "route_id": "B"},
            {"trip_id": "trip-q", "route_id": "Q"},
        ],
        "stop_times.txt": [
            {"trip_id": "trip-a", "stop_id": "A41N"},
            {"trip_id": "trip-c", "stop_id": "A41S"},
            {"trip_id": "trip-r", "stop_id": "R29N"},
            {"trip_id": "trip-r", "stop_id": "R29S"},
            {"trip_id": "trip-b", "stop_id": "D14N"},
            {"trip_id": "trip-q", "stop_id": "D25N"},
        ],
    }

    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w") as archive:
        for filename, rows in files.items():
            text = io.StringIO()
            writer = csv.DictWriter(
                text,
                fieldnames=rows[0].keys(),
            )
            writer.writeheader()
            writer.writerows(rows)

            archive.writestr(filename, text.getvalue())

    buffer.seek(0)

    with zipfile.ZipFile(buffer) as archive:
        yield archive


@pytest.fixture
def station_metadata():
    return {
        "JAY": {
            "borough": "Brooklyn",
            "line": "IND",
            "latitude": 40.6925,
            "longitude": -73.9872,
            "ada": True,
        },
        "D14": {
            "borough": "Manhattan",
            "line": "Queens Blvd",
        },
        "D25": {
            "borough": "Brooklyn",
            "line": "Broadway - Brighton",
        },
    }


def test_discovers_station_platforms_and_directions(
    station_archive,
    station_metadata,
):
    configurations = _build_configurations(
        station_archive,
        station_metadata,
    )

    config = configurations["JAY"]

    assert config["station_id"] == "JAY"

    assert [
        platform["stop_id"]
        for platform in config["platforms"]["northbound"]
    ] == ["A41N", "R29N"]

    assert [
        platform["stop_id"]
        for platform in config["platforms"]["southbound"]
    ] == ["A41S", "R29S"]


def test_discovers_relevant_routes_and_feeds(
    station_archive,
    station_metadata,
):
    configurations = _build_configurations(
        station_archive,
        station_metadata,
    )

    config = configurations["JAY"]

    assert config["routes"] == ["A", "C", "R"]
    assert config["feeds"] == ["ACE", "NQRW"]
    assert config["unmapped_routes"] == []


def test_station_metadata_is_attached(
    station_archive,
    station_metadata,
):
    configurations = _build_configurations(
        station_archive,
        station_metadata,
    )

    config = configurations["JAY"]

    assert config["borough"] == "Brooklyn"
    assert config["line"] == "IND"
    assert config["latitude"] == 40.6925
    assert config["longitude"] == -73.9872
    assert config["ada"] is True


def test_same_station_name_produces_separate_configurations(
    station_archive,
    station_metadata,
):
    configurations = _build_configurations(
        station_archive,
        station_metadata,
    )

    assert "D14" in configurations
    assert "D25" in configurations

    assert configurations["D14"]["name"] == "7 Av"
    assert configurations["D25"]["name"] == "7 Av"

    assert configurations["D14"]["borough"] == "Manhattan"
    assert configurations["D25"]["borough"] == "Brooklyn"

    assert configurations["D14"]["routes"] == ["B"]
    assert configurations["D25"]["routes"] == ["Q"]


def test_missing_metadata_does_not_break_configuration(
    station_archive,
):
    configurations = _build_configurations(station_archive)

    assert configurations["JAY"]["borough"] is None
    assert configurations["JAY"]["routes"] == ["A", "C", "R"]
