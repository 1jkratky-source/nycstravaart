import type {
  FinalizeRouteRequest,
  FinalizeRouteResponse,
  GeneratedRouteRequest,
  GeneratedRouteResponse,
  PlaceSuggestion,
  SnapTraceRequest,
  SnapSegmentResponse
} from "@bike-art/shared";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function snapBicycleTrace(payload: SnapTraceRequest) {
  return postJson<SnapSegmentResponse>("/routes/snap", payload, 15000);
}

export function finalizeRoute(payload: FinalizeRouteRequest) {
  return postJson<FinalizeRouteResponse>("/routes/finalize", payload, 10000);
}

export function generateShapeRoute(payload: GeneratedRouteRequest) {
  return postJson<GeneratedRouteResponse>("/routes/generate", payload, 45000);
}

export async function searchPlaces(query: string): Promise<PlaceSuggestion[]> {
  const response = await fetch(`${API_URL}/places/search?q=${encodeURIComponent(query)}`);
  if (!response.ok) {
    throw new Error(await responseError(response, "Place search failed."));
  }
  return response.json() as Promise<PlaceSuggestion[]>;
}

export function absoluteApiUrl(path: string) {
  return path.startsWith("http") ? path : `${API_URL}${path}`;
}

async function postJson<T>(path: string, payload: unknown, timeoutMs: number): Promise<T> {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(`${API_URL}${path}`, {
      body: JSON.stringify(payload),
      headers: { "Content-Type": "application/json" },
      method: "POST",
      signal: controller.signal
    });

    if (!response.ok) {
      throw new Error(await responseError(response, "The routing API could not complete this request."));
    }
    return response.json() as Promise<T>;
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new Error("Bicycle routing timed out. Draw a shorter section or try again.");
    }
    throw error;
  } finally {
    window.clearTimeout(timeout);
  }
}

async function responseError(response: Response, fallback: string) {
  try {
    const payload = (await response.json()) as { detail?: string | Array<{ msg?: string }> };
    if (typeof payload.detail === "string") return payload.detail;
    if (Array.isArray(payload.detail)) return payload.detail.map((item) => item.msg).filter(Boolean).join(" ") || fallback;
  } catch {
    // Fall through to the stable user-facing message.
  }
  return fallback;
}
