// Run by frontend-tests: node --experimental-strip-types --test tests/mentions.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { applyMention, matching, mentionAt, scopeDescription, scopeVideoIds, SCOPE_MAX_VIDEOS } from "../lib/mentions.ts";

test("a mention is « @ » at the start or after a space, on the same line", () => {
  assert.deepEqual(mentionAt("@Com", 4), { start: 0, query: "Com" });
  assert.deepEqual(mentionAt("Que dit @Claire Mar", 19), { start: 8, query: "Claire Mar" });
  assert.deepEqual(mentionAt("Que dit @", 9), { start: 8, query: "" });
  assert.equal(mentionAt("écrire à jean@acme.fr", 21), null);
  assert.equal(mentionAt("@Comité\nautre", 13), null);
  assert.equal(mentionAt("@ budget", 8), null);
  assert.equal(mentionAt(`@${"x".repeat(41)}`, 42), null);
  assert.equal(mentionAt("Aucune mention", 5), null);
});

test("suggestions: a word that starts with the query first, accents ignored", () => {
  const names = ["Budget 2025", "Réunion budget", "Éric Durand", "Ressources"];
  assert.deepEqual(matching(names, "bud", name => name), ["Budget 2025", "Réunion budget"]);
  assert.deepEqual(matching(names, "eric", name => name), ["Éric Durand"]);
  assert.deepEqual(matching(names, "sou", name => name), ["Ressources"]);
  assert.deepEqual(matching(names, "", name => name, 2), ["Budget 2025", "Réunion budget"]);
});

test("picking a suggestion puts its name in the question", () => {
  assert.deepEqual(applyMention("Que dit @cla sur le budget ?", { start: 8, query: "cla" }, "Claire Martin"),
    { text: "Que dit Claire Martin sur le budget ?", caret: 21 });
  assert.deepEqual(applyMention("Décisions de @Com", { start: 13, query: "Com" }, "Comité"),
    { text: "Décisions de Comité ", caret: 20 });
});

const tag = { kind: "tag", key: "Finance", label: "Finance", videoIds: ["a", "b"] };
const person = { kind: "person", key: "7", label: "Claire Martin", videoIds: ["b", "c"] };

test("the scope is every video of any pick, each once", () => {
  assert.deepEqual(scopeVideoIds([tag, person]), { ids: ["a", "b", "c"], truncated: false });
  const many = { kind: "series", key: "s", label: "Comité", videoIds: Array.from({ length: SCOPE_MAX_VIDEOS + 3 }, (_, i) => `v${i}`) };
  const { ids, truncated } = scopeVideoIds([many]);
  assert.equal(ids.length, SCOPE_MAX_VIDEOS);
  assert.equal(truncated, true);
});

test("the scope is described the way the library describes its filters", () => {
  assert.equal(scopeDescription([tag, person, { kind: "series", key: "s", label: "Comité", videoIds: [] }, { kind: "video", key: "v", label: "Point projet", videoIds: ["v"] }]),
    "tag « Finance » ou vidéos citant « Claire Martin » ou série « Comité » ou « Point projet »");
  assert.equal(scopeDescription([{ ...tag, label: "x".repeat(300) }]).length, 200);
});
