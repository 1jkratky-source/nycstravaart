from __future__ import annotations

import math
import statistics
import time
from dataclasses import dataclass

import httpx

from app.config import settings
from app.schemas.routes import Coordinates


@dataclass(frozen=True)
class StreetGrid:
    axis_degrees: float
    axis_step_miles: float
    cross_step_miles: float
    intersections: list[Coordinates]
    source: str


_CACHE: dict[tuple[float, float], tuple[float, StreetGrid]] = {}


def load_street_grid(center: Coordinates) -> StreetGrid:
    key = (round(center.lat, 3), round(center.lon, 3))
    cached = _CACHE.get(key)
    if cached and cached[0] > time.monotonic():
        return cached[1]

    try:
        grid = _fetch_street_grid(center)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        grid = fallback_street_grid(center)
    _CACHE[key] = (time.monotonic() + 900, grid)
    return grid


def fallback_street_grid(center: Coordinates, axis_degrees: float = 0) -> StreetGrid:
    return StreetGrid(
        axis_degrees=axis_degrees,
        axis_step_miles=0.09,
        cross_step_miles=0.09,
        intersections=[],
        source="estimated",
    )


def _fetch_street_grid(center: Coordinates) -> StreetGrid:
    latitude_delta = 0.013
    longitude_delta = latitude_delta / max(0.25, math.cos(math.radians(center.lat)))
    query = f"""
[out:json][timeout:12];
way({center.lat - latitude_delta},{center.lon - longitude_delta},{center.lat + latitude_delta},{center.lon + longitude_delta})
  [highway]
  [highway!~"motorway|motorway_link|trunk|trunk_link|steps|construction"]
  [access!~"private|no"]
  [bicycle!="no"];
out tags body geom;
""".strip()
    response = httpx.post(
        settings.overpass_url,
        data={"data": query},
        headers={"User-Agent": "BikeArt/0.1 contact:github.com/1jkratky-source/nycstravaart"},
        timeout=settings.overpass_timeout_seconds,
    )
    response.raise_for_status()
    return street_grid_from_overpass(center, response.json())


def street_grid_from_overpass(center: Coordinates, payload: dict) -> StreetGrid:
    elements = payload["elements"]
    nodes = {
        int(element["id"]): Coordinates(lat=float(element["lat"]), lon=float(element["lon"]))
        for element in elements
        if element.get("type") == "node" and "lat" in element and "lon" in element
    }
    for element in elements:
        if element.get("type") != "way":
            continue
        for node_id, geometry in zip(element.get("nodes", []), element.get("geometry", [])):
            if geometry and "lat" in geometry and "lon" in geometry:
                nodes[int(node_id)] = Coordinates(lat=float(geometry["lat"]), lon=float(geometry["lon"]))
    ways = [
        [int(node_id) for node_id in element.get("nodes", []) if int(node_id) in nodes]
        for element in elements
        if element.get("type") == "way" and _bike_usable(element.get("tags", {}))
    ]
    ways = [way for way in ways if len(way) >= 2]
    if not ways:
        raise ValueError("OSM returned no usable streets")

    adjacency: dict[int, set[int]] = {}
    headings: list[float] = []
    for way in ways:
        for first_id, second_id in zip(way, way[1:]):
            adjacency.setdefault(first_id, set()).add(second_id)
            adjacency.setdefault(second_id, set()).add(first_id)
            length = _distance_miles(nodes[first_id], nodes[second_id])
            if length >= 0.008:
                headings.extend([_bearing(nodes[first_id], nodes[second_id])] * max(1, round(length / 0.025)))

    axis = _dominant_axis(headings)
    significant = {node_id for node_id, neighbors in adjacency.items() if len(neighbors) != 2}
    segments = _street_segments(ways, nodes, significant)
    axis_lengths = [length for bearing, length in segments if _axis_difference(bearing, axis) <= 30]
    cross_lengths = [length for bearing, length in segments if _axis_difference(bearing, axis + 90) <= 30]
    all_lengths = [length for _, length in segments]
    default_step = _bounded_median(all_lengths, 0.09)
    intersections = [nodes[node_id] for node_id in significant if len(adjacency.get(node_id, ())) >= 3]
    intersections.sort(key=lambda point: _distance_miles(center, point))

    return StreetGrid(
        axis_degrees=axis,
        axis_step_miles=_bounded_median(axis_lengths, default_step),
        cross_step_miles=_bounded_median(cross_lengths, default_step),
        intersections=intersections[:1800],
        source="openstreetmap",
    )


def nearest_intersection(point: Coordinates, grid: StreetGrid, maximum_miles: float = 0.20) -> Coordinates:
    if not grid.intersections:
        return point
    nearest = min(grid.intersections, key=lambda candidate: _distance_miles(point, candidate))
    return nearest if _distance_miles(point, nearest) <= maximum_miles else point


def _street_segments(
    ways: list[list[int]], nodes: dict[int, Coordinates], significant: set[int]
) -> list[tuple[float, float]]:
    segments: list[tuple[float, float]] = []
    for way in ways:
        start_id = way[0]
        distance = 0.0
        for index, (first_id, second_id) in enumerate(zip(way, way[1:]), start=1):
            distance += _distance_miles(nodes[first_id], nodes[second_id])
            if second_id in significant or index == len(way) - 1:
                if 0.015 <= distance <= 0.45:
                    segments.append((_bearing(nodes[start_id], nodes[second_id]), distance))
                start_id = second_id
                distance = 0.0
    return segments


def _bike_usable(tags: dict) -> bool:
    highway = tags.get("highway", "")
    grid_highways = {
        "primary",
        "primary_link",
        "secondary",
        "secondary_link",
        "tertiary",
        "tertiary_link",
        "residential",
        "living_street",
        "unclassified",
    }
    if highway not in grid_highways:
        return False
    if tags.get("access") in {"private", "no"} or tags.get("bicycle") == "no":
        return False
    return True


def _dominant_axis(headings: list[float]) -> float:
    if not headings:
        return 0
    folded = [heading % 90 for heading in headings]
    radians = [math.radians(value * 4) for value in folded]
    angle = math.atan2(sum(math.sin(value) for value in radians), sum(math.cos(value) for value in radians))
    return round((math.degrees(angle) / 4) % 90, 1)


def _axis_difference(first: float, second: float) -> float:
    return min(abs((first - second) % 180), abs((second - first) % 180))


def _bounded_median(values: list[float], fallback: float) -> float:
    if not values:
        return fallback
    return round(max(0.035, min(0.22, statistics.median(values))), 4)


def _bearing(start: Coordinates, end: Coordinates) -> float:
    latitude = math.radians((start.lat + end.lat) / 2)
    east = (end.lon - start.lon) * math.cos(latitude)
    north = end.lat - start.lat
    return math.degrees(math.atan2(east, north)) % 360


def _distance_miles(first: Coordinates, second: Coordinates) -> float:
    latitude = math.radians((first.lat + second.lat) / 2)
    north = (second.lat - first.lat) * 69
    east = (second.lon - first.lon) * 69 * math.cos(latitude)
    return math.hypot(north, east)
