# Bike Art

Bike Art creates a single bicycle-navigable GPS art route from either a simple shape description or a freehand map drawing.

## Creation modes

- **Generate:** choose a map area and request a simple outline shape.
- **Draw:** activate the pencil and draw one continuous line. Walking navigation is the default, with bicycle navigation available from a compact routing selector. The red guide remains visible while Valhalla progressively returns the black navigable match. Releasing the pointer finalizes the endpoint and enables GPX export; step back and clear remain available for correction.

## Core workflow

1. The rider searches for a starting place or selects a point directly on the map.
2. The rider enters a simple outline shape such as heart, fish, cat, star, airplane, or flower.
3. The system privately creates a continuous outer silhouette, infers the dominant local road angle, tries four start-on-outline placements at two local footprint sizes, then keeps the highest-fidelity valid route.
4. The system map-matches the complete outline to OpenStreetMap bicycle navigation using Valhalla.
5. The rider sees only the final navigable route, distance, duration, recognized outline, and GPX export.

The hidden target is an outer silhouette only. It must not contain decorative interior details, and it is not returned to the frontend.

## Supported outlines

Airplane, bike, cat, circle, coffee cup, dog, fish, flower, heart, lightning bolt, shark, square, star, and triangle.

Unsupported descriptions return a clear list of simpler shapes rather than silently generating the wrong route.

## Product principles

- Cycling only
- One final route, with no alternatives or scoring
- Mobile-first, map-first interaction
- Selected start lies on the hidden target outline
- Safety and legal bicycle access come from Valhalla's OpenStreetMap graph
- Clear OpenStreetMap attribution
- GPX contains only the final bicycle navigation geometry
- Garmin integration remains out of scope

## Routing

The generated outline contains 42 ordered geographic points. Ten internal routing anchors combine even outline coverage with the strongest defining corners. Valhalla receives those anchors in one request with `costing: bicycle`, preserving continuity while respecting bicycle access, one-way restrictions, private roads, and restricted roads.

If Valhalla cannot produce a continuous bicycle match, the API rejects the result instead of exporting straight fallback geometry.

## Architecture

- `apps/web`: Next.js, TypeScript, MapLibre GL, location search, shape generation, pencil drawing, route display, GPX action
- `apps/api`: FastAPI, procedural outline placement, Valhalla bicycle map matching, Nominatim search, GPX generation
- `packages/shared`: shared route contracts and geometry utilities
- PostgreSQL/PostGIS: retained for future route persistence and spatial analysis
- OpenStreetMap: basemap data, Nominatim geocoding, and Valhalla routing graph; CARTO serves the light raster tiles
