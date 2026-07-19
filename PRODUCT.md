# Bike Art

Bike Art creates a single walking- or bicycle-navigable GPS art route from either a simple shape description or a freehand map drawing.

## Creation modes

- **Generate:** choose a map area, request a simple outline shape, and select walking or bicycle navigation. Walking is the default.
- **Draw:** activate the pencil and draw one continuous line. Walking navigation is the default, with bicycle navigation available from a compact routing selector. The red guide remains visible while Valhalla progressively returns the black navigable match. Releasing the pointer finalizes the endpoint and enables GPX export; step back and clear remain available for correction.

## Core workflow

1. The rider searches for a starting place or selects a point directly on the map.
2. The rider enters a simple outline shape such as heart, fish, cat, star, airplane, or flower.
3. The system privately converts the silhouette into a four-connected pixel outline, reads nearby OpenStreetMap intersections and block dimensions, aligns the pixels with the dominant local road angle, and tries four start-on-outline placements at two footprint sizes.
4. Valhalla validates each ordered pixel route using the selected walking or bicycle costing. Candidates with excessive drift, distance, loops, or U-turns are rejected.
5. The rider sees only the final navigable route, distance, duration, recognized outline, and GPX export.

The hidden target is an outer silhouette only. It must not contain decorative interior details, and it is not returned to the frontend.

## Supported outlines

Airplane, bike, cat, circle, coffee cup, dog, fish, flower, heart, lightning bolt, shark, square, star, and triangle.

Unsupported descriptions return a clear list of simpler shapes rather than silently generating the wrong route.

## Product principles

- Walking by default, with bicycle routing available
- One final route, with no alternatives or scoring
- Mobile-first, map-first interaction
- Selected start lies on the hidden target outline
- Legal walking and bicycle access come from Valhalla's OpenStreetMap graph
- Clear OpenStreetMap attribution
- GPX contains only the final navigation geometry
- Garmin integration remains out of scope

## Routing

The generated outline is rasterized to 20-80 four-connected grid points. Its physical cell dimensions come from nearby OSM street segments, and defining pixel corners are retained in a maximum of 20 routing anchors. Valhalla receives those ordered anchors with `costing: pedestrian` or `costing: bicycle`.

If Valhalla cannot produce a continuous legal match, or if the result adds large detours or unintended loops, the API rejects it instead of exporting fallback geometry.

## Architecture

- `apps/web`: Next.js, TypeScript, MapLibre GL, location search, shape generation, pencil drawing, route display, GPX action
- `apps/api`: FastAPI, OSM street-grid analysis, pixel outline placement, Valhalla navigation, Nominatim search, GPX generation
- `packages/shared`: shared route contracts and geometry utilities
- PostgreSQL/PostGIS: retained for future route persistence and spatial analysis
- OpenStreetMap: basemap data, Overpass street topology, Nominatim geocoding, and Valhalla routing graph; CARTO serves the light raster tiles
