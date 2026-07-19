from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

RoutingCosting = Literal["pedestrian", "bicycle"]


class Coordinates(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class GeoJsonLineString(BaseModel):
    type: str = "LineString"
    coordinates: list[list[float]]


class ManeuverInstruction(BaseModel):
    instruction: str
    distanceMiles: float = Field(ge=0)
    durationSeconds: int = Field(ge=0)


class SnapTraceRequest(BaseModel):
    points: list[Coordinates] = Field(min_length=2, max_length=120)
    preview: bool = False
    costing: RoutingCosting = "pedestrian"

    @field_validator("points")
    @classmethod
    def trace_must_cover_distance(cls, value: list[Coordinates]):
        if all(abs(value[0].lat - point.lat) < 0.000001 and abs(value[0].lon - point.lon) < 0.000001 for point in value[1:]):
            raise ValueError("drawn trace must cover distance")
        return value


class SnapSegmentResponse(BaseModel):
    snapped: bool
    costing: RoutingCosting = "pedestrian"
    geometry: list[Coordinates]
    geojson: GeoJsonLineString
    distanceMiles: float = Field(ge=0)
    durationSeconds: int = Field(ge=0)
    maneuvers: list[ManeuverInstruction]
    warnings: list[str]


class FinalizeRouteRequest(BaseModel):
    geometry: list[Coordinates] = Field(min_length=2)
    distanceMiles: float = Field(gt=0)
    durationSeconds: int = Field(gt=0)
    maneuvers: list[ManeuverInstruction] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    costing: RoutingCosting = "pedestrian"


class RouteCandidate(BaseModel):
    id: str
    name: str
    distanceMiles: float
    durationSeconds: int
    estimatedRideMinutes: int
    start: Coordinates
    end: Coordinates
    geometry: list[Coordinates]
    geojson: GeoJsonLineString
    maneuvers: list[ManeuverInstruction]
    warnings: list[str]
    gpxUrl: str


class FinalizeRouteResponse(BaseModel):
    route: RouteCandidate


class GeneratedRouteRequest(BaseModel):
    start: Coordinates
    startLabel: str = Field(default="Selected start", min_length=1, max_length=160)
    shapePrompt: str = Field(min_length=1, max_length=60)
    costing: RoutingCosting = "pedestrian"


class GeneratedRouteResponse(BaseModel):
    shapeName: str
    route: RouteCandidate
