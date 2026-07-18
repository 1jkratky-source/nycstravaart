import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { mergeRouteGeometry } from "../dist/index.js";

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
