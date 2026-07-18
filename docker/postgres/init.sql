CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS route_requests (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  starting_point TEXT NOT NULL,
  shape_prompt TEXT NOT NULL,
  min_distance_miles NUMERIC NOT NULL,
  max_distance_miles NUMERIC NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS route_candidates (
  id TEXT PRIMARY KEY,
  request_id UUID REFERENCES route_requests(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  distance_miles NUMERIC NOT NULL,
  safety_score INTEGER NOT NULL,
  bike_infrastructure_score INTEGER NOT NULL,
  shape_fit_score INTEGER NOT NULL,
  geometry GEOMETRY(LineString, 4326),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
