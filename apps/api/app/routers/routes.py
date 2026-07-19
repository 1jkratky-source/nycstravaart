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
    generate_outline,
    generate_route_anchors,
    outline_anchor_options,
    route_fit_metrics,
    route_length_ratio,
)
from app.services.route_store import get_stored_route, store_routes
from app.services.routing import coordinates_to_geojson, get_routing_provider
from fastapi import APIRouter, HTTPException, Response

router = APIRouter()


@router.post("/generate", response_model=GeneratedRouteResponse)
def generate_shape_route(request: GeneratedRouteRequest) -> GeneratedRouteResponse:
    try:
        provider = get_routing_provider()
        attempts = []
        shape_name = ""
        grid_axis = provider.grid_bearing(request.start)
        base_rotations = (-grid_axis,)
        for latitude_scale in (0.0075, 0.0105):
            for rotation in base_rotations:
                for anchor_index in outline_anchor_options(request.shapePrompt):
                    shape_name, target_outline = generate_outline(
                        request.shapePrompt,
                        request.start,
                        rotation_degrees=rotation,
                        anchor_index=anchor_index,
                        latitude_scale=latitude_scale,
                    )
                    _, anchors = generate_route_anchors(
                        request.shapePrompt,
                        request.start,
                        rotation_degrees=rotation,
                        anchor_index=anchor_index,
                        latitude_scale=latitude_scale,
                    )
                    routed_attempt = provider.route_through(anchors)
                    if routed_attempt.fallback_segment_count == 0 and len(routed_attempt.geometry) >= 2:
                        fit_score, max_deviation = route_fit_metrics(target_outline, routed_attempt.geometry)
                        length_ratio = route_length_ratio(target_outline, routed_attempt.distance_miles)
                        combined_score = fit_score + max(0, length_ratio - 1) * 0.35
                        attempts.append((combined_score, max_deviation, length_ratio, routed_attempt))
        if not attempts:
            raise ValueError("The bicycle network could not match that outline here. Try another start or a simpler shape.")
        _, max_deviation, length_ratio, routed = min(attempts, key=lambda attempt: (attempt[0], attempt[3].distance_miles))
        if max_deviation > 0.10 or length_ratio > 1.65:
            raise ValueError(
                f"The streets near this start cannot preserve a recognizable {shape_name} outline. Try moving the start a few blocks."
            )

        route_id = f"{shape_name.replace(' ', '-')}-bike-route-{uuid4().hex[:8]}"
        route = RouteCandidate(
            id=route_id,
            name=f"{shape_name.title()} Bike Route",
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
