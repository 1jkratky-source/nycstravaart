from uuid import uuid4

from app.schemas.routes import (
    FinalizeRouteRequest,
    FinalizeRouteResponse,
    GeneratedRouteRequest,
    GeneratedRouteResponse,
    RouteCandidate,
    SnapTraceRequest,
    SnapSegmentResponse,
)
from app.services.gpx import build_gpx
from app.services.outline_generation import (
    generate_pixel_route,
    pixel_anchor_options,
    route_fit_metrics,
    route_length_ratio,
)
from app.services.route_store import get_stored_route, store_routes
from app.services.routing import coordinates_to_geojson, get_routing_provider, route_revisit_count
from app.services.street_grid import StreetGrid, fallback_street_grid, load_street_grid
from fastapi import APIRouter, HTTPException, Response

router = APIRouter()


@router.post("/generate", response_model=GeneratedRouteResponse)
def generate_shape_route(request: GeneratedRouteRequest) -> GeneratedRouteResponse:
    try:
        provider = get_routing_provider()
        attempts = []
        shape_name = ""
        if provider.name == "mock":
            grid = fallback_street_grid(request.start, provider.grid_bearing(request.start))
        else:
            grid = load_street_grid(request.start)
            if grid.source == "estimated":
                grid = StreetGrid(
                    axis_degrees=provider.grid_bearing(request.start),
                    axis_step_miles=grid.axis_step_miles,
                    cross_step_miles=grid.cross_step_miles,
                    intersections=[],
                    source=grid.source,
                )

        for half_size_miles in (0.45, 0.65):
            x_cells = max(3, min(12, round(half_size_miles / grid.axis_step_miles)))
            y_cells = max(3, min(12, round(half_size_miles / grid.cross_step_miles)))
            for anchor_index in pixel_anchor_options(request.shapePrompt, x_cells, y_cells):
                shape_name, target_outline, anchors = generate_pixel_route(
                    request.shapePrompt,
                    request.start,
                    grid,
                    anchor_index=anchor_index,
                    half_size_miles=half_size_miles,
                )
                routed_attempt = provider.route_through(anchors, costing=request.costing)
                if routed_attempt.fallback_segment_count == 0 and len(routed_attempt.geometry) >= 2:
                    fit_score, max_deviation = route_fit_metrics(target_outline, routed_attempt.geometry)
                    length_ratio = route_length_ratio(target_outline, routed_attempt.distance_miles)
                    extra_revisits = max(
                        0,
                        route_revisit_count(routed_attempt.geometry) - route_revisit_count(target_outline),
                    )
                    has_u_turn = any("u-turn" in maneuver.instruction.lower() for maneuver in routed_attempt.maneuvers)
                    combined_score = (
                        fit_score
                        + max(0, length_ratio - 1) * 0.28
                        + extra_revisits * 0.45
                        + (0.6 if has_u_turn else 0)
                    )
                    attempts.append(
                        (combined_score, max_deviation, length_ratio, extra_revisits, has_u_turn, routed_attempt)
                    )
        if not attempts:
            raise ValueError(
                f"The {'walking' if request.costing == 'pedestrian' else 'bicycle'} network could not connect "
                "the pixel outline here. Try another start or a simpler shape."
            )
        acceptable = [
            attempt
            for attempt in attempts
            if attempt[1] <= 0.18 and attempt[2] <= 2.0 and attempt[3] <= 1 and not attempt[4]
        ]
        if not acceptable:
            _, max_deviation, length_ratio, extra_revisits, _, _ = min(
                attempts, key=lambda attempt: (attempt[0], attempt[5].distance_miles)
            )
            raise ValueError(
                f"The local street grid cannot preserve a recognizable pixel {shape_name} "
                f"({max_deviation:.2f} mi drift, {length_ratio:.1f}x distance, "
                f"{extra_revisits} extra loops). Try moving the start a few blocks."
            )
        _, max_deviation, length_ratio, extra_revisits, _, routed = min(
            acceptable, key=lambda attempt: (attempt[0], attempt[5].distance_miles)
        )

        activity = "walk" if request.costing == "pedestrian" else "bike"
        route_id = f"{shape_name.replace(' ', '-')}-{activity}-route-{uuid4().hex[:8]}"
        route = RouteCandidate(
            id=route_id,
            name=f"Pixel {shape_name.title()} {activity.title()} Route",
            distanceMiles=round(routed.distance_miles, 2),
            durationSeconds=routed.duration_seconds,
            estimatedRideMinutes=max(1, round(routed.duration_seconds / 60)),
            start=routed.geometry[0],
            end=routed.geometry[-1],
            geometry=routed.geometry,
            geojson=coordinates_to_geojson(routed.geometry),
            maneuvers=routed.maneuvers,
            warnings=routed.warnings,
            gpxUrl=f"/routes/{route_id}.gpx",
        )
        store_routes([route])
        return GeneratedRouteResponse(shapeName=shape_name, route=route)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/snap", response_model=SnapSegmentResponse)
def snap_route_trace(request: SnapTraceRequest) -> SnapSegmentResponse:
    routed = get_routing_provider().snap_drawn_trace(request.points, preview=request.preview, costing=request.costing)
    snapped = routed.fallback_segment_count == 0 and len(routed.geometry) >= 2
    activity = "walking" if request.costing == "pedestrian" else "bicycle"

    if not snapped:
        return SnapSegmentResponse(
            snapped=False,
            costing=request.costing,
            geometry=[],
            geojson=coordinates_to_geojson([]),
            distanceMiles=0,
            durationSeconds=0,
            maneuvers=[],
            warnings=[*routed.warnings, f"No {activity}-routable connection was added."],
        )

    return SnapSegmentResponse(
        snapped=True,
        costing=request.costing,
        geometry=routed.geometry,
        geojson=coordinates_to_geojson(routed.geometry),
        distanceMiles=round(routed.distance_miles, 2),
        durationSeconds=routed.duration_seconds,
        maneuvers=routed.maneuvers,
        warnings=routed.warnings,
    )


@router.post("/finalize", response_model=FinalizeRouteResponse)
def finalize_route(request: FinalizeRouteRequest) -> FinalizeRouteResponse:
    activity = "walk" if request.costing == "pedestrian" else "bike"
    route_id = f"drawn-{activity}-route-{uuid4().hex[:10]}"
    route = RouteCandidate(
        id=route_id,
        name=f"Drawn {activity.title()} Route",
        distanceMiles=round(request.distanceMiles, 2),
        durationSeconds=request.durationSeconds,
        estimatedRideMinutes=max(1, round(request.durationSeconds / 60)),
        start=request.geometry[0],
        end=request.geometry[-1],
        geometry=request.geometry,
        geojson=coordinates_to_geojson(request.geometry),
        maneuvers=request.maneuvers,
        warnings=request.warnings,
        gpxUrl=f"/routes/{route_id}.gpx",
    )
    store_routes([route])
    return FinalizeRouteResponse(route=route)


@router.get("/{route_id}.gpx")
def export_gpx(route_id: str) -> Response:
    route = get_stored_route(route_id)
    if route is None:
        raise HTTPException(status_code=404, detail="Route not found. Finish drawing before exporting GPX.")

    return Response(
        content=build_gpx(route),
        media_type="application/gpx+xml",
        headers={"Content-Disposition": f'attachment; filename="{route.id}.gpx"'},
    )
