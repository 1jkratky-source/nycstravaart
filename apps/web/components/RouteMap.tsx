"use client";

import type { Coordinates } from "@bike-art/shared";
import type { FeatureCollection, LineString, Point } from "geojson";
import maplibregl, { GeoJSONSource, Map, StyleSpecification } from "maplibre-gl";
import { useEffect, useRef } from "react";

type RouteMapProps = {
  center: Coordinates;
  drawingEnabled: boolean;
  endPoint?: Coordinates;
  fitRoute?: boolean;
  onDrawEnd: (point: Coordinates) => void;
  onDrawPoint: (point: Coordinates) => void;
  onDrawStart: (point: Coordinates) => void;
  onMapClick?: (point: Coordinates) => void;
  rawGeometry: Coordinates[];
  selectingLocation: boolean;
  snappedGeometry: Coordinates[];
  startPoint?: Coordinates;
};

type ActiveStroke = {
  lastCoordinate: Coordinates;
  lastSamplePixel: { x: number; y: number };
};

const osmRasterStyle: StyleSpecification = {
  version: 8,
  sources: {
    osm: {
      type: "raster",
      tiles: [
        "https://a.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
        "https://b.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
        "https://c.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
        "https://d.basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png"
      ],
      tileSize: 256,
      attribution: "OpenStreetMap contributors"
    }
  },
  layers: [
    { id: "map-background", type: "background", paint: { "background-color": "#e9e9e9" } },
    { id: "osm", type: "raster", source: "osm" }
  ]
};

export function RouteMap({
  center,
  drawingEnabled,
  endPoint,
  fitRoute = true,
  onDrawEnd,
  onDrawPoint,
  onDrawStart,
  onMapClick,
  rawGeometry,
  selectingLocation,
  snappedGeometry,
  startPoint
}: RouteMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<Map | null>(null);
  const fittedRouteRef = useRef("");
  const activeStrokeRef = useRef<ActiveStroke | null>(null);
  const callbacksRef = useRef({ onDrawEnd, onDrawPoint, onDrawStart, onMapClick });

  callbacksRef.current = { onDrawEnd, onDrawPoint, onDrawStart, onMapClick };

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const map = new maplibregl.Map({
      attributionControl: false,
      center: [center.lon, center.lat],
      container: containerRef.current,
      style: osmRasterStyle,
      zoom: 13.5
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    mapRef.current = map;

    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.easeTo({ center: [center.lon, center.lat], duration: 500, zoom: Math.max(map.getZoom(), 13.5) });
  }, [center.lat, center.lon]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const begin = (event: maplibregl.MapMouseEvent | maplibregl.MapTouchEvent) => {
      if (!drawingEnabled) return;
      event.preventDefault();
      map.dragPan.disable();
      map.touchZoomRotate.disable();
      const coordinate = roundPoint(event.lngLat.lat, event.lngLat.lng);
      activeStrokeRef.current = {
        lastCoordinate: coordinate,
        lastSamplePixel: { x: event.point.x, y: event.point.y }
      };
      callbacksRef.current.onDrawStart(coordinate);
    };

    const move = (event: maplibregl.MapMouseEvent | maplibregl.MapTouchEvent) => {
      const stroke = activeStrokeRef.current;
      if (!stroke) return;
      event.preventDefault();
      const coordinate = roundPoint(event.lngLat.lat, event.lngLat.lng);
      stroke.lastCoordinate = coordinate;
      const pixelDistance = Math.hypot(event.point.x - stroke.lastSamplePixel.x, event.point.y - stroke.lastSamplePixel.y);
      if (pixelDistance < 36) return;
      stroke.lastSamplePixel = { x: event.point.x, y: event.point.y };
      callbacksRef.current.onDrawPoint(coordinate);
    };

    const end = () => {
      const stroke = activeStrokeRef.current;
      if (!stroke) return;
      activeStrokeRef.current = null;
      map.dragPan.enable();
      map.touchZoomRotate.enable();
      callbacksRef.current.onDrawEnd(stroke.lastCoordinate);
    };

    const selectLocation = (event: maplibregl.MapMouseEvent) => {
      if (!selectingLocation || drawingEnabled) return;
      callbacksRef.current.onMapClick?.(roundPoint(event.lngLat.lat, event.lngLat.lng));
    };

    map.on("mousedown", begin);
    map.on("mousemove", move);
    map.on("mouseup", end);
    map.on("touchstart", begin);
    map.on("touchmove", move);
    map.on("touchend", end);
    map.on("click", selectLocation);

    return () => {
      map.off("mousedown", begin);
      map.off("mousemove", move);
      map.off("mouseup", end);
      map.off("touchstart", begin);
      map.off("touchmove", move);
      map.off("touchend", end);
      map.off("click", selectLocation);
    };
  }, [drawingEnabled, selectingLocation]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.getCanvas().style.cursor = drawingEnabled ? "crosshair" : selectingLocation ? "crosshair" : "grab";
    if (drawingEnabled) {
      map.dragPan.disable();
      map.touchZoomRotate.disable();
    } else if (!activeStrokeRef.current) {
      map.dragPan.enable();
      map.touchZoomRotate.enable();
    }
  }, [drawingEnabled, selectingLocation]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    const update = () => {
      setSource(map, "drawn-guide", lineData(rawGeometry));
      setSource(map, "bike-route", lineData(snappedGeometry));
      setSource(map, "route-points", pointData(startPoint, endPoint));

      if (!map.getLayer("drawn-guide-line")) {
        map.addLayer({
          id: "drawn-guide-line",
          type: "line",
          source: "drawn-guide",
          paint: { "line-color": "#d71920", "line-dasharray": [1.5, 1.5], "line-opacity": 0.8, "line-width": 2.5 }
        });
      }
      if (!map.getLayer("bike-route-casing")) {
        map.addLayer({
          id: "bike-route-casing",
          type: "line",
          source: "bike-route",
          paint: { "line-color": "#ffffff", "line-width": 8 }
        });
        map.addLayer({
          id: "bike-route-line",
          type: "line",
          source: "bike-route",
          paint: { "line-color": "#0b0b0b", "line-width": 5 }
        });
      }
      if (!map.getLayer("route-point-ring")) {
        map.addLayer({
          id: "route-point-ring",
          type: "circle",
          source: "route-points",
          paint: {
            "circle-color": ["match", ["get", "kind"], "start", "#0b0b0b", "#d71920"],
            "circle-radius": 6,
            "circle-stroke-color": "#ffffff",
            "circle-stroke-width": 2
          }
        });
      }

      if (fitRoute && snappedGeometry.length > 1) {
        const signature = `${snappedGeometry.length}:${snappedGeometry[0].lat}:${snappedGeometry[0].lon}:${snappedGeometry.at(-1)?.lat}:${snappedGeometry.at(-1)?.lon}`;
        if (signature !== fittedRouteRef.current) {
          fittedRouteRef.current = signature;
          const bounds = snappedGeometry.reduce(
            (current, point) => current.extend([point.lon, point.lat]),
            new maplibregl.LngLatBounds([snappedGeometry[0].lon, snappedGeometry[0].lat], [snappedGeometry[0].lon, snappedGeometry[0].lat])
          );
          map.fitBounds(bounds, { duration: 600, maxZoom: 14, padding: 72 });
        }
      } else {
        fittedRouteRef.current = "";
      }
    };

    if (map.loaded()) update();
    else map.once("load", update);
    return () => {
      map.off("load", update);
    };
  }, [endPoint, fitRoute, rawGeometry, snappedGeometry, startPoint]);

  return (
    <div className="relative h-full w-full overflow-hidden bg-road">
      <div ref={containerRef} className="h-full w-full" data-testid="route-map" />
      <div className="absolute bottom-[76px] left-2 flex border border-border bg-white px-2 py-1 text-[10px] font-bold uppercase text-ink sm:bottom-[84px]">
        <a href="https://www.openstreetmap.org/copyright" rel="noreferrer" target="_blank">&copy; OpenStreetMap</a>
        <span className="px-1 text-stone">/</span>
        <a href="https://carto.com/attributions" rel="noreferrer" target="_blank">CARTO</a>
      </div>
    </div>
  );
}

function setSource(map: Map, id: string, data: FeatureCollection) {
  const source = map.getSource(id);
  if (source) {
    (source as GeoJSONSource).setData(data);
  } else {
    map.addSource(id, { type: "geojson", data });
  }
}

function lineData(points: Coordinates[]): FeatureCollection<LineString> {
  return {
    type: "FeatureCollection",
    features:
      points.length < 2
        ? []
        : [{
            type: "Feature",
            properties: {},
            geometry: { type: "LineString", coordinates: points.map((point) => [point.lon, point.lat]) }
          }]
  };
}

function pointData(start?: Coordinates, end?: Coordinates): FeatureCollection<Point> {
  return {
    type: "FeatureCollection",
    features: [
      ...(start ? [{ type: "Feature" as const, properties: { kind: "start" }, geometry: { type: "Point" as const, coordinates: [start.lon, start.lat] } }] : []),
      ...(end ? [{ type: "Feature" as const, properties: { kind: "end" }, geometry: { type: "Point" as const, coordinates: [end.lon, end.lat] } }] : [])
    ]
  };
}

function roundPoint(lat: number, lon: number): Coordinates {
  return { lat: Math.round(lat * 1_000_000) / 1_000_000, lon: Math.round(lon * 1_000_000) / 1_000_000 };
}
