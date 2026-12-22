import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { REFERENCE_PLATFORM, compareSignature } from "./visual-reference.mjs";

const signature = (height, value) => ({ height, rgb: new Array(240).fill(value) });

test("a signature within the tolerances matches its reference on any platform", () => {
  for (const platform of ["linux", "darwin", "win32"]) {
    assert.deepEqual(compareSignature("tree-en", signature(400, 120), signature(424, 129), platform), { issues: [], unreferenced: false });
    const moved = compareSignature("tree-en", signature(400, 120), signature(425, 130), platform);
    assert.equal(moved.issues.length, 2, "its height and its colours are told apart");
    assert.match(moved.issues[0], /height changed from 425px to 400px/);
    assert.match(moved.issues[1], /differs from its visual baseline by 10\.00/);
  }
});

test("a fixture without a reference fails on the reference platform only", () => {
  assert.equal(REFERENCE_PLATFORM, "linux");
  assert.deepEqual(compareSignature("providers-fr", signature(400, 120), undefined, "linux"),
    { issues: ["Missing linux visual baseline for providers-fr"], unreferenced: false });
  for (const platform of ["darwin", "win32"]) {
    assert.deepEqual(compareSignature("providers-fr", signature(400, 120), undefined, platform), { issues: [], unreferenced: true });
    // A reference of another length is no reference for this measure either.
    assert.deepEqual(compareSignature("providers-fr", signature(400, 120), { height: 400, rgb: [1, 2, 3] }, platform), { issues: [], unreferenced: true });
  }
});

test("the reference platform holds every reference another platform has", async () => {
  const baselines = JSON.parse(await readFile(new URL("visual-baselines.json", import.meta.url), "utf8"));
  const reference = new Set(Object.keys(baselines[REFERENCE_PLATFORM]));
  for (const [platform, fixtures] of Object.entries(baselines)) {
    assert.deepEqual(Object.keys(fixtures).filter(fixture => !reference.has(fixture)), [], platform);
  }
});
