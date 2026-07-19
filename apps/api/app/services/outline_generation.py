from __future__ import annotations

import math

from app.schemas.routes import Coordinates
from app.services.street_grid import StreetGrid, nearest_intersection

SUPPORTED_OUTLINES = (
    "airplane",
    "bike",
    "cat",
    "circle",
    "coffee cup",
    "dog",
    "fish",
    "flower",
    "heart",
    "lightning bolt",
    "shark",
    "square",
    "star",
    "triangle",
)


def generate_outline(
    prompt: str,
    start: Coordinates,
    point_count: int = 42,
    rotation_degrees: float = 0,
    anchor_index: int = 0,
    latitude_scale: float = 0.0075,
) -> tuple[str, list[Coordinates]]:
    shape_name = parse_shape_name(prompt)
    keypoints = _rotate_keypoints(_keypoints(shape_name), anchor_index)
    normalized = _interpolate_closed(keypoints, point_count)
    return shape_name, _to_geographic(normalized, start, rotation_degrees, latitude_scale)


def generate_route_anchors(
    prompt: str,
    start: Coordinates,
    rotation_degrees: float = 0,
    anchor_index: int = 0,
    latitude_scale: float = 0.0075,
) -> tuple[str, list[Coordinates]]:
    shape_name = parse_shape_name(prompt)
    keypoints = _rotate_keypoints(_keypoints(shape_name), anchor_index)
    if len(keypoints) > 12:
        indexes = [round(index * len(keypoints) / 12) % len(keypoints) for index in range(12)]
        keypoints = [keypoints[index] for index in indexes]
    return shape_name, _to_geographic([*keypoints, keypoints[0]], start, rotation_degrees, latitude_scale)


def generate_pixel_route(
    prompt: str,
    start: Coordinates,
    grid: StreetGrid,
    anchor_index: int = 0,
    half_size_miles: float = 0.55,
    max_anchors: int = 20,
) -> tuple[str, list[Coordinates], list[Coordinates]]:
    shape_name = parse_shape_name(prompt)
    x_cells = max(3, min(12, round(half_size_miles / grid.axis_step_miles)))
    y_cells = max(3, min(12, round(half_size_miles / grid.cross_step_miles)))
    pixel_path, defining_pixels = _pixel_path(_keypoints(shape_name), x_cells, y_cells)
    open_path = pixel_path[:-1]
    normalized_index = anchor_index % len(open_path)
    rotated_pixels = [*open_path[normalized_index:], *open_path[:normalized_index], open_path[normalized_index]]
    target = _pixel_to_geographic(rotated_pixels, start, grid)

    defining_indexes = {
        index
        for index, pixel in enumerate(rotated_pixels[:-1])
        if pixel in defining_pixels
    }
    selected = {0, len(target) - 1, *defining_indexes}
    for index in range(1, max_anchors - 1):
        if len(selected) >= max_anchors:
            break
        selected.add(round(index * (len(target) - 1) / (max_anchors - 1)))
    if len(selected) > max_anchors:
        required = {0, len(target) - 1}
        defining_order = sorted(defining_indexes, key=lambda index: index)
        remaining = max_anchors - len(required)
        required.update(defining_order[:remaining])
        selected = required

    maximum_snap = min(0.20, max(grid.axis_step_miles, grid.cross_step_miles) * 0.9)
    anchors: list[Coordinates] = []
    for index in sorted(selected):
        point = start if index in (0, len(target) - 1) else nearest_intersection(target[index], grid, maximum_snap)
        if not anchors or point != anchors[-1]:
            anchors.append(point)
    if anchors[-1] != start:
        anchors.append(start)
    return shape_name, target, anchors


def pixel_outline(prompt: str, x_cells: int = 6, y_cells: int = 6) -> list[tuple[int, int]]:
    return _pixel_path(_keypoints(parse_shape_name(prompt)), x_cells, y_cells)[0]


def pixel_anchor_options(prompt: str, x_cells: int = 6, y_cells: int = 6) -> list[int]:
    path = pixel_outline(prompt, x_cells, y_cells)[:-1]
    return sorted({0, len(path) // 4, len(path) // 2, (len(path) * 3) // 4})


def outline_anchor_options(prompt: str) -> list[int]:
    keypoint_count = len(_keypoints(parse_shape_name(prompt)))
    return sorted({0, keypoint_count // 4, keypoint_count // 2, (keypoint_count * 3) // 4})


def _rotate_keypoints(keypoints: list[tuple[float, float]], anchor_index: int) -> list[tuple[float, float]]:
    normalized_index = anchor_index % len(keypoints)
    return [*keypoints[normalized_index:], *keypoints[:normalized_index]]


def _to_geographic(
    normalized: list[tuple[float, float]],
    start: Coordinates,
    rotation_degrees: float,
    latitude_scale: float,
) -> list[Coordinates]:
    anchor_x, anchor_y = normalized[0]
    longitude_scale = latitude_scale / max(0.25, math.cos(math.radians(start.lat)))
    angle = math.radians(rotation_degrees)
    geometry = [
        Coordinates(
            lat=round(start.lat + ((x - anchor_x) * math.sin(angle) + (y - anchor_y) * math.cos(angle)) * latitude_scale, 6),
            lon=round(start.lon + ((x - anchor_x) * math.cos(angle) - (y - anchor_y) * math.sin(angle)) * longitude_scale, 6),
        )
        for x, y in normalized
    ]
    geometry[0] = start
    geometry[-1] = start
    return geometry


def _pixel_path(
    keypoints: list[tuple[float, float]], x_cells: int, y_cells: int
) -> tuple[list[tuple[int, int]], set[tuple[int, int]]]:
    quantized = [(round(x * x_cells), round(y * y_cells)) for x, y in keypoints]
    defining = set(quantized)
    closed = [*quantized, quantized[0]]
    path: list[tuple[int, int]] = [closed[0]]
    for destination in closed[1:]:
        for point in _orthogonal_steps(path[-1], destination):
            if point != path[-1]:
                path.append(point)
    return path, defining


def _orthogonal_steps(start: tuple[int, int], end: tuple[int, int]) -> list[tuple[int, int]]:
    current_x, current_y = start
    delta_x = end[0] - current_x
    delta_y = end[1] - current_y
    x_total = abs(delta_x)
    y_total = abs(delta_y)
    x_done = 0
    y_done = 0
    result: list[tuple[int, int]] = []
    while x_done < x_total or y_done < y_total:
        next_x_progress = (x_done + 1) / x_total if x_done < x_total else float("inf")
        next_y_progress = (y_done + 1) / y_total if y_done < y_total else float("inf")
        if next_x_progress <= next_y_progress:
            current_x += 1 if delta_x > 0 else -1
            x_done += 1
        else:
            current_y += 1 if delta_y > 0 else -1
            y_done += 1
        result.append((current_x, current_y))
    return result


def _pixel_to_geographic(
    pixels: list[tuple[int, int]], start: Coordinates, grid: StreetGrid
) -> list[Coordinates]:
    anchor_x, anchor_y = pixels[0]
    axis = math.radians(grid.axis_degrees)
    cross = math.radians(grid.axis_degrees + 90)
    longitude_miles = 69 * max(0.25, math.cos(math.radians(start.lat)))
    geometry: list[Coordinates] = []
    for x, y in pixels:
        along_miles = (x - anchor_x) * grid.axis_step_miles
        cross_miles = (y - anchor_y) * grid.cross_step_miles
        north = along_miles * math.cos(axis) + cross_miles * math.cos(cross)
        east = along_miles * math.sin(axis) + cross_miles * math.sin(cross)
        geometry.append(
            Coordinates(
                lat=round(start.lat + north / 69, 6),
                lon=round(start.lon + east / longitude_miles, 6),
            )
        )
    geometry[0] = start
    geometry[-1] = start
    return geometry


def route_anchors(outline: list[Coordinates], anchor_count: int = 10) -> list[Coordinates]:
    last_index = len(outline) - 1
    evenly_spaced = {round(index * last_index / 5) for index in range(6)}
    turns = sorted(
        range(1, last_index),
        key=lambda index: _turn_score(outline[index - 1], outline[index], outline[index + 1]),
        reverse=True,
    )
    selected = set(evenly_spaced)
    for index in turns:
        if len(selected) >= anchor_count:
            break
        selected.add(index)
    selected.add(0)
    selected.add(last_index)
    return [outline[index] for index in sorted(selected)]


def route_fit_metrics(target_outline: list[Coordinates], route_geometry: list[Coordinates]) -> tuple[float, float]:
    if len(target_outline) < 2 or len(route_geometry) < 2:
        return float("inf"), float("inf")

    latitude = sum(point.lat for point in target_outline) / len(target_outline)
    projected_target = [_project_miles(point, latitude) for point in target_outline]
    route_step = max(1, len(route_geometry) // 120)
    projected_route = [_project_miles(point, latitude) for point in route_geometry[::route_step]]
    if projected_route[-1] != _project_miles(route_geometry[-1], latitude):
        projected_route.append(_project_miles(route_geometry[-1], latitude))

    route_drifts = [_distance_to_polyline(point, projected_target) for point in projected_route]
    target_misses = [_distance_to_polyline(point, projected_route) for point in projected_target]
    average_drift = sum(route_drifts) / len(route_drifts)
    max_drift = max(route_drifts)
    max_target_miss = max(target_misses)
    score = average_drift + max_drift * 1.25 + max_target_miss * 0.75
    return score, max(max_drift, max_target_miss)


def route_length_ratio(target_outline: list[Coordinates], routed_distance_miles: float) -> float:
    target_length = sum(_coordinate_distance_miles(start, end) for start, end in zip(target_outline, target_outline[1:]))
    return float("inf") if target_length == 0 else routed_distance_miles / target_length


def _coordinate_distance_miles(start: Coordinates, end: Coordinates) -> float:
    latitude = (start.lat + end.lat) / 2
    north = (end.lat - start.lat) * 69
    east = (end.lon - start.lon) * 69 * math.cos(math.radians(latitude))
    return math.hypot(north, east)


def _project_miles(point: Coordinates, latitude: float) -> tuple[float, float]:
    return point.lon * 69 * math.cos(math.radians(latitude)), point.lat * 69


def _distance_to_polyline(point: tuple[float, float], polyline: list[tuple[float, float]]) -> float:
    return min(_distance_to_segment(point, start, end) for start, end in zip(polyline, polyline[1:]))


def _distance_to_segment(point: tuple[float, float], start: tuple[float, float], end: tuple[float, float]) -> float:
    delta_x = end[0] - start[0]
    delta_y = end[1] - start[1]
    length_squared = delta_x * delta_x + delta_y * delta_y
    if length_squared == 0:
        return math.dist(point, start)
    ratio = max(0, min(1, ((point[0] - start[0]) * delta_x + (point[1] - start[1]) * delta_y) / length_squared))
    closest = (start[0] + ratio * delta_x, start[1] + ratio * delta_y)
    return math.dist(point, closest)


def _turn_score(previous: Coordinates, current: Coordinates, following: Coordinates) -> float:
    first = math.atan2(current.lat - previous.lat, current.lon - previous.lon)
    second = math.atan2(following.lat - current.lat, following.lon - current.lon)
    delta = abs(second - first)
    return min(delta, math.tau - delta)


def parse_shape_name(prompt: str) -> str:
    normalized = " ".join(prompt.lower().strip().replace("-", " ").split())
    aliases = {
        "plane": "airplane",
        "bicycle": "bike",
        "cat head": "cat",
        "cup": "coffee cup",
        "coffee mug": "coffee cup",
        "dog head": "dog",
        "lightning": "lightning bolt",
        "bolt": "lightning bolt",
    }
    for alias in sorted(aliases, key=len, reverse=True):
        if alias in normalized:
            return aliases[alias]
    for shape in sorted(SUPPORTED_OUTLINES, key=len, reverse=True):
        if shape in normalized:
            return shape
    supported = ", ".join(SUPPORTED_OUTLINES)
    raise ValueError(f"Try a simple outline: {supported}.")


def _keypoints(shape: str) -> list[tuple[float, float]]:
    if shape == "circle":
        return [(math.cos(angle), math.sin(angle)) for angle in [math.pi + index * math.tau / 16 for index in range(16)]]
    if shape == "square":
        return [(-1, -1), (-1, 1), (1, 1), (1, -1)]
    if shape == "triangle":
        return [(-1, -0.85), (0, 1), (1, -0.85)]
    if shape == "heart":
        return [(-1, 0.35), (-0.85, 0.85), (-0.35, 1), (0, 0.55), (0.35, 1), (0.85, 0.85), (1, 0.35), (0.65, -0.25), (0, -1), (-0.65, -0.25)]
    if shape == "star":
        return [(math.cos(math.pi + index * math.pi / 5) * (1 if index % 2 == 0 else 0.42), math.sin(math.pi + index * math.pi / 5) * (1 if index % 2 == 0 else 0.42)) for index in range(10)]
    if shape == "lightning bolt":
        return [(-0.9, 0.95), (0.2, 0.95), (-0.1, 0.2), (0.75, 0.2), (-0.65, -1), (-0.25, -0.2), (-0.9, -0.2)]
    if shape in ("fish", "shark"):
        dorsal = 0.85 if shape == "shark" else 0.55
        return [(-1, 0), (-0.55, 0.5), (0.15, dorsal), (0.8, 0.35), (1, 0), (0.8, -0.35), (0.15, -0.65), (-0.55, -0.5), (-0.85, -0.9), (-0.82, 0.9)]
    if shape == "cat":
        return [(-1, -0.25), (-0.9, 0.35), (-0.72, 1), (-0.25, 0.62), (0, 0.7), (0.25, 0.62), (0.72, 1), (0.9, 0.35), (1, -0.25), (0.62, -0.82), (0, -1), (-0.62, -0.82)]
    if shape == "dog":
        return [(-1, 0.25), (-0.8, 0.9), (-0.35, 0.55), (0, 0.8), (0.35, 0.55), (0.8, 0.9), (1, 0.25), (0.65, -0.7), (0, -1), (-0.65, -0.7)]
    if shape == "coffee cup":
        return [(-1, 0.75), (0.45, 0.75), (0.85, 0.55), (1, 0.1), (0.85, -0.25), (0.45, -0.35), (0.25, -0.85), (-0.75, -0.85), (-1, -0.35)]
    if shape == "airplane":
        return [(-1, 0), (-0.2, 0.25), (0.15, 0.95), (0.4, 0.95), (0.28, 0.2), (1, 0), (0.28, -0.2), (0.4, -0.95), (0.15, -0.95), (-0.2, -0.25)]
    if shape == "flower":
        return [(math.cos(math.pi + index * math.pi / 6) * (1 if index % 2 == 0 else 0.45), math.sin(math.pi + index * math.pi / 6) * (1 if index % 2 == 0 else 0.45)) for index in range(12)]
    if shape == "bike":
        return [(-1, -0.35), (-0.75, 0.25), (-0.35, -0.35), (0, 0.45), (0.35, -0.35), (0.75, 0.25), (1, -0.35), (0.75, -0.8), (0.25, -0.8), (0, -0.2), (-0.25, -0.8), (-0.75, -0.8)]
    raise ValueError(f"Unsupported outline: {shape}")


def _interpolate_closed(points: list[tuple[float, float]], point_count: int) -> list[tuple[float, float]]:
    closed = [*points, points[0]]
    lengths = [math.dist(a, b) for a, b in zip(closed, closed[1:])]
    perimeter = sum(lengths)
    result: list[tuple[float, float]] = []

    for sample_index in range(point_count - 1):
        target = perimeter * sample_index / (point_count - 1)
        traversed = 0.0
        for index, length in enumerate(lengths):
            if traversed + length >= target:
                ratio = 0 if length == 0 else (target - traversed) / length
                start, end = closed[index], closed[index + 1]
                result.append((start[0] + (end[0] - start[0]) * ratio, start[1] + (end[1] - start[1]) * ratio))
                break
            traversed += length
    return [*result, result[0]]
