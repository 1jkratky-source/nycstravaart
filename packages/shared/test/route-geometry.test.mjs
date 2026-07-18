import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { mergeRouteGeometry, sampleRouteTrace } from "../dist/index.js";

describe("route geometry", () => {
  it("merges touching navigation segments without duplicating the join", () => {
    const first = [{ lat: 40, lon: -73 }, { lat: 40.001, lon: -73.001 }];
    const second = [{ lat: 40.001, lon: -73.001 }, { lat: 40.002, lon: -73.002 }];

    assert.deepEqual(mergeRouteGeometry(first, second), [first[0], first[1], second[1]]);
  });

  it("preserves correlated endpoints when the routing engine returns a small gap", () => {
    const first = [{ lat: 40, lon: -73 }, { lat: 40.001, lon: -73.001 }];
    const second = [{ lat: 40.00101, lon: -73.00101 }, { lat: 40.002, lon: -73.002 }];

    assert.equal(mergeRouteGeometry(first, second).length, 4);
  });
});

describe("drawn route sampling", () => {
  it("caps long pencil traces while preserving both endpoints", () => {
    const points = Array.from({ length: 240 }, (_, index) => ({ lat: 40 + index / 10_000, lon: -73 - index / 10_000 }));
    const sampled = sampleRouteTrace(points, 120);

    assert.equal(sampled.length, 120);
    assert.deepEqual(sampled[0], points[0]);
    assert.deepEqual(sampled.at(-1), points.at(-1));
  });

  it("does not mutate a trace that is already within the API limit", () => {
    const points = [{ lat: 40, lon: -73 }, { lat: 40.1, lon: -73.1 }];
    assert.deepEqual(sampleRouteTrace(points), points);
  });
});
