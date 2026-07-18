from __future__ import annotations

import math
import json
import subprocess
from dataclasses import dataclass
from typing import Protocol

import httpx
from app.config import settings
from app.schemas.routes import Coordinates, ManeuverInstruction


@dataclass(frozen=True)
class RoutedRoute:
    geometry: list[Coordinates]
    distance_miles: float
    duration_seconds: int
    maneuvers: list[ManeuverInstruction]
    warnings: list[str]
    fallback_segment_count: int = 0


class RoutingProvider(Protocol):
    name: str

    def route(self, waypoints: list[Coordinates]) -> RoutedRoute:
        ...

    def trace(self, points: list[Coordinates]) -> RoutedRoute:
        ...

    def route_through(self, points: list[Coordinates]) -> RoutedRoute:
        ...

    def grid_bearing(self, center: Coordinates) -> float:
        ...


class MockRoutingProvider:
    name = "mock"

    def route(self, waypoints: list[Coordinates]) -> RoutedRoute:
        distance_miles = _polyline_distance_miles(waypoints)
        duration_seconds = round((distance_miles / 12) * 3600)
        return RoutedRoute(
            geometry=waypoints,
            distance_miles=round(distance_miles, 2),
            duration_seconds=duration_seconds,
            maneuvers=[
                ManeuverInstruction(
                    instruction="Follow mocked bicycle trace",
                    distanceMiles=round(distance_miles, 2),
                    durationSeconds=duration_seconds,
                )
            ],
            warnings=[],
            fallback_segment_count=0,
        )

    def trace(self, points: list[Coordinates]) -> RoutedRoute:
        return self.route(points)

    def route_through(self, points: list[Coordinates]) -> RoutedRoute:
        return self.route(points)

    def grid_bearing(self, center: Coordinates) -> float:
        return 0


class ValhallaRoutingProvider:
    name = "valhalla"

    def __init__(self, base_url: str | None = None, timeout_seconds: float | None = None, client: httpx.Client | None = None):
        self.base_url = (base_url or settings.valhalla_url).rstrip("/")
        self.timeout_seconds = timeout_seconds if timeout_seconds is not None else settings.valhalla_timeout_seconds
        self.client = client

    def route(self, waypoints: list[Coordinates]) -> RoutedRoute:
        merged_geometry: list[Coordinates] = []
        maneuvers: list[ManeuverInstruction] = []
        warnings: list[str] = []
        distance_miles = 0.0
        duration_seconds = 0
        fallback_segment_count = 0

        for index, (origin, destination) in enumerate(zip(waypoints, waypoints[1:])):
            segment = self._route_segment(origin, destination, index)
            warnings.extend(segment.warnings)
            fallback_segment_count += segment.fallback_segment_count
            distance_miles += segment.distance_miles
            duration_seconds += segment.duration_seconds
            maneuvers.extend(segment.maneuvers)
            merged_geometry = _merge_geometry(merged_geometry, segment.geometry)

        return RoutedRoute(
            geometry=merged_geometry,
            distance_miles=round(distance_miles, 2),
            duration_seconds=duration_seconds,
            maneuvers=maneuvers,
            warnings=_dedupe(warnings),
            fallback_segment_count=fallback_segment_count,
        )

    def trace(self, points: list[Coordinates]) -> RoutedRoute:
        payload = {
            "shape": [{"lat": point.lat, "lon": point.lon} for point in points],
            "costing": "bicycle",
            "shape_match": "map_snap",
            "costing_options": {
                "bicycle": {
                    "use_roads": 0.35,
                    "use_tracks": 0.25,
                    "use_ferry": 0,
                    "use_living_streets": 0.75,
                    "avoid_bad_surfaces": 0.8,
                }
            },
            "trace_options": {
                "gps_accuracy": 10,
                "search_radius": 60,
                "breakage_distance": 2000,
                "interpolation_distance": 10,
            },
            "directions_options": {"units": "miles"},
        }

        try:
            return _parse_valhalla_response(self._post_trace(payload), points[0], points[-1])
        except (httpx.HTTPError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as error:
            fallback_distance = _polyline_distance_miles(points)
            fallback_duration = round((fallback_distance / 10) * 3600)
            return RoutedRoute(
                geometry=points,
                distance_miles=fallback_distance,
                duration_seconds=fallback_duration,
                maneuvers=[],
                warnings=[f"Valhalla could not map-match this bicycle trace ({error.__class__.__name__})."],
                fallback_segment_count=1,
            )

    def route_through(self, points: list[Coordinates]) -> RoutedRoute:
        payload = {
            "locations": [
                {
                    "lat": point.lat,
                    "lon": point.lon,
                    "type": "break" if index in (0, len(points) - 1) else "through",
                }
                for index, point in enumerate(points)
            ],
            "costing": "bicycle",
            "costing_options": {
                "bicycle": {
                    "use_roads": 0.35,
                    "use_tracks": 0.25,
                    "use_ferry": 0,
                    "use_living_streets": 0.75,
                    "avoid_bad_surfaces": 0.8,
                }
            },
            "directions_options": {"units": "miles"},
        }

        try:
            return _parse_valhalla_response(self._post_route(payload), points[0], points[-1])
        except (httpx.HTTPError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as error:
            fallback_distance = _polyline_distance_miles(points)
            return RoutedRoute(
                geometry=points,
                distance_miles=fallback_distance,
                duration_seconds=round((fallback_distance / 10) * 3600),
                maneuvers=[],
                warnings=[f"Valhalla could not route through the outline anchors ({error.__class__.__name__})."],
                fallback_segment_count=1,
            )

    def grid_bearing(self, center: Coordinates) -> float:
        latitude_delta = 0.004
        longitude_delta = latitude_delta / max(0.25, math.cos(math.radians(center.lat)))
        payload = {
            "locations": [
                {"lat": center.lat + north * latitude_delta, "lon": center.lon + east * longitude_delta}
                for north in (-1, 0, 1)
                for east in (-1, 0, 1)
            ],
            "costing": "bicycle",
            "verbose": True,
        }
        try:
            response = self._post_locate(payload)
            headings = [
                float(location["edges"][0]["heading"])
                for location in response
                if location.get("edges") and location["edges"][0].get("heading") is not None
            ]
            return _dominant_grid_axis(headings)
        except (httpx.HTTPError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
            return 0

    def _route_segment(self, origin: Coordinates, destination: Coordinates, index: int) -> RoutedRoute:
        payload = {
            "locations": [
                {"lat": origin.lat, "lon": origin.lon, "type": "break"},
                {"lat": destination.lat, "lon": destination.lon, "type": "break"},
            ],
            "costing": "bicycle",
            "costing_options": {
                "bicycle": {
                    "use_roads": 0.35,
                    "use_tracks": 0.25,
                    "use_ferry": 0,
                    "use_living_streets": 0.75,
                    "avoid_bad_surfaces": 0.8,
                }
            },
            "directions_options": {"units": "miles"},
        }

        try:
            return _parse_valhalla_response(self._post_route(payload), origin, destination)
        except (httpx.HTTPError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as error:
            fallback_distance = _distance_miles(origin, destination)
            fallback_duration = round((fallback_distance / 10) * 3600)
            return RoutedRoute(
                geometry=[origin, destination],
                distance_miles=fallback_distance,
                duration_seconds=fallback_duration,
                maneuvers=[
                    ManeuverInstruction(
                        instruction=f"Fallback straight segment {index + 1}; Valhalla returned no bike route",
                        distanceMiles=round(fallback_distance, 2),
                        durationSeconds=fallback_duration,
                    )
                ],
                warnings=[f"No Valhalla bike route for segment {index + 1}; used fallback connector ({error.__class__.__name__})."],
                fallback_segment_count=1,
            )

    def _post_route(self, payload: dict) -> dict:
        try:
            return self._post_route_with_httpx(payload)
        except httpx.ConnectError as error:
            if self.client is not None or not _is_python_tls_failure(error):
                raise
            return self._post_route_with_curl(payload)

    def _post_trace(self, payload: dict) -> dict:
        try:
            return self._post_trace_with_httpx(payload)
        except httpx.ConnectError as error:
            if self.client is not None or not _is_python_tls_failure(error):
                raise
            return self._post_trace_with_curl(payload)

    def _post_locate(self, payload: dict) -> list[dict]:
        try:
            return self._post_locate_with_httpx(payload)
        except httpx.ConnectError as error:
            if self.client is not None or not _is_python_tls_failure(error):
                raise
            return self._post_locate_with_curl(payload)

    def _post_route_with_httpx(self, payload: dict) -> dict:
        if self.client is not None:
            response = self.client.post(f"{self.base_url}/route", json=payload, timeout=self.timeout_seconds)
        else:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(f"{self.base_url}/route", json=payload)
        response.raise_for_status()
        return response.json()

    def _post_trace_with_httpx(self, payload: dict) -> dict:
        if self.client is not None:
            response = self.client.post(f"{self.base_url}/trace_route", json=payload, timeout=self.timeout_seconds)
        else:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(f"{self.base_url}/trace_route", json=payload)
        response.raise_for_status()
        return response.json()

    def _post_locate_with_httpx(self, payload: dict) -> list[dict]:
        if self.client is not None:
            response = self.client.post(f"{self.base_url}/locate", json=payload, timeout=self.timeout_seconds)
        else:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(f"{self.base_url}/locate", json=payload)
        response.raise_for_status()
        return response.json()

    def _post_route_with_curl(self, payload: dict) -> dict:
        result = subprocess.run(
            [
                "curl",
                "-sS",
                "--fail",
                "--max-time",
                str(self.timeout_seconds),
                "-H",
                "Content-Type: application/json",
                "-X",
                "POST",
                f"{self.base_url}/route",
                "--data-binary",
                json.dumps(payload),
            ],
            capture_output=True,
            check=True,
            text=True,
        )
        return json.loads(result.stdout)

    def _post_trace_with_curl(self, payload: dict) -> dict:
        result = subprocess.run(
            [
                "curl",
                "-sS",
                "--fail",
                "--max-time",
                str(self.timeout_seconds),
                "-H",
                "Content-Type: application/json",
                "-X",
                "POST",
                f"{self.base_url}/trace_route",
                "--data-binary",
                json.dumps(payload),
            ],
            capture_output=True,
            check=True,
            text=True,
        )
        return json.loads(result.stdout)

    def _post_locate_with_curl(self, payload: dict) -> list[dict]:
        result = subprocess.run(
            [
                "curl",
                "-sS",
                "--fail",
                "--max-time",
                str(self.timeout_seconds),
                "-H",
                "Content-Type: application/json",
                "-X",
                "POST",
                f"{self.base_url}/locate",
                "--data-binary",
                json.dumps(payload),
            ],
            capture_output=True,
            check=True,
            text=True,
        )
        return json.loads(result.stdout)


def get_routing_provider() -> RoutingProvider:
    if settings.routing_provider == "mock":
        return MockRoutingProvider()
    return ValhallaRoutingProvider()


def coordinates_to_geojson(geometry: list[Coordinates]) -> dict:
    return {"type": "LineString", "coordinates": [[point.lon, point.lat] for point in geometry]}


def _parse_valhalla_response(payload: dict, origin: Coordinates, destination: Coordinates) -> RoutedRoute:
    trip = payload["trip"]
    legs = trip.get("legs", [])
    summary = trip.get("summary", {})
    geometry: list[Coordinates] = []
    maneuvers: list[ManeuverInstruction] = []

    for leg in legs:
        leg_geometry = _decode_polyline(leg["shape"]) if leg.get("shape") else [origin, destination]
        geometry = _merge_geometry(geometry, leg_geometry)
        for maneuver in leg.get("maneuvers", []):
            maneuvers.append(
                ManeuverInstruction(
                    instruction=maneuver.get("instruction", "Continue"),
                    distanceMiles=round(float(maneuver.get("length", 0)), 2),
                    durationSeconds=round(float(maneuver.get("time", 0))),
                )
            )

    if not geometry:
        geometry = [origin, destination]
    warnings = _bike_navigation_warnings(maneuvers)

    distance_miles = float(summary.get("length", _polyline_distance_miles(geometry)))
    duration_seconds = round(float(summary.get("time", (distance_miles / 12) * 3600)))
    if not maneuvers:
        maneuvers = [
            ManeuverInstruction(
                instruction="Follow Valhalla bicycle route",
                distanceMiles=round(distance_miles, 2),
                durationSeconds=duration_seconds,
            )
        ]

    return RoutedRoute(
        geometry=geometry,
        distance_miles=distance_miles,
        duration_seconds=duration_seconds,
        maneuvers=maneuvers,
        warnings=warnings,
        fallback_segment_count=0,
    )


def _is_python_tls_failure(error: httpx.ConnectError) -> bool:
    message = str(error).lower()
    return "ssl" in message and "handshake" in message


def _bike_navigation_warnings(maneuvers: list[ManeuverInstruction]) -> list[str]:
    non_bike_terms = ("ferry", "walk ")
    if any(any(term in maneuver.instruction.lower() for term in non_bike_terms) for maneuver in maneuvers):
        return ["Valhalla returned a bicycle route containing ferry or walk-style instructions; review before riding."]
    return []


def _decode_polyline(encoded: str, precision: int = 6) -> list[Coordinates]:
    coordinates: list[Coordinates] = []
    index = 0
    lat = 0
    lon = 0
    factor = 10**precision

    while index < len(encoded):
        lat_change, index = _decode_value(encoded, index)
        lon_change, index = _decode_value(encoded, index)
        lat += lat_change
        lon += lon_change
        coordinates.append(Coordinates(lat=lat / factor, lon=lon / factor))

    return coordinates


def _decode_value(encoded: str, index: int) -> tuple[int, int]:
    result = 0
    shift = 0

    while True:
        byte = ord(encoded[index]) - 63
        index += 1
        result |= (byte & 0x1F) << shift
        shift += 5
        if byte < 0x20:
            break

    value = ~(result >> 1) if result & 1 else result >> 1
    return value, index


def _merge_geometry(existing: list[Coordinates], next_geometry: list[Coordinates]) -> list[Coordinates]:
    if not existing:
        return list(next_geometry)
    if not next_geometry:
        return existing
    if _same_coordinate(existing[-1], next_geometry[0]):
        return [*existing, *next_geometry[1:]]
    return [*existing, *next_geometry]


def _polyline_distance_miles(points: list[Coordinates]) -> float:
    return sum(_distance_miles(a, b) for a, b in zip(points, points[1:]))


def _distance_miles(a: Coordinates, b: Coordinates) -> float:
    earth_radius_miles = 3958.7613
    lat1 = math.radians(a.lat)
    lat2 = math.radians(b.lat)
    delta_lat = math.radians(b.lat - a.lat)
    delta_lon = math.radians(b.lon - a.lon)
    haversine = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    return 2 * earth_radius_miles * math.asin(math.sqrt(haversine))


def _same_coordinate(a: Coordinates, b: Coordinates) -> bool:
    return abs(a.lat - b.lat) < 0.000001 and abs(a.lon - b.lon) < 0.000001


def _dominant_grid_axis(headings: list[float]) -> float:
    if not headings:
        return 0
    sine = sum(math.sin(math.radians(heading * 4)) for heading in headings)
    cosine = sum(math.cos(math.radians(heading * 4)) for heading in headings)
    axis = math.degrees(math.atan2(sine, cosine)) / 4
    return round(axis % 90, 1)


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))
