// Run by frontend-tests: node --experimental-strip-types --test tests/paragraphs.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { HARD_CHARS, SOFT_CHARS, formatReading, paragraphs, readingMinutes } from "../lib/paragraphs.ts";

const line = (start, text, speaker) => ({ start, end: start + 4, text, speaker });

test("a new paragraph at each change of speaker and at each pause", () => {
  const lines = [
    line(0, "Bonjour à tous.", "Anne"), line(4, "Commençons.", "Anne"),
    line(8, "Merci Anne.", "Paul"),
    line(14.5, "Après un silence.", "Paul"), line(18.6, "Sans silence.", "Paul"),
  ];
  assert.deepEqual(paragraphs(lines), [{ first: 0, last: 1 }, { first: 2, last: 2 }, { first: 3, last: 4 }]);
});

test("a long paragraph ends at a sentence end, or at any line past the hard limit", () => {
  const sentence = "Une phrase assez longue pour remplir le paragraphe petit à petit. ";
  const count = Math.ceil(SOFT_CHARS / sentence.length) + 2;
  const lines = Array.from({ length: count }, (_, index) => line(index * 4, sentence.trim()));
  const found = paragraphs(lines);
  assert.ok(found.length >= 2 && found.every(item => item.last >= item.first));
  // Every line is in exactly one paragraph, in order.
  assert.deepEqual(found.flatMap(item => Array.from({ length: item.last - item.first + 1 }, (_, i) => item.first + i)), lines.map((_, i) => i));

  const unfinished = Array.from({ length: 60 }, (_, index) => line(index * 4, "sans point final et qui continue encore"));
  assert.ok(paragraphs(unfinished).every(item => {
    const length = unfinished.slice(item.first, item.last + 1).reduce((total, current) => total + current.text.length + 1, 0);
    return length <= HARD_CHARS + 41;
  }));
});

test("lines without times (a translation) are grouped by length only", () => {
  assert.deepEqual(paragraphs([{ text: "Un." }, { text: "Deux." }]), [{ first: 0, last: 1 }]);
  assert.deepEqual(paragraphs([]), []);
});

test("reading time", () => {
  assert.equal(readingMinutes([{ text: "mot ".repeat(460) }]), 2);
  assert.equal(readingMinutes([{ text: "deux mots" }]), 1);
  assert.equal(readingMinutes([]), 0);
  assert.equal(formatReading(42), "42 min");
  assert.equal(formatReading(65), "1 h 05");
});

test("six hours of lines are grouped in a few milliseconds", () => {
  const lines = Array.from({ length: 8000 }, (_, index) => line(index * 2.7, "Une ligne de transcription ordinaire, de taille moyenne.", index % 50 < 40 ? "Anne" : "Paul"));
  const begin = performance.now();
  const found = paragraphs(lines);
  assert.ok(performance.now() - begin < 100 && found.length > 100);
});
