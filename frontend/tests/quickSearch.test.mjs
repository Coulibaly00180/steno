// Run by frontend-tests: node --experimental-strip-types --test tests/quickSearch.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { isShortcut, quickResults, PEOPLE_LIMIT } from "../lib/quickSearch.ts";

const key = (key, more = {}) => ({ key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...more });

test("Ctrl+K and Cmd+K open the search, nothing else does", () => {
  assert.equal(isShortcut(key("k", { ctrlKey: true })), true);
  assert.equal(isShortcut(key("K", { metaKey: true })), true);
  assert.equal(isShortcut(key("k")), false);
  assert.equal(isShortcut(key("k", { ctrlKey: true, shiftKey: true })), false);
  assert.equal(isShortcut(key("j", { ctrlKey: true })), false);
});

const videos = [
  { id: "a", original_filename: "Budget 2026.mp4", snippet: { text: "le budget voté", ranges: [[3, 9]], source: "transcript", start_seconds: 754.6 } },
  { id: "b", original_filename: "Comité Éole.mp4", snippet: { text: "proche du sujet", ranges: [], source: "meaning", start_seconds: 12 } },
  { id: "c", original_filename: "Notes.mp4", snippet: null },
];

test("videos by title, then people, then passages, each with where it opens", () => {
  const results = quickResults("budget", videos, [{ id: 7, name: "Claire Budget", videos: 2 }]);
  assert.deepEqual(results.map(result => [result.kind, result.href]), [
    ["video", "/videos/a"], ["person", "/entities/7"], ["passage", "/videos/a?t=754"], ["passage", "/videos/b?t=12"],
  ]);
  assert.equal(results[2].seconds, 754);
});

test("titles are matched without accents; a video without a passage is only listed by title", () => {
  assert.deepEqual(quickResults("eole", videos, []).filter(result => result.kind === "video").map(result => result.key), ["b"]);
  assert.deepEqual(quickResults("notes", videos, []).map(result => result.kind), ["video", "passage", "passage"]);
});

test("too short a query finds nothing; people are capped", () => {
  assert.deepEqual(quickResults(" b ", videos, []), []);
  const people = Array.from({ length: 9 }, (_, id) => ({ id, name: `P${id}`, videos: 1 }));
  assert.equal(quickResults("p0", [], people).length, PEOPLE_LIMIT);
});
