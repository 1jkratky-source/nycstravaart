from app.schemas.routes import Coordinates
from app.services.street_grid import nearest_intersection, street_grid_from_overpass


def test_osm_street_grid_finds_dominant_axes_block_sizes_and_intersections():
    center = Coordinates(lat=40.001, lon=-73.998)
    nodes = []
    node_id = 1
    node_ids = {}
    for row, lat in enumerate((40.0, 40.001, 40.002)):
        for column, lon in enumerate((-74.0, -73.998, -73.996)):
            node_ids[(row, column)] = node_id
            nodes.append({"type": "node", "id": node_id, "lat": lat, "lon": lon})
            node_id += 1
    ways = []
    way_id = 100
    for row in range(3):
        ways.append({"type": "way", "id": way_id, "nodes": [node_ids[(row, column)] for column in range(3)], "tags": {"highway": "residential"}})
        way_id += 1
    for column in range(3):
        ways.append({"type": "way", "id": way_id, "nodes": [node_ids[(row, column)] for row in range(3)], "tags": {"highway": "residential"}})
        way_id += 1

    grid = street_grid_from_overpass(center, {"elements": [*nodes, *ways]})

    assert grid.source == "openstreetmap"
    assert grid.axis_degrees == 0
    assert 0.06 <= grid.axis_step_miles <= 0.08
    assert 0.09 <= grid.cross_step_miles <= 0.12
    assert center in grid.intersections


def test_nearest_intersection_respects_snap_limit():
    center = Coordinates(lat=40.0, lon=-73.0)
    grid = street_grid_from_overpass(
        center,
        {
            "elements": [
                {"type": "node", "id": 1, "lat": 40.0, "lon": -73.001},
                {"type": "node", "id": 2, "lat": 40.0, "lon": -73.0},
                {"type": "node", "id": 3, "lat": 40.0, "lon": -72.999},
                {"type": "node", "id": 4, "lat": 39.999, "lon": -73.0},
                {"type": "node", "id": 5, "lat": 40.001, "lon": -73.0},
                {"type": "way", "id": 10, "nodes": [1, 2, 3], "tags": {"highway": "residential"}},
                {"type": "way", "id": 11, "nodes": [4, 2, 5], "tags": {"highway": "residential"}},
            ]
        },
    )

    assert nearest_intersection(Coordinates(lat=40.0001, lon=-73.0001), grid, 0.05) == center
    far = Coordinates(lat=40.01, lon=-73.01)
    assert nearest_intersection(far, grid, 0.05) == far
