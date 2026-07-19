"use client";

import { sampleRouteTrace, type Coordinates, type PlaceSuggestion, type RouteCandidate, type RoutingCosting } from "@bike-art/shared";
import { Bike, Download, Footprints, MapPin, Pencil, Search, Sparkles, Trash2, Undo2 } from "lucide-react";
import { FormEvent, useEffect, useRef, useState } from "react";
import { absoluteApiUrl, finalizeRoute, generateShapeRoute, searchPlaces, snapRouteTrace } from "@/lib/api";
import { RouteMap } from "./RouteMap";

type PlannerMode = "shape" | "draw";

const initialPlace: PlaceSuggestion = {
  label: "Washington Square Park, New York",
  lat: 40.733,
  lon: -73.997
};

const loadingMessages = [
  "Pinning your idea to the street grid.",
  "Convincing the blocks to think outside the rectangle.",
  "Teaching one-way streets the choreography.",
  "Measuring the squiggle in scientific pedal strokes.",
  "Polishing the GPX until it looks suspiciously intentional."
];

export function Planner() {
  const [mode, setMode] = useState<PlannerMode>("shape");
  const [mapCenter, setMapCenter] = useState<Coordinates>(initialPlace);
  const [locationQuery, setLocationQuery] = useState(initialPlace.label);
  const [selectedPlace, setSelectedPlace] = useState<PlaceSuggestion | null>(initialPlace);
  const [suggestions, setSuggestions] = useState<PlaceSuggestion[]>([]);
  const [selectingLocation, setSelectingLocation] = useState(false);
  const [shapePrompt, setShapePrompt] = useState("heart");
  const [route, setRoute] = useState<RouteCandidate | null>(null);
  const [shapeName, setShapeName] = useState<string | null>(null);
  const [loadingIndex, setLoadingIndex] = useState(0);
  const [isGenerating, setIsGenerating] = useState(false);
  const [drawingEnabled, setDrawingEnabled] = useState(false);
  const [routingCosting, setRoutingCosting] = useState<RoutingCosting>("pedestrian");
  const [isSnapping, setIsSnapping] = useState(false);
  const [rawGeometry, setRawGeometry] = useState<Coordinates[]>([]);
  const [snappedGeometry, setSnappedGeometry] = useState<Coordinates[]>([]);
  const [drawDistance, setDrawDistance] = useState(0);
  const [drawDuration, setDrawDuration] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const rawGeometryRef = useRef<Coordinates[]>([]);
  const snapRequestRef = useRef(0);
  const previewTimerRef = useRef<number | null>(null);

  useEffect(() => {
    const query = locationQuery.trim();
    if (query.length < 3 || query === selectedPlace?.label) {
      setSuggestions([]);
      return;
    }
    const timeout = window.setTimeout(async () => {
      try {
        setSuggestions(await searchPlaces(query));
      } catch {
        setSuggestions([]);
      }
    }, 300);
    return () => window.clearTimeout(timeout);
  }, [locationQuery, selectedPlace?.label]);

  useEffect(() => () => {
    if (previewTimerRef.current !== null) window.clearTimeout(previewTimerRef.current);
  }, []);

  function choosePlace(place: PlaceSuggestion) {
    setSelectedPlace(place);
    setLocationQuery(place.label);
    setMapCenter({ lat: place.lat, lon: place.lon });
    setSuggestions([]);
    setSelectingLocation(false);
    clearRoute();
  }

  function switchMode(nextMode: PlannerMode) {
    if (nextMode === mode) return;
    setMode(nextMode);
    setSelectingLocation(false);
    clearRoute();
  }

  function updateRawGeometry(points: Coordinates[]) {
    rawGeometryRef.current = points;
    setRawGeometry(points);
  }

  function clearRoute() {
    snapRequestRef.current += 1;
    if (previewTimerRef.current !== null) window.clearTimeout(previewTimerRef.current);
    previewTimerRef.current = null;
    setDrawingEnabled(false);
    setIsSnapping(false);
    updateRawGeometry([]);
    setSnappedGeometry([]);
    setDrawDistance(0);
    setDrawDuration(0);
    setRoute(null);
    setShapeName(null);
    setError(null);
  }

  async function generate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedPlace) {
      setError("Select a search result or choose the start directly on the map.");
      return;
    }
    if (!shapePrompt.trim()) {
      setError("Enter a simple outline shape.");
      return;
    }

    setIsGenerating(true);
    setLoadingIndex(0);
    setRoute(null);
    setShapeName(null);
    setError(null);

    const request = generateShapeRoute({
      start: { lat: selectedPlace.lat, lon: selectedPlace.lon },
      startLabel: selectedPlace.label,
      shapePrompt: shapePrompt.trim(),
      costing: routingCosting
    });

    try {
      for (let index = 0; index < loadingMessages.length; index += 1) {
        setLoadingIndex(index);
        await delay(600);
      }
      const response = await request;
      setRoute(response.route);
      setShapeName(response.shapeName);
    } catch (caughtError) {
      setError(caughtError instanceof Error ? caughtError.message : "Route generation failed.");
    } finally {
      setIsGenerating(false);
    }
  }

  function enablePencil() {
    clearRoute();
    setDrawingEnabled(true);
  }

  function startStroke(point: Coordinates) {
    snapRequestRef.current += 1;
    setRoute(null);
    setSnappedGeometry([]);
    setDrawDistance(0);
    setDrawDuration(0);
    setError(null);
    updateRawGeometry([point]);
  }

  function addStrokePoint(point: Coordinates) {
    const current = rawGeometryRef.current;
    if (samePoint(current.at(-1), point)) return;
    const next = [...current, point];
    updateRawGeometry(next);
    scheduleSnapPreview(next);
  }

  function endStroke(point: Coordinates) {
    const current = rawGeometryRef.current;
    const points = samePoint(current.at(-1), point) ? current : [...current, point];
    updateRawGeometry(points);
    setDrawingEnabled(false);
    if (previewTimerRef.current !== null) window.clearTimeout(previewTimerRef.current);
    previewTimerRef.current = null;
    if (points.length < 2) {
      setError("Draw a longer line before releasing the pencil.");
      return;
    }
    void snapDrawnRoute(points, true);
  }

  function scheduleSnapPreview(points: Coordinates[]) {
    if (previewTimerRef.current !== null || points.length < 3) return;
    previewTimerRef.current = window.setTimeout(() => {
      previewTimerRef.current = null;
      void snapDrawnRoute(rawGeometryRef.current, false);
    }, 750);
  }

  async function snapDrawnRoute(
    points: Coordinates[],
    shouldFinalize: boolean,
    costing: RoutingCosting = routingCosting
  ) {
    const requestId = ++snapRequestRef.current;
    setIsSnapping(true);
    setError(null);

    try {
      const snapped = await snapRouteTrace({ points: sampleRouteTrace(points, 120), preview: !shouldFinalize, costing });
      if (requestId !== snapRequestRef.current) return;
      if (!snapped.snapped || snapped.geometry.length < 2) {
        throw new Error(snapped.warnings.at(-1) ?? `No ${costing === "pedestrian" ? "walking" : "bicycle"} route was found for that line.`);
      }

      setSnappedGeometry(snapped.geometry);
      setDrawDistance(snapped.distanceMiles);
      setDrawDuration(snapped.durationSeconds);

      if (shouldFinalize) {
        const finalized = await finalizeRoute({
          geometry: snapped.geometry,
          distanceMiles: snapped.distanceMiles,
          durationSeconds: snapped.durationSeconds,
          maneuvers: snapped.maneuvers,
          warnings: snapped.warnings,
          costing
        });
        if (requestId !== snapRequestRef.current) return;
        setRoute(finalized.route);
      }
    } catch (caughtError) {
      if (requestId === snapRequestRef.current) {
        setRoute(null);
        setError(caughtError instanceof Error ? caughtError.message : "Route snapping failed.");
      }
    } finally {
      if (requestId === snapRequestRef.current) setIsSnapping(false);
    }
  }

  function undoDraw() {
    const current = rawGeometryRef.current;
    if (current.length <= 2) {
      clearRoute();
      return;
    }
    const step = Math.max(2, Math.ceil(current.length * 0.12));
    const next = current.slice(0, Math.max(2, current.length - step));
    updateRawGeometry(next);
    setRoute(null);
    void snapDrawnRoute(next, true);
  }

  function changeRoutingCosting(nextCosting: RoutingCosting) {
    if (nextCosting === routingCosting) return;
    setRoutingCosting(nextCosting);
    setRoute(null);
    setSnappedGeometry([]);
    setDrawDistance(0);
    setDrawDuration(0);
    setError(null);
    if (rawGeometryRef.current.length > 1 && !drawingEnabled) {
      void snapDrawnRoute(rawGeometryRef.current, true, nextCosting);
    }
  }

  const activeGeometry = route?.geometry ?? snappedGeometry;
  const startPoint = mode === "draw" ? rawGeometry[0] : route?.start ?? selectedPlace ?? undefined;
  const endPoint = mode === "draw" ? activeGeometry.at(-1) : route?.end;
  const busy = isGenerating || isSnapping;
  const status = isGenerating ? "Generating" : drawingEnabled ? "Pencil active" : isSnapping ? `${routingCosting === "pedestrian" ? "Walk" : "Bike"} snapping` : route ? "Route ready" : "Ready";

  return (
    <main className="h-dvh overflow-hidden bg-white text-ink">
      <header className="flex h-12 items-center justify-between border-b border-border bg-white px-3 sm:px-5">
        <div className="flex items-center gap-3">
          <div className="flex h-7 w-7 items-center justify-center bg-ink text-white"><Bike size={16} strokeWidth={2.2} /></div>
          <div><p className="text-sm font-black uppercase leading-none">Bike Art</p><p className="mt-1 hidden text-[10px] font-bold uppercase text-stone sm:block">Route drawing studio</p></div>
        </div>
        <div className="flex items-center gap-2 text-[10px] font-black uppercase text-stone">
          <span className={`h-2 w-2 ${busy || drawingEnabled ? "animate-pulse bg-accent" : route ? "bg-[#1f7a3f]" : "bg-stone"}`} />
          {status}
        </div>
      </header>

      <section className="relative h-[calc(100dvh-48px)]">
        <RouteMap
          center={mapCenter}
          drawingEnabled={mode === "draw" && drawingEnabled}
          endPoint={endPoint}
          fitRoute={!drawingEnabled}
          onDrawEnd={endStroke}
          onDrawPoint={addStrokePoint}
          onDrawStart={startStroke}
          onMapClick={(point) => choosePlace({ label: `Map point ${point.lat.toFixed(5)}, ${point.lon.toFixed(5)}`, ...point })}
          rawGeometry={mode === "draw" ? rawGeometry : []}
          selectingLocation={selectingLocation}
          snappedGeometry={mode === "shape" ? route?.geometry ?? [] : activeGeometry}
          startPoint={startPoint}
        />

        <form onSubmit={generate} className="absolute left-3 right-3 top-3 z-10 border border-border bg-white p-3 sm:left-5 sm:right-auto sm:top-5 sm:w-[360px] sm:p-4">
          <div className="grid h-9 grid-cols-2 border border-border bg-cream p-0.5">
            <ModeButton active={mode === "shape"} icon={<Sparkles size={14} />} label="Generate" onClick={() => switchMode("shape")} />
            <ModeButton active={mode === "draw"} icon={<Pencil size={14} />} label="Draw" onClick={() => switchMode("draw")} />
          </div>

          <p className="mt-3 text-[10px] font-black uppercase text-stone">{mode === "shape" ? "Route generator" : "Pencil routing"}</p>
          <h1 className="mt-1 text-2xl font-black leading-none">{mode === "shape" ? "Name it. Ride it." : "Draw it. Snap it."}</h1>

          <label className="mt-4 block text-[10px] font-black uppercase text-stone" htmlFor="location">Map area</label>
          <div className="relative mt-1.5">
            <Search aria-hidden="true" className="absolute left-3 top-1/2 -translate-y-1/2 text-stone" size={16} />
            <input id="location" className="h-11 w-full border border-border bg-cream pl-9 pr-12 text-sm font-bold outline-none focus:border-ink focus:bg-white" onChange={(event) => { setLocationQuery(event.target.value); setSelectedPlace(null); }} placeholder="Search for a place" value={locationQuery} />
            <button aria-label="Select map area" className={`absolute right-0 top-0 flex h-11 w-11 items-center justify-center border-l border-border ${selectingLocation ? "bg-ink text-white" : "bg-white text-ink"}`} onClick={() => { setSelectingLocation((current) => !current); setSuggestions([]); }} title="Select map area" type="button"><MapPin size={17} /></button>
          </div>

          {suggestions.length > 0 ? <div className="absolute left-3 right-3 top-[201px] z-20 border border-border bg-white sm:left-4 sm:right-4 sm:top-[209px]">{suggestions.map((place) => <button className="block w-full border-b border-border px-3 py-2.5 text-left text-xs font-bold last:border-b-0 hover:bg-cream" key={`${place.lat}-${place.lon}`} onClick={() => choosePlace(place)} type="button">{place.label}</button>)}</div> : null}
          {selectingLocation ? <p className="mt-2 text-[10px] font-black uppercase text-accent">Select point on map</p> : null}

          {mode === "shape" ? (
            <>
              <label className="mt-3 block text-[10px] font-black uppercase text-stone" htmlFor="shape">Outline shape</label>
              <input id="shape" className="mt-1.5 h-11 w-full border border-border bg-cream px-3 text-sm font-bold outline-none focus:border-ink focus:bg-white" maxLength={60} onChange={(event) => setShapePrompt(event.target.value)} placeholder="Heart, shark, airplane..." value={shapePrompt} />
              <p className="mt-2 text-[10px] font-bold uppercase text-stone">Heart / Cat / Fish / Star / Cup / Flower</p>
            </>
          ) : (
            <div className="mt-3 border border-border bg-cream px-3 py-2">
              <p className="text-[9px] font-black uppercase text-stone">Live snap</p>
              <p className="mt-1 text-xs font-black uppercase">{isSnapping ? "Working" : snappedGeometry.length > 1 ? "Matched" : "Ready"}</p>
            </div>
          )}

          <div className="mt-3 border border-border bg-cream p-2">
            <p className="text-[9px] font-black uppercase text-stone">Routing mode</p>
            <div className="mt-2 grid h-9 grid-cols-2 border border-border bg-white p-0.5">
              <RoutingButton active={routingCosting === "pedestrian"} disabled={busy || drawingEnabled} icon={<Footprints size={14} />} label="Walk" onClick={() => changeRoutingCosting("pedestrian")} />
              <RoutingButton active={routingCosting === "bicycle"} disabled={busy || drawingEnabled} icon={<Bike size={14} />} label="Bike" onClick={() => changeRoutingCosting("bicycle")} />
            </div>
          </div>

          {error ? <p className="mt-3 border-l-2 border-accent pl-2 text-xs font-bold text-accent">{error}</p> : null}

          {mode === "shape" ? (
            <div className="mt-3 grid grid-cols-[1fr_44px] gap-2">
              <button className="flex h-11 items-center justify-center gap-2 bg-ink text-xs font-black uppercase text-white hover:bg-black disabled:bg-stone" disabled={isGenerating} type="submit"><Sparkles size={16} />{isGenerating ? "Working" : "Generate route"}</button>
              <button aria-label="Clear route" className="icon-button danger" disabled={!route} onClick={clearRoute} title="Clear route" type="button"><Trash2 size={18} /></button>
            </div>
          ) : (
            <div className="mt-3 grid grid-cols-[1fr_44px_44px] gap-2">
              <button className={`flex h-11 items-center justify-center gap-2 text-xs font-black uppercase ${drawingEnabled ? "bg-accent text-white" : "bg-ink text-white hover:bg-black"}`} disabled={isSnapping} onClick={enablePencil} type="button"><Pencil size={16} />{drawingEnabled ? "Drawing" : rawGeometry.length > 1 ? "Redraw" : "Draw route"}</button>
              <button aria-label="Step back" className="icon-button" disabled={rawGeometry.length < 2 || drawingEnabled || isSnapping} onClick={undoDraw} title="Step back" type="button"><Undo2 size={18} /></button>
              <button aria-label="Clear route" className="icon-button danger" disabled={rawGeometry.length === 0 && !route} onClick={clearRoute} title="Clear route" type="button"><Trash2 size={18} /></button>
            </div>
          )}
        </form>

        {isGenerating ? (
          <section aria-live="polite" className="absolute inset-0 z-20 flex items-center justify-center bg-white/70 px-5">
            <div className="w-full max-w-[460px] border border-ink bg-white p-5 sm:p-6">
              <div className="flex items-center justify-between text-[10px] font-black uppercase text-stone"><span>Building route</span><span>{String(loadingIndex + 1).padStart(2, "0")} / 05</span></div>
              <div className="mt-3 h-1 bg-road"><div className="h-full bg-accent transition-all duration-[140ms]" style={{ width: `${((loadingIndex + 1) / loadingMessages.length) * 100}%` }} /></div>
              <p className="mt-5 text-xl font-black leading-tight">{loadingMessages[loadingIndex]}</p>
            </div>
          </section>
        ) : null}

        <section className="absolute bottom-3 left-3 right-3 z-10 grid h-16 grid-cols-[1fr_1fr_1fr_64px] divide-x divide-border border border-border bg-white sm:bottom-5 sm:left-5 sm:right-5 sm:h-[68px] sm:grid-cols-[1fr_1fr_1fr_160px]">
          <Stat label="Distance" unit="mi" value={route ? route.distanceMiles.toFixed(1) : drawDistance > 0 ? drawDistance.toFixed(1) : "--"} />
          <Stat label="Duration" unit="min" value={route ? route.estimatedRideMinutes : drawDuration > 0 ? Math.max(1, Math.round(drawDuration / 60)) : "--"} />
          <Stat label={mode === "shape" ? "Outline" : "Route"} value={mode === "shape" ? shapeName ?? "--" : rawGeometry.length > 1 ? "Freehand" : "--"} />
          {route ? <a aria-label="Export GPX" className="flex items-center justify-center gap-2 bg-ink text-xs font-black uppercase text-white hover:bg-black" href={absoluteApiUrl(route.gpxUrl)}><Download size={17} /><span className="hidden sm:inline">Export GPX</span></a> : <div className="flex items-center justify-center bg-cream text-stone"><Download size={17} /></div>}
        </section>
      </section>
    </main>
  );
}

function ModeButton({ active, icon, label, onClick }: { active: boolean; icon: React.ReactNode; label: string; onClick: () => void }) {
  return <button className={`flex items-center justify-center gap-2 text-[10px] font-black uppercase ${active ? "bg-ink text-white" : "text-stone hover:bg-white hover:text-ink"}`} onClick={onClick} type="button">{icon}{label}</button>;
}

function RoutingButton({ active, disabled, icon, label, onClick }: { active: boolean; disabled: boolean; icon: React.ReactNode; label: string; onClick: () => void }) {
  return <button className={`flex items-center justify-center gap-2 text-[10px] font-black uppercase disabled:cursor-not-allowed disabled:opacity-50 ${active ? "bg-ink text-white" : "text-stone hover:bg-cream hover:text-ink"}`} disabled={disabled} onClick={onClick} type="button">{icon}{label}</button>;
}

function Stat({ label, unit, value }: { label: string; unit?: string; value: number | string }) {
  return <div className="flex min-w-0 flex-col justify-center px-3 sm:px-4"><p className="truncate text-[9px] font-black uppercase text-stone">{label}</p><p className="mt-1 truncate text-base font-black capitalize leading-none sm:text-xl">{value}{unit ? <span className="ml-1 text-[10px] text-stone">{unit}</span> : null}</p></div>;
}

function samePoint(first: Coordinates | undefined, second: Coordinates) {
  return Boolean(first && first.lat === second.lat && first.lon === second.lon);
}

function delay(milliseconds: number) {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds));
}
