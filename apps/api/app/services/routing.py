from __future__ import annotations

import math
import json
import subprocess
from dataclasses import dataclass
from typing import Protocol

import httpx
from app.config import settings
from app.schemas.routes import Coordinates, ManeuverInstruction, RoutingCosting
from app.services.outline_generation import route_fit_metrics, route_length_ratio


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

    def snap_drawn_trace(
        self, points: list[Coordinates], preview: bool = False, costing: RoutingCosting = "pedestrian"
    ) -> RoutedRoute:
        ...

    def route_through(self, points: list[Coordinates], costing: RoutingCosting = "bicycle") -> RoutedRoute:
        ...

    def grid_bearing(self, center: Coordinates, costing: RoutingCosting = "bicycle") -> float:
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

    def snap_drawn_trace(
        self, points: list[Coordinates], preview: bool = False, costing: RoutingCosting = "pedestrian"
    ) -> RoutedRoute:
        distance_miles = _polyline_distance_miles(points)
        speed_mph = 3 if costing == "pedestrian" else 12
        duration_seconds = round((distance_miles / speed_mph) * 3600)
        return RoutedRoute(
            geometry=points,
            distance_miles=round(distance_miles, 2),
            duration_seconds=duration_seconds,
            maneuvers=[
                ManeuverInstruction(
                    instruction=f"Follow mocked {'walking' if costing == 'pedestrian' else 'bicycle'} trace",
                    distanceMiles=round(distance_miles, 2),
                    durationSeconds=duration_seconds,
                )
            ],
            warnings=[],
        )

    def route_through(self, points: list[Coordinates], costing: RoutingCosting = "bicycle") -> RoutedRoute:
        return self.snap_drawn_trace(points, costing=costing)

    def grid_bearing(self, center: Coordinates, costing: RoutingCosting = "bicycle") -> float:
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

    def snap_drawn_trace(
        self, points: list[Coordinates], preview: bool = False, costing: RoutingCosting = "pedestrian"
    ) -> RoutedRoute:
        target_revisits = _route_revisit_count(points)
        target_reversals = _sharp_reversal_count(points)
        candidates: list[tuple[float, float, float, int, int, RoutedRoute]] = []
        tolerances = _drawing_tolerances(points)
        if preview:
            tolerances = tolerances[1:2]
        else:
            tolerances = tolerances[:2]

        grid_axis = self.grid_bearing(points[0], costing=costing)

        anchor_signatures: set[tuple[tuple[float, float], ...]] = set()
        for tolerance in tolerances:
            anchors = _simplify_drawn_trace(points, tolerance_miles=tolerance, max_anchors=22)
            anchor_options = [anchors] if preview else _anchor_variants(anchors)
            for anchor_option in anchor_options:
                signature = tuple((point.lat, point.lon) for point in anchor_option)
                if signature in anchor_signatures:
                    continue
                anchor_signatures.add(signature)

                heading_pairs = _endpoint_heading_candidates(anchor_option, grid_axis)
                if preview and heading_pairs:
                    start_heading, end_heading = heading_pairs[0]
                    route_options = [
                        self._route_drawn_anchors(anchor_option, (start_heading, end_heading), costing=costing)
                    ]
                else:
                    route_options = [self._route_drawn_anchors(anchor_option, costing=costing)]
                    for start_heading, end_heading in heading_pairs[:2]:
                        route_options.append(
                            self._route_drawn_anchors(anchor_option, (start_heading, end_heading), costing=costing)
                        )

                for routed in route_options:
                    if routed.fallback_segment_count or len(routed.geometry) < 2:
                        continue

                    fit_score, max_deviation = route_fit_metrics(points, routed.geometry)
                    length_ratio = route_length_ratio(points, routed.distance_miles)
                    extra_revisits = max(0, _route_revisit_count(routed.geometry) - target_revisits)
                    extra_u_turns = max(0, _u_turn_count(routed) - target_reversals)
                    score = (
                        fit_score
                        + max(0, length_ratio - 1) * 0.22
                        + extra_revisits * 0.4
                        + extra_u_turns * 0.45
                    )
                    candidates.append((score, max_deviation, length_ratio, extra_revisits, extra_u_turns, routed))

        if not candidates:
            return _failed_drawn_route(points, costing, f"Valhalla could not route through the defining {_activity_name(costing)} anchors.")

        target_length = _polyline_distance_miles(points)
        # A city block of lateral drift is often the cleanest legal navigation option.
        # Scale the allowance for longer drawings without accepting broad detours.
        allowed_drift = max(0.22, min(0.30, target_length * 0.06))
        acceptable = [
            candidate
            for candidate in candidates
            if candidate[1] <= allowed_drift
            and candidate[2] <= 2.15
            and candidate[3] <= 1
            and candidate[4] == 0
        ]
        if not acceptable:
            _, max_deviation, length_ratio, extra_revisits, _, _ = min(
                candidates,
                key=lambda candidate: (candidate[0], candidate[5].distance_miles),
            )
            return _failed_drawn_route(
                points,
                costing,
                f"The {_activity_name(costing)} network would add a large detour or unintended loop "
                f"({max_deviation:.2f} mi drift, {length_ratio:.1f}x distance, {extra_revisits} extra loops). "
                "Adjust the line toward nearby streets.",
            )

        _, max_deviation, length_ratio, extra_revisits, _, routed = min(
            acceptable,
            key=lambda candidate: (candidate[0], candidate[5].distance_miles),
        )

        warnings = list(routed.warnings)
        if max_deviation > 0.09 or length_ratio > 1.5 or extra_revisits:
            warnings.append(
                f"The {_activity_name(costing)} network changes part of the drawing; compare the black route with the red guide."
            )
        return RoutedRoute(
            geometry=routed.geometry,
            distance_miles=routed.distance_miles,
            duration_seconds=routed.duration_seconds,
            maneuvers=routed.maneuvers,
            warnings=_dedupe(warnings),
            fallback_segment_count=0,
        )

    def route_through(self, points: list[Coordinates], costing: RoutingCosting = "bicycle") -> RoutedRoute:
        return self._route_through_locations(points, costing=costing)

    def _route_drawn_anchors(
        self,
        points: list[Coordinates],
        endpoint_headings: tuple[float, float] | None = None,
        costing: RoutingCosting = "pedestrian",
    ) -> RoutedRoute:
        return self._route_through_locations(
            points, endpoint_headings, internal_type="break_through", costing=costing
        )

    def _route_through_locations(
        self,
        points: list[Coordinates],
        endpoint_headings: tuple[float, float] | None = None,
        internal_type: str = "through",
        costing: RoutingCosting = "bicycle",
    ) -> RoutedRoute:
        locations = [
            {
                "lat": point.lat,
                "lon": point.lon,
                "type": "break" if index in (0, len(points) - 1) else internal_type,
            }
            for index, point in enumerate(points)
        ]
        if endpoint_headings:
            for location, heading in zip((locations[0], locations[-1]), endpoint_headings):
                location.update({"heading": round(heading), "heading_tolerance": 28, "radius": 100})
        payload = {
            "locations": locations,
            "costing": costing,
            "costing_options": _costing_options(costing),
            "directions_options": {"units": "miles"},
        }

        try:
            return _parse_valhalla_response(self._post_route(payload), points[0], points[-1], costing=costing)
        except (httpx.HTTPError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as error:
            fallback_distance = _polyline_distance_miles(points)
            return RoutedRoute(
                geometry=points,
                distance_miles=fallback_distance,
                duration_seconds=round((fallback_distance / _fallback_speed(costing)) * 3600),
                maneuvers=[],
                warnings=[f"Valhalla could not route through the ordered anchors ({error.__class__.__name__})."],
                fallback_segment_count=1,
            )

    def grid_bearing(self, center: Coordinates, costing: RoutingCosting = "bicycle") -> float:
        latitude_delta = 0.004
        longitude_delta = latitude_delta / max(0.25, math.cos(math.radians(center.lat)))
        payload = {
            "locations": [
                {"lat": center.lat + north * latitude_delta, "lon": center.lon + east * longitude_delta}
                for north in (-1, 0, 1)
                for east in (-1, 0, 1)
            ],
            "costing": costing,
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


def route_revisit_count(geometry: list[Coordinates]) -> int:
    return _route_revisit_count(geometry)


def _parse_valhalla_response(
    payload: dict,
    origin: Coordinates,
    destination: Coordinates,
    costing: RoutingCosting = "bicycle",
) -> RoutedRoute:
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
    warnings = _navigation_warnings(maneuvers, costing)

    distance_miles = float(summary.get("length", _polyline_distance_miles(geometry)))
    duration_seconds = round(float(summary.get("time", (distance_miles / _fallback_speed(costing)) * 3600)))
    if not maneuvers:
        maneuvers = [
            ManeuverInstruction(
                instruction=f"Follow Valhalla {_activity_name(costing)} route",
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


def _navigation_warnings(maneuvers: list[ManeuverInstruction], costing: RoutingCosting) -> list[str]:
    if costing == "pedestrian":
        if any("ferry" in maneuver.instruction.lower() for maneuver in maneuvers):
            return ["Valhalla returned a walking route containing a ferry; review before starting."]
        return []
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


def _drawing_tolerances(points: list[Coordinates]) -> tuple[float, float, float]:
    length = _polyline_distance_miles(points)
    base = max(0.012, min(0.035, length / 140))
    return base, base * 2.4, base * 5


def _simplify_drawn_trace(points: list[Coordinates], tolerance_miles: float, max_anchors: int = 22) -> list[Coordinates]:
    if len(points) <= 2:
        return list(points)

    cleaned = [points[0]]
    for point in points[1:-1]:
        if _distance_miles(cleaned[-1], point) >= 0.006:
            cleaned.append(point)
    if not _same_coordinate(cleaned[-1], points[-1]):
        cleaned.append(points[-1])
    if len(cleaned) <= 2:
        return cleaned

    latitude = sum(point.lat for point in cleaned) / len(cleaned)
    projected = [_project_miles(point, latitude) for point in cleaned]
    tolerance = tolerance_miles
    selected = _rdp_indexes(projected, tolerance)
    while len(selected) > max_anchors:
        tolerance *= 1.35
        selected = _rdp_indexes(projected, tolerance)
    return [cleaned[index] for index in selected]


def _rdp_indexes(points: list[tuple[float, float]], tolerance: float) -> list[int]:
    selected = {0, len(points) - 1}

    def visit(start_index: int, end_index: int) -> None:
        start = points[start_index]
        end = points[end_index]
        furthest_index = -1
        furthest_distance = 0.0
        for index in range(start_index + 1, end_index):
            distance = _point_segment_distance(points[index], start, end)
            if distance > furthest_distance:
                furthest_distance = distance
                furthest_index = index
        if furthest_index >= 0 and furthest_distance > tolerance:
            selected.add(furthest_index)
            visit(start_index, furthest_index)
            visit(furthest_index, end_index)

    visit(0, len(points) - 1)
    return sorted(selected)


def _anchor_variants(anchors: list[Coordinates]) -> list[list[Coordinates]]:
    variants = [anchors]
    if len(anchors) > 5:
        variants.append([anchors[0], *anchors[2:-1:2], anchors[-1]])
        variants.append([anchors[0], *anchors[1:-1:2], anchors[-1]])
    return variants


def _project_miles(point: Coordinates, latitude: float) -> tuple[float, float]:
    return point.lon * 69 * math.cos(math.radians(latitude)), point.lat * 69


def _point_segment_distance(point: tuple[float, float], start: tuple[float, float], end: tuple[float, float]) -> float:
    delta_x = end[0] - start[0]
    delta_y = end[1] - start[1]
    length_squared = delta_x * delta_x + delta_y * delta_y
    if length_squared == 0:
        return math.dist(point, start)
    ratio = max(0, min(1, ((point[0] - start[0]) * delta_x + (point[1] - start[1]) * delta_y) / length_squared))
    closest = (start[0] + ratio * delta_x, start[1] + ratio * delta_y)
    return math.dist(point, closest)


def _route_revisit_count(points: list[Coordinates], cell_miles: float = 0.025) -> int:
    if len(points) < 3:
        return 0
    latitude = sum(point.lat for point in points) / len(points)
    seen_at_distance: dict[tuple[int, int], float] = {}
    distance_along = 0.0
    revisits = 0
    previous = points[0]
    for point in points:
        distance_along += _distance_miles(previous, point)
        previous = point
        x, y = _project_miles(point, latitude)
        cell = (round(x / cell_miles), round(y / cell_miles))
        prior_distance = seen_at_distance.get(cell)
        if prior_distance is not None and distance_along - prior_distance > 0.16:
            revisits += 1
            seen_at_distance[cell] = distance_along
        elif prior_distance is None:
            seen_at_distance[cell] = distance_along
    return revisits


def _endpoint_heading_candidates(points: list[Coordinates], grid_axis: float) -> list[tuple[float, float]]:
    if len(points) < 2:
        return []
    start_bearing = _bearing(points[0], points[1])
    end_bearing = _bearing(points[-2], points[-1])
    start_axes = _ordered_grid_headings(grid_axis, start_bearing)
    end_axes = _ordered_grid_headings(grid_axis, end_bearing)
    return _dedupe_pairs(
        [
            (start_axes[0], end_axes[0]),
            (start_axes[1], end_axes[0]),
            (start_axes[0], end_axes[1]),
        ]
    )


def _ordered_grid_headings(grid_axis: float, desired_bearing: float) -> tuple[float, float]:
    first_axis = _orient_heading(grid_axis, desired_bearing)
    second_axis = _orient_heading(grid_axis + 90, desired_bearing)
    return tuple(sorted((first_axis, second_axis), key=lambda heading: _angle_difference(heading, desired_bearing)))


def _orient_heading(axis: float, desired_bearing: float) -> float:
    forward = axis % 360
    reverse = (axis + 180) % 360
    return forward if _angle_difference(forward, desired_bearing) <= _angle_difference(reverse, desired_bearing) else reverse


def _bearing(start: Coordinates, end: Coordinates) -> float:
    latitude = math.radians((start.lat + end.lat) / 2)
    east = (end.lon - start.lon) * math.cos(latitude)
    north = end.lat - start.lat
    return math.degrees(math.atan2(east, north)) % 360


def _angle_difference(first: float, second: float) -> float:
    return abs((first - second + 180) % 360 - 180)


def _sharp_reversal_count(points: list[Coordinates]) -> int:
    reversals = 0
    for previous, current, following in zip(points, points[1:], points[2:]):
        incoming = _bearing(previous, current)
        outgoing = _bearing(current, following)
        if _angle_difference(incoming, outgoing) > 150:
            reversals += 1
    return reversals


def _u_turn_count(route: RoutedRoute) -> int:
    return sum("u-turn" in maneuver.instruction.lower() for maneuver in route.maneuvers)


def _dedupe_pairs(values: list[tuple[float, float]]) -> list[tuple[float, float]]:
    return list(dict.fromkeys((round(first, 1), round(second, 1)) for first, second in values))


def _costing_options(costing: RoutingCosting) -> dict:
    if costing == "pedestrian":
        return {
            "pedestrian": {
                "use_ferry": 0,
                "use_living_streets": 0.85,
                "use_tracks": 0.8,
            }
        }
    return {
        "bicycle": {
            "use_roads": 0.35,
            "use_tracks": 0.25,
            "use_ferry": 0,
            "use_living_streets": 0.75,
            "avoid_bad_surfaces": 0.8,
        }
    }


def _activity_name(costing: RoutingCosting) -> str:
    return "walking" if costing == "pedestrian" else "bicycle"


def _fallback_speed(costing: RoutingCosting) -> float:
    return 3 if costing == "pedestrian" else 10


def _failed_drawn_route(points: list[Coordinates], costing: RoutingCosting, warning: str) -> RoutedRoute:
    distance = _polyline_distance_miles(points)
    return RoutedRoute(
        geometry=points,
        distance_miles=distance,
        duration_seconds=round((distance / _fallback_speed(costing)) * 3600),
        maneuvers=[],
        warnings=[warning],
        fallback_segment_count=1,
    )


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
