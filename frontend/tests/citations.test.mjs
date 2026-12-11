// Run by frontend-tests: node --experimental-strip-types --test tests/citations.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { citedMoments, citedPassages } from "../lib/citations.ts";

test("the moments an answer cites, once each, in the order cited", () => {
  const answer = "Le budget est voté [00:12:34], puis rediscuté [01:02:00]. Voir aussi 00:12:50 et [00:12:34] ; à 14:30 la pause.";
  assert.deepEqual(citedMoments(answer, 3 * 3600), [754, 3720]);
});

test("moments past the end of the video are dropped", () => {
  assert.deepEqual(citedMoments("Au début [00:00:05] et à la fin [02:00:00].", 600), [5]);
  assert.deepEqual(citedMoments("Aucun horodatage.", 600), []);
});

const sources = [
  { n: 1, video_id: "a", title: "Réunion A", start_seconds: 100, end_seconds: 160 },
  { n: 2, video_id: "b", title: "Réunion B", start_seconds: 0, end_seconds: 60 },
  { n: 3, video_id: "a", title: "Réunion A", start_seconds: 170, end_seconds: 230 },
  { n: 4, video_id: "a", title: "Réunion A", start_seconds: 900, end_seconds: 960 },
];

test("library passages: each number once, neighbouring passages of a video joined", () => {
  const answer = "Décidé [2], confirmé ensuite [1, 3] puis [1]. Plus tard [4]. Une année [2024] n'est pas un renvoi.";
  assert.deepEqual(citedPassages(answer, sources), [
    { numbers: [2], video_id: "b", title: "Réunion B", start_seconds: 0, end_seconds: 60 },
    { numbers: [1, 3], video_id: "a", title: "Réunion A", start_seconds: 100, end_seconds: 230 },
    { numbers: [4], video_id: "a", title: "Réunion A", start_seconds: 900, end_seconds: 960 },
  ]);
});

test("an answer that cites nothing lists nothing", () => {
  assert.deepEqual(citedPassages("Rien de cité.", sources), []);
  assert.deepEqual(citedPassages("Un numéro inconnu [9].", sources), []);
});

test("the transcript line said at a moment", async () => {
  const { textAt, EXCERPT_CHARS } = await import("../lib/citations.ts");
  const segments = [{ start_seconds: 0, text: "Bonjour." }, { start_seconds: 10, text: "Le budget." }, { start_seconds: 20, text: "x".repeat(400) }];
  assert.equal(textAt(segments, 12), "Le budget.");
  assert.equal(textAt(segments, 10), "Le budget.");
  assert.equal(textAt(segments, 0), "Bonjour.");
  assert.equal(textAt(segments, 25).length, EXCERPT_CHARS);
  assert.equal(textAt([], 5), "");
});
