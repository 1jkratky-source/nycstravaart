export type Coordinates = {
  lat: number;
  lon: number;
};

export type GeoJsonLineString = {
  type: "LineString";
  coordinates: number[][];
};

export type ManeuverInstruction = {
  instruction: string;
  distanceMiles: number;
  durationSeconds: number;
};

export type RoutingCosting = "pedestrian" | "bicycle";

export type SnapTraceRequest = {
  points: Coordinates[];
  preview?: boolean;
  costing?: RoutingCosting;
};

export type SnapSegmentResponse = {
  snapped: boolean;
  costing: RoutingCosting;
  geometry: Coordinates[];
  geojson: GeoJsonLineString;
  distanceMiles: number;
  durationSeconds: number;
  maneuvers: ManeuverInstruction[];
  warnings: string[];
};

export type FinalizeRouteRequest = {
  geometry: Coordinates[];
  distanceMiles: number;
  durationSeconds: number;
  maneuvers: ManeuverInstruction[];
  warnings: string[];
  costing?: RoutingCosting;
};

export type RouteCandidate = {
  id: string;
  name: string;
  distanceMiles: number;
  durationSeconds: number;
  estimatedRideMinutes: number;
  start: Coordinates;
  end: Coordinates;
  geometry: Coordinates[];
  geojson: GeoJsonLineString;
  maneuvers: ManeuverInstruction[];
  warnings: string[];
  gpxUrl: string;
};

export type FinalizeRouteResponse = {
  route: RouteCandidate;
};

export type GeneratedRouteRequest = {
  start: Coordinates;
  startLabel: string;
  shapePrompt: string;
  costing?: RoutingCosting;
};

export type GeneratedRouteResponse = {
  shapeName: string;
  route: RouteCandidate;
};

export type PlaceSuggestion = Coordinates & {
  label: string;
};

export function mergeRouteGeometry(existing: Coordinates[], segment: Coordinates[]): Coordinates[] {
  if (existing.length === 0) return [...segment];
  if (segment.length === 0) return [...existing];

  const tail = existing[existing.length - 1];
  const head = segment[0];
  const joinsExactly = Math.abs(tail.lat - head.lat) < 0.000001 && Math.abs(tail.lon - head.lon) < 0.000001;
  return joinsExactly ? [...existing, ...segment.slice(1)] : [...existing, ...segment];
}

export function sampleRouteTrace(points: Coordinates[], limit = 120): Coordinates[] {
  if (points.length <= limit) return [...points];
  if (limit < 2) throw new Error("route trace limit must be at least two points");
  return Array.from({ length: limit }, (_, index) => points[Math.round((index * (points.length - 1)) / (limit - 1))]);
}
