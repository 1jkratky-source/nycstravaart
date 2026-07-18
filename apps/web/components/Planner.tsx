"use client";

import type { Coordinates, PlaceSuggestion, RouteCandidate } from "@bike-art/shared";
import { Bike, Download, MapPin, Search, Sparkles, Trash2 } from "lucide-react";
import { FormEvent, useEffect, useState } from "react";
import { absoluteApiUrl, generateShapeRoute, searchPlaces } from "@/lib/api";
import { RouteMap } from "./RouteMap";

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
  const [error, setError] = useState<string | null>(null);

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

  function choosePlace(place: PlaceSuggestion) {
    setSelectedPlace(place);
    setLocationQuery(place.label);
    setMapCenter({ lat: place.lat, lon: place.lon });
    setSuggestions([]);
    setSelectingLocation(false);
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
      shapePrompt: shapePrompt.trim()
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

  return (
    <main className="h-dvh overflow-hidden bg-white text-ink">
      <header className="flex h-12 items-center justify-between border-b border-border bg-white px-3 sm:px-5">
        <div className="flex items-center gap-3">
          <div className="flex h-7 w-7 items-center justify-center bg-ink text-white"><Bike size={16} strokeWidth={2.2} /></div>
          <div><p className="text-sm font-black uppercase leading-none">Bike Art</p><p className="mt-1 hidden text-[10px] font-bold uppercase text-stone sm:block">Generated bicycle outlines</p></div>
        </div>
        <div className="flex items-center gap-2 text-[10px] font-black uppercase text-stone">
          <span className={`h-2 w-2 ${isGenerating ? "animate-pulse bg-accent" : route ? "bg-[#1f7a3f]" : "bg-stone"}`} />
          {isGenerating ? "Generating" : route ? "Route ready" : "Ready"}
        </div>
      </header>

      <section className="relative h-[calc(100dvh-48px)]">
        <RouteMap
          center={mapCenter}
          drawingEnabled={false}
          endPoint={route?.end}
          onDrawEnd={() => undefined}
          onDrawPoint={() => undefined}
          onDrawStart={() => undefined}
          onMapClick={(point) => choosePlace({ label: `Map point ${point.lat.toFixed(5)}, ${point.lon.toFixed(5)}`, ...point })}
          rawGeometry={[]}
          selectingLocation={selectingLocation}
          snappedGeometry={route?.geometry ?? []}
          startPoint={route?.start ?? selectedPlace ?? undefined}
        />

        <form onSubmit={generate} className="absolute left-3 right-3 top-3 z-10 border border-border bg-white p-3 sm:left-5 sm:right-auto sm:top-5 sm:w-[360px] sm:p-4">
          <p className="text-[10px] font-black uppercase text-stone">Route generator</p>
          <h1 className="mt-1 text-2xl font-black leading-none">Name it. Ride it.</h1>

          <label className="mt-4 block text-[10px] font-black uppercase text-stone" htmlFor="location">Start point</label>
          <div className="relative mt-1.5">
            <Search aria-hidden="true" className="absolute left-3 top-1/2 -translate-y-1/2 text-stone" size={16} />
            <input id="location" className="h-11 w-full border border-border bg-cream pl-9 pr-12 text-sm font-bold outline-none focus:border-ink focus:bg-white" onChange={(event) => { setLocationQuery(event.target.value); setSelectedPlace(null); }} placeholder="Search for a place" value={locationQuery} />
            <button aria-label="Select start on map" className={`absolute right-0 top-0 flex h-11 w-11 items-center justify-center border-l border-border ${selectingLocation ? "bg-ink text-white" : "bg-white text-ink"}`} onClick={() => { setSelectingLocation((current) => !current); setSuggestions([]); }} title="Select start on map" type="button"><MapPin size={17} /></button>
          </div>

          {suggestions.length > 0 ? <div className="absolute left-3 right-3 top-[153px] z-20 border border-border bg-white sm:left-4 sm:right-4 sm:top-[161px]">{suggestions.map((place) => <button className="block w-full border-b border-border px-3 py-2.5 text-left text-xs font-bold last:border-b-0 hover:bg-cream" key={`${place.lat}-${place.lon}`} onClick={() => choosePlace(place)} type="button">{place.label}</button>)}</div> : null}
          {selectingLocation ? <p className="mt-2 text-[10px] font-black uppercase text-accent">Click the map to place the start</p> : null}

          <label className="mt-3 block text-[10px] font-black uppercase text-stone" htmlFor="shape">Outline shape</label>
          <input id="shape" className="mt-1.5 h-11 w-full border border-border bg-cream px-3 text-sm font-bold outline-none focus:border-ink focus:bg-white" maxLength={60} onChange={(event) => setShapePrompt(event.target.value)} placeholder="Heart, shark, airplane..." value={shapePrompt} />
          <p className="mt-2 text-[10px] font-bold uppercase text-stone">Try heart, cat, fish, star, cup, flower</p>

          {error ? <p className="mt-3 border-l-2 border-accent pl-2 text-xs font-bold text-accent">{error}</p> : null}

          <div className="mt-3 grid grid-cols-[1fr_44px] gap-2">
            <button className="flex h-11 items-center justify-center gap-2 bg-ink text-xs font-black uppercase text-white hover:bg-black disabled:bg-stone" disabled={isGenerating} type="submit"><Sparkles size={16} />{isGenerating ? "Working" : "Generate route"}</button>
            <button aria-label="Clear route" className="icon-button danger" disabled={!route} onClick={() => { setRoute(null); setShapeName(null); }} title="Clear route" type="button"><Trash2 size={18} /></button>
          </div>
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
          <Stat label="Distance" unit="mi" value={route ? route.distanceMiles.toFixed(1) : "--"} />
          <Stat label="Duration" unit="min" value={route ? route.estimatedRideMinutes : "--"} />
          <Stat label="Outline" value={shapeName ?? "--"} />
          {route ? <a aria-label="Export GPX" className="flex items-center justify-center gap-2 bg-ink text-xs font-black uppercase text-white hover:bg-black" href={absoluteApiUrl(route.gpxUrl)}><Download size={17} /><span className="hidden sm:inline">Export GPX</span></a> : <div className="flex items-center justify-center bg-cream text-stone"><Download size={17} /></div>}
        </section>
      </section>
    </main>
  );
}

function Stat({ label, unit, value }: { label: string; unit?: string; value: number | string }) {
  return <div className="flex min-w-0 flex-col justify-center px-3 sm:px-4"><p className="truncate text-[9px] font-black uppercase text-stone">{label}</p><p className="mt-1 truncate text-base font-black capitalize leading-none sm:text-xl">{value}{unit ? <span className="ml-1 text-[10px] text-stone">{unit}</span> : null}</p></div>;
}

function delay(milliseconds: number) {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds));
}
