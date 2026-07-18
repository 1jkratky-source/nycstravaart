import httpx
from typing import Optional

from app.schemas.routes import Coordinates
from app.services.routing import ValhallaRoutingProvider, _dominant_grid_axis, coordinates_to_geojson


def test_valhalla_uses_ordered_bicycle_segments_for_one_way_behavior():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = _json(request)
        requests.append(payload)
        assert payload["costing"] == "bicycle"
        assert payload["costing_options"]["bicycle"]["use_ferry"] == 0
        assert payload["locations"][0]["lat"] == 40.0
        assert payload["locations"][1]["lat"] == 40.001
        return httpx.Response(
            200,
            json=_valhalla_response(
                [
                    Coordinates(lat=40.0, lon=-73.0),
                    Coordinates(lat=40.0007, lon=-73.0008),
                    Coordinates(lat=40.001, lon=-73.001),
                ],
                "Turn right onto legal one-way bike route",
            ),
        )

    provider = ValhallaRoutingProvider(base_url="http://valhalla.test", client=httpx.Client(transport=httpx.MockTransport(handler)))

    result = provider.route([Coordinates(lat=40.0, lon=-73.0), Coordinates(lat=40.001, lon=-73.001)])

    assert len(requests) == 1
    assert result.geometry[1] == Coordinates(lat=40.0007, lon=-73.0008)
    assert result.maneuvers[0].instruction == "Turn right onto legal one-way bike route"


def test_no_route_segment_falls_back_to_connector_with_warning():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "No route found"})

    provider = ValhallaRoutingProvider(base_url="http://valhalla.test", client=httpx.Client(transport=httpx.MockTransport(handler)))

    result = provider.route([Coordinates(lat=40.0, lon=-73.0), Coordinates(lat=40.002, lon=-73.002)])

    assert result.geometry == [Coordinates(lat=40.0, lon=-73.0), Coordinates(lat=40.002, lon=-73.002)]
    assert "No Valhalla bike route for segment 1" in result.warnings[0]
    assert "Fallback straight segment 1" in result.maneuvers[0].instruction


def test_merged_geometry_is_valid_linestring_without_duplicate_segment_join():
    segment_shapes = [
        [Coordinates(lat=40.0, lon=-73.0), Coordinates(lat=40.001, lon=-73.001)],
        [Coordinates(lat=40.001, lon=-73.001), Coordinates(lat=40.002, lon=-73.002)],
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        shape = segment_shapes.pop(0)
        return httpx.Response(200, json=_valhalla_response(shape, "Continue"))

    provider = ValhallaRoutingProvider(base_url="http://valhalla.test", client=httpx.Client(transport=httpx.MockTransport(handler)))

    result = provider.route(
        [
            Coordinates(lat=40.0, lon=-73.0),
            Coordinates(lat=40.001, lon=-73.001),
            Coordinates(lat=40.002, lon=-73.002),
        ]
    )

    assert result.geometry == [
        Coordinates(lat=40.0, lon=-73.0),
        Coordinates(lat=40.001, lon=-73.001),
        Coordinates(lat=40.002, lon=-73.002),
    ]
    assert coordinates_to_geojson(result.geometry) == {
        "type": "LineString",
        "coordinates": [[-73.0, 40.0], [-73.001, 40.001], [-73.002, 40.002]],
    }


def test_python_tls_handshake_failure_retries_with_curl(monkeypatch):
    provider = ValhallaRoutingProvider(base_url="https://valhalla.test")
    curl_calls = []

    def fail_with_tls_error(payload):
        raise httpx.ConnectError("[SSL: SSLV3_ALERT_HANDSHAKE_FAILURE] sslv3 alert handshake failure")

    def curl_fallback(payload):
        curl_calls.append(payload)
        return _valhalla_response(
            [Coordinates(lat=40.0, lon=-73.0), Coordinates(lat=40.001, lon=-73.001)],
            "Continue on snapped bike route",
        )

    monkeypatch.setattr(provider, "_post_route_with_httpx", fail_with_tls_error)
    monkeypatch.setattr(provider, "_post_route_with_curl", curl_fallback)

    result = provider.route([Coordinates(lat=40.0, lon=-73.0), Coordinates(lat=40.001, lon=-73.001)])

    assert len(curl_calls) == 1
    assert result.fallback_segment_count == 0
    assert result.maneuvers[0].instruction == "Continue on snapped bike route"


def test_bicycle_route_warns_when_valhalla_returns_non_bike_instructions():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_valhalla_response(
                [Coordinates(lat=40.0, lon=-73.0), Coordinates(lat=40.001, lon=-73.001)],
                "Take the Midtown Ferry",
            ),
        )

    provider = ValhallaRoutingProvider(base_url="http://valhalla.test", client=httpx.Client(transport=httpx.MockTransport(handler)))

    result = provider.route([Coordinates(lat=40.0, lon=-73.0), Coordinates(lat=40.001, lon=-73.001)])

    assert "ferry or walk-style instructions" in result.warnings[0]


def test_each_drawn_segment_is_requested_once_without_shape_fitting_anchors():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = _json(request)
        requests.append(payload)
        origin = Coordinates(lat=payload["locations"][0]["lat"], lon=payload["locations"][0]["lon"])
        destination = Coordinates(lat=payload["locations"][1]["lat"], lon=payload["locations"][1]["lon"])
        return httpx.Response(200, json=_valhalla_response([origin, destination], "Continue on bike route", length=1.2))

    provider = ValhallaRoutingProvider(base_url="http://valhalla.test", client=httpx.Client(transport=httpx.MockTransport(handler)))

    result = provider.route([Coordinates(lat=40.0, lon=-73.0), Coordinates(lat=40.004, lon=-73.0)])

    assert len(requests) == 1
    assert result.distance_miles == 1.2
    assert result.warnings == []


def test_trace_route_uses_bicycle_map_matching():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = _json(request)
        requests.append((request.url.path, payload))
        points = [Coordinates(lat=point["lat"], lon=point["lon"]) for point in payload["shape"]]
        return httpx.Response(200, json=_valhalla_response(points, "Bike on matched route", length=0.8))

    provider = ValhallaRoutingProvider(base_url="http://valhalla.test", client=httpx.Client(transport=httpx.MockTransport(handler)))
    result = provider.trace(
        [
            Coordinates(lat=40.0, lon=-73.0),
            Coordinates(lat=40.001, lon=-73.001),
            Coordinates(lat=40.002, lon=-73.002),
        ]
    )

    path, payload = requests[0]
    assert path == "/trace_route"
    assert payload["costing"] == "bicycle"
    assert payload["shape_match"] == "map_snap"
    assert result.distance_miles == 0.8


def test_route_through_uses_one_bicycle_request_with_ordered_anchors():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = _json(request)
        requests.append(payload)
        points = [Coordinates(lat=point["lat"], lon=point["lon"]) for point in payload["locations"]]
        return httpx.Response(200, json=_valhalla_response(points, "Bike through outline", length=4.2))

    provider = ValhallaRoutingProvider(base_url="http://valhalla.test", client=httpx.Client(transport=httpx.MockTransport(handler)))
    points = [
        Coordinates(lat=40.0, lon=-73.0),
        Coordinates(lat=40.01, lon=-73.01),
        Coordinates(lat=40.02, lon=-73.0),
        Coordinates(lat=40.0, lon=-73.0),
    ]
    result = provider.route_through(points)

    assert len(requests) == 1
    assert requests[0]["costing"] == "bicycle"
    assert [location["type"] for location in requests[0]["locations"]] == ["break", "through", "through", "break"]
    assert result.distance_miles == 4.2


def test_grid_axis_folds_perpendicular_and_reverse_road_headings_together():
    assert _dominant_grid_axis([29, 119, 209, 299]) == 29


def test_grid_bearing_samples_nearby_bicycle_edges():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = _json(request)
        assert request.url.path == "/locate"
        assert payload["costing"] == "bicycle"
        assert len(payload["locations"]) == 9
        return httpx.Response(200, json=[{"edges": [{"heading": heading}]} for heading in [28, 118, 299]])

    provider = ValhallaRoutingProvider(base_url="http://valhalla.test", client=httpx.Client(transport=httpx.MockTransport(handler)))

    assert provider.grid_bearing(Coordinates(lat=40.733, lon=-73.997)) == 28.3


def _valhalla_response(shape: list[Coordinates], instruction: str, length: Optional[float] = None, time: int = 360) -> dict:
    segment_length = length if length is not None else round(_polyline_distance_miles(shape), 2)
    return {
        "trip": {
            "summary": {"length": segment_length, "time": time},
            "legs": [
                {
                    "shape": _encode_polyline(shape),
                    "maneuvers": [{"instruction": instruction, "length": segment_length, "time": time}],
                }
            ],
        }
    }


def _json(request: httpx.Request) -> dict:
    import json

    return json.loads(request.content.decode("utf-8"))


def _encode_polyline(points: list[Coordinates], precision: int = 6) -> str:
    previous_lat = 0
    previous_lon = 0
    output = []

    for point in points:
        lat = round(point.lat * (10**precision))
        lon = round(point.lon * (10**precision))
        output.append(_encode_value(lat - previous_lat))
        output.append(_encode_value(lon - previous_lon))
        previous_lat = lat
        previous_lon = lon

    return "".join(output)


def _encode_value(value: int) -> str:
    value = ~(value << 1) if value < 0 else value << 1
    chunks = []
    while value >= 0x20:
        chunks.append(chr((0x20 | (value & 0x1F)) + 63))
        value >>= 5
    chunks.append(chr(value + 63))
    return "".join(chunks)


def _polyline_distance_miles(points: list[Coordinates]) -> float:
    return sum(_distance_miles(a, b) for a, b in zip(points, points[1:]))


def _distance_miles(a: Coordinates, b: Coordinates) -> float:
    import math

    earth_radius_miles = 3958.7613
    lat1 = math.radians(a.lat)
    lat2 = math.radians(b.lat)
    delta_lat = math.radians(b.lat - a.lat)
    delta_lon = math.radians(b.lon - a.lon)
    haversine = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    return 2 * earth_radius_miles * math.asin(math.sqrt(haversine))
