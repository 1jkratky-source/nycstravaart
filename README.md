# Bike Art

Create walking or bicycle GPS art in two modes: generate a street-aligned pixel outline, or draw directly on the map with a pencil. Walking navigation is the default, bicycle navigation is available from the routing selector, and completed routes export as GPX.

## Project structure

```text
apps/web        Next.js map, search, shape generation, pencil drawing, and export UI
apps/api        FastAPI OSM grid analysis, pixel placement, Valhalla routing, search, and GPX
packages/shared Shared TypeScript route contracts
```

## Local development

Requirements: Node.js 20+, Python 3.10+, and a reachable Valhalla server.

```bash
npm install
cd apps/api
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements-dev.txt
cd ../..
```

Start the API:

```bash
cd apps/api
BIKE_ART_ROUTING_PROVIDER=valhalla \
BIKE_ART_VALHALLA_URL=https://valhalla1.openstreetmap.de \
BIKE_ART_OVERPASS_URL=https://z.overpass-api.de/api/interpreter \
PYTHONPATH=. .venv/bin/python -m uvicorn app.main:app --reload --port 8000
```

Start the web app in another terminal:

```bash
npm run dev:web
```

Open [http://localhost:3000](http://localhost:3000). Next.js may choose port 3001 if 3000 is occupied.

Use `BIKE_ART_ROUTING_PROVIDER=mock` for deterministic tests or offline interface work.

## Tests

```bash
npm run typecheck
npm run test:shared
cd apps/api && .venv/bin/python -m pytest -q
```

## Docker

```bash
docker compose up --build
```

Docker configures the API to use the public Valhalla endpoint. The current GPX route store is in memory; PostgreSQL/PostGIS is reserved for future persistence.

## Live deployment

The recommended MVP deployment is:

- **Netlify:** Next.js frontend
- **Render:** FastAPI container
- **Valhalla and Overpass:** public OSM-backed endpoints for initial testing only

Netlify should not run the FastAPI service. Route generation makes several sequential Valhalla requests and GPX export currently relies on process memory, so a continuously running single-instance container is a better fit.

### 1. Put Bike Art in its own Git repository

This project must be pushed as a standalone repository, rather than as an untracked folder in the parent `Codex projects` repository.

```bash
cd "/Users/jakubkratky/Documents/Codex projects/Bike Art"
git init
git add .
git commit -m "Prepare Bike Art for deployment"
git branch -M main
git remote add origin https://github.com/YOUR_ACCOUNT/bike-art.git
git push -u origin main
```

### 2. Deploy the API on Render

1. In Render, select **New > Blueprint** and connect the Bike Art repository.
2. Render will read `render.yaml` and build `apps/api/Dockerfile`.
3. For `BIKE_ART_CORS_ORIGINS`, initially enter `["http://localhost:3000"]`.
4. Wait for the service to become healthy, then copy its `https://...onrender.com` URL.
5. Confirm `https://YOUR_API.onrender.com/health` returns an `ok` response.

Keep the API at one instance for now. The GPX route store is in memory, so multiple workers or instances would not share generated routes.

### 3. Deploy the frontend on Netlify

1. In Netlify, select **Add new project > Import an existing project** and connect the same repository.
2. Select `apps/web` as the **Package directory** and leave **Base directory** unset.
3. Netlify will use the root `netlify.toml`:
   - Build command: `npm run build`
   - Publish directory: `apps/web/.next`
4. Add this environment variable before deploying:

```text
NEXT_PUBLIC_API_URL=https://YOUR_API.onrender.com
```

5. Deploy and copy the resulting `https://YOUR_SITE.netlify.app` URL.

### 4. Allow the live frontend in FastAPI

In Render, replace `BIKE_ART_CORS_ORIGINS` with the exact Netlify production origin:

```text
["https://YOUR_SITE.netlify.app"]
```

Redeploy the API, then generate a route and download its GPX from the Netlify site. When adding a custom domain, add that exact origin to the same JSON list and redeploy.

### Production follow-ups

- Persist generated routes in PostgreSQL before scaling the API beyond one instance.
- Run a private Valhalla service or use a supported OSM-based Valhalla provider before inviting significant traffic; the public endpoint has no application-specific availability guarantee.
- Cache OSM street grids in PostGIS and use a supported Overpass provider before increasing generation traffic.
- Give Nominatim a production contact email/User-Agent and add caching or move to a managed OSM geocoder before increasing search traffic.
