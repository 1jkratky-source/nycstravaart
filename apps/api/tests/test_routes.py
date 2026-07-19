from xml.etree import ElementTree

import pytest
from app.config import settings
from app.main import app
from app.schemas.routes import Coordinates, ManeuverInstruction
from app.services.route_store import clear_stored_routes
from app.services.routing import RoutedRoute
from fastapi.testclient import TestClient

client = TestClient(app)


@pytest.fixture(autouse=True)
def use_mock_routing_provider():
    original_provider = settings.routing_provider
    settings.routing_provider = "mock"
    clear_stored_routes()
    yield
    settings.routing_provider = original_provider
    clear_stored_routes()


def test_snap_trace_defaults_to_walking_and_returns_navigation_geometry():
    response = client.post(
        "/routes/snap",
        json={
            "points": [
                {"lat": 40.733, "lon": -73.997},
                {"lat": 40.735, "lon": -73.994},
                {"lat": 40.738, "lon": -73.99},
            ],
        },
    )
    payload = response.json()

    assert response.status_code == 200
    assert payload["snapped"] is True
    assert payload["costing"] == "pedestrian"
    assert len(payload["geometry"]) >= 2
    assert payload["geojson"]["type"] == "LineString"


def test_snap_trace_can_select_bicycle_costing():
    response = client.post(
        "/routes/snap",
        json={
            "costing": "bicycle",
            "points": [
                {"lat": 40.733, "lon": -73.997},
                {"lat": 40.735, "lon": -73.994},
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["costing"] == "bicycle"


def test_snap_trace_rejects_an_unknown_routing_costing():
    response = client.post(
        "/routes/snap",
        json={
            "costing": "car",
            "points": [
                {"lat": 40.733, "lon": -73.997},
                {"lat": 40.735, "lon": -73.994},
            ],
        },
    )

    assert response.status_code == 422


def test_generate_route_keeps_hidden_outline_out_of_response_and_stores_gpx():
    start = {"lat": 40.733, "lon": -73.997}
    response = client.post(
        "/routes/generate",
        json={"start": start, "startLabel": "Washington Square Park", "shapePrompt": "heart"},
    )
    payload = response.json()

    assert response.status_code == 200
    assert payload["shapeName"] == "heart"
    assert payload["route"]["name"] == "Pixel Heart Walk Route"
    assert "targetOutline" not in payload
    assert payload["route"]["geometry"][0] == start
    assert payload["route"]["geometry"][-1] == start
    assert client.get(payload["route"]["gpxUrl"]).status_code == 200


def test_generate_route_can_use_bicycle_navigation():
    response = client.post(
        "/routes/generate",
        json={
            "start": {"lat": 40.733, "lon": -73.997},
            "startLabel": "Washington Square Park",
            "shapePrompt": "square",
            "costing": "bicycle",
        },
    )

    assert response.status_code == 200
    assert response.json()["route"]["name"] == "Pixel Square Bike Route"


def test_generate_route_rejects_unknown_outline():
    response = client.post(
        "/routes/generate",
        json={
            "start": {"lat": 40.733, "lon": -73.997},
            "startLabel": "Selected point",
            "shapePrompt": "medieval castle",
        },
    )

    assert response.status_code == 422
    assert "Try a simple outline" in response.text


def test_snap_trace_rejects_identical_points():
    point = {"lat": 40.733, "lon": -73.997}
    response = client.post("/routes/snap", json={"points": [point, point]})

    assert response.status_code == 422
    assert "trace must cover distance" in response.text


def test_no_route_response_never_draws_a_straight_fallback(monkeypatch):
    class NoRouteProvider:
        name = "valhalla"

        def snap_drawn_trace(self, waypoints, preview=False, costing="pedestrian"):
            return RoutedRoute(
                geometry=[waypoints[0], waypoints[1]],
                distance_miles=0.4,
                duration_seconds=180,
                maneuvers=[
                    ManeuverInstruction(
                        instruction="Fallback straight segment",
                        distanceMiles=0.4,
                        durationSeconds=180,
                    )
                ],
                warnings=["Valhalla returned no walking route."],
                fallback_segment_count=1,
            )

    monkeypatch.setattr("app.routers.routes.get_routing_provider", lambda: NoRouteProvider())
    response = client.post(
        "/routes/snap",
        json={
            "points": [
                Coordinates(lat=40.733, lon=-73.997).model_dump(),
                Coordinates(lat=40.738, lon=-73.99).model_dump(),
            ],
        },
    )
    payload = response.json()

    assert response.status_code == 200
    assert payload["snapped"] is False
    assert payload["geometry"] == []
    assert payload["distanceMiles"] == 0
    assert "No walking-routable connection" in payload["warnings"][-1]


def test_finalize_stores_route_and_exports_valid_gpx():
    geometry = [
        {"lat": 40.733, "lon": -73.997},
        {"lat": 40.735, "lon": -73.995},
        {"lat": 40.738, "lon": -73.99},
    ]
    finalize = client.post(
        "/routes/finalize",
        json={
            "geometry": geometry,
            "distanceMiles": 1.25,
            "durationSeconds": 420,
            "maneuvers": [],
            "warnings": [],
            "costing": "pedestrian",
        },
    )
    route = finalize.json()["route"]
    export = client.get(route["gpxUrl"])
    document = ElementTree.fromstring(export.text)
    namespace = {"gpx": "http://www.topografix.com/GPX/1/1"}

    assert finalize.status_code == 200
    assert route["name"] == "Drawn Walk Route"
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("application/gpx+xml")
    assert len(document.findall(".//gpx:trkpt", namespace)) == len(geometry)
    assert route["start"] == geometry[0]
    assert route["end"] == geometry[-1]


def test_finalize_rejects_empty_or_zero_length_routes():
    response = client.post(
        "/routes/finalize",
        json={"geometry": [{"lat": 40.733, "lon": -73.997}], "distanceMiles": 0, "durationSeconds": 0},
    )

    assert response.status_code == 422


def test_missing_route_export_is_a_clear_api_error():
    response = client.get("/routes/not-found.gpx")

    assert response.status_code == 404
    assert "Finish drawing" in response.text


def test_cors_allows_current_local_web_ports():
    for origin in ["http://localhost:3000", "http://localhost:3001"]:
        response = client.options(
            "/routes/snap",
            headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
        )

        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin
