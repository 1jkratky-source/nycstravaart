from __future__ import annotations

from app.schemas.routes import RouteCandidate

_routes_by_id: dict[str, RouteCandidate] = {}


def store_routes(routes: list[RouteCandidate]) -> None:
    for route in routes:
        _routes_by_id[route.id] = route


def get_stored_route(route_id: str) -> RouteCandidate | None:
    return _routes_by_id.get(route_id)


def clear_stored_routes() -> None:
    _routes_by_id.clear()
