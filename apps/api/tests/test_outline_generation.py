import pytest
from app.schemas.routes import Coordinates
from app.services.outline_generation import (
    SUPPORTED_OUTLINES,
    generate_outline,
    generate_pixel_route,
    generate_route_anchors,
    parse_shape_name,
    pixel_outline,
    outline_anchor_options,
    route_anchors,
    route_fit_metrics,
    route_length_ratio,
)
from app.services.street_grid import fallback_street_grid


@pytest.mark.parametrize("shape", SUPPORTED_OUTLINES)
def test_every_supported_shape_is_a_closed_outline_anchored_at_start(shape):
    start = Coordinates(lat=40.733, lon=-73.997)
    shape_name, points = generate_outline(shape, start)

    assert shape_name == shape
    assert len(points) == 42
    assert points[0] == start
    assert points[-1] == start
    assert len({(point.lat, point.lon) for point in points}) > 10


def test_shape_prompt_accepts_simple_natural_aliases():
    assert parse_shape_name("a clean bicycle outline") == "bike"
    assert parse_shape_name("coffee mug") == "coffee cup"
    assert parse_shape_name("simple lightning") == "lightning bolt"


def test_unsupported_shape_returns_a_useful_error():
    with pytest.raises(ValueError, match="Try a simple outline"):
        parse_shape_name("detailed medieval castle")


def test_route_anchors_keep_start_and_end_while_reducing_router_work():
    start = Coordinates(lat=40.733, lon=-73.997)
    _, outline = generate_outline("heart", start)
    anchors = route_anchors(outline)

    assert len(anchors) == 10
    assert anchors[0] == start
    assert anchors[-1] == start


def test_rotated_outline_keeps_selected_start_fixed():
    start = Coordinates(lat=40.733, lon=-73.997)
    _, unrotated = generate_outline("heart", start)
    _, rotated = generate_outline("heart", start, rotation_degrees=30)

    assert rotated[0] == start
    assert rotated[-1] == start
    assert rotated[10] != unrotated[10]


def test_alternate_outline_anchor_keeps_start_fixed_and_moves_shape_footprint():
    start = Coordinates(lat=40.733, lon=-73.997)
    _, left_anchored = generate_outline("cat", start, anchor_index=0)
    _, bottom_anchored = generate_outline("cat", start, anchor_index=9)

    assert left_anchored[0] == start == bottom_anchored[0]
    assert left_anchored[10] != bottom_anchored[10]
    assert outline_anchor_options("cat") == [0, 3, 6, 9]


def test_scale_search_keeps_start_fixed_while_expanding_footprint():
    start = Coordinates(lat=40.733, lon=-73.997)
    _, compact = generate_outline("cat", start, latitude_scale=0.0075)
    _, expanded = generate_outline("cat", start, latitude_scale=0.0105)

    assert compact[0] == start == expanded[0]
    assert abs(expanded[10].lat - start.lat) > abs(compact[10].lat - start.lat)


def test_cat_defining_points_have_two_ears_and_no_center_spike():
    start = Coordinates(lat=40.733, lon=-73.997)
    _, anchors = generate_route_anchors("cat", start)

    assert anchors[2].lat > anchors[4].lat
    assert anchors[6].lat > anchors[4].lat
    assert anchors[2].lat == anchors[6].lat


def test_route_fit_penalizes_geometry_that_wanders_from_outline():
    start = Coordinates(lat=40.733, lon=-73.997)
    _, outline = generate_outline("square", start)
    faithful_score, faithful_deviation = route_fit_metrics(outline, outline)
    detour = [*outline[:10], Coordinates(lat=40.76, lon=-74.03), *outline[10:]]
    detour_score, detour_deviation = route_fit_metrics(outline, detour)

    assert faithful_score < 0.001
    assert faithful_deviation < 0.001
    assert detour_score > faithful_score
    assert detour_deviation > 0.24


def test_route_length_ratio_exposes_navigation_loops():
    start = Coordinates(lat=40.733, lon=-73.997)
    _, outline = generate_outline("cat", start)
    ratio = route_length_ratio(outline, routed_distance_miles=8)

    assert ratio > 1.65


@pytest.mark.parametrize("shape", SUPPORTED_OUTLINES)
def test_every_pixel_outline_is_closed_and_four_connected(shape):
    points = pixel_outline(shape)

    assert points[0] == points[-1]
    assert 20 <= len(points) <= 80
    assert all(abs(first[0] - second[0]) + abs(first[1] - second[1]) == 1 for first, second in zip(points, points[1:]))


def test_pixel_route_uses_local_block_dimensions_and_keeps_start_on_outline():
    start = Coordinates(lat=40.733, lon=-73.997)
    grid = fallback_street_grid(start, axis_degrees=29)

    shape_name, target, anchors = generate_pixel_route("cat", start, grid, half_size_miles=0.55)

    assert shape_name == "cat"
    assert target[0] == start == target[-1]
    assert anchors[0] == start == anchors[-1]
    assert len(anchors) <= 20
    assert len(target) > len(anchors)
