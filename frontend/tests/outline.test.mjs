// Run by frontend-tests: node --experimental-strip-types --test tests/outline.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { summaryOutline } from "../lib/outline.ts";

test("the sections of a summary, with the line each starts on", () => {
  const summary = "# Déroulé\n- [00:00:00] Accueil\n\n# Résumé exécutif  \nTexte.\n\n# Points clés :\n- un\n\n# **Décisions**\n- deux";
  assert.deepEqual(summaryOutline(summary), [
    { line: 0, title: "Déroulé" }, { line: 3, title: "Résumé exécutif" }, { line: 6, title: "Points clés" }, { line: 9, title: "Décisions" },
  ]);
});

test("a lone title above the sections is skipped", () => {
  const summary = "# Compte rendu\n## Contexte\na\n## Décisions\nb\n### Détail\nc\n## Suite\nd";
  assert.deepEqual(summaryOutline(summary).map(entry => entry.title), ["Contexte", "Décisions", "Suite"]);
});

test("no table of contents for fewer than three sections, nor for code or plain text", () => {
  assert.deepEqual(summaryOutline("# Un\na\n# Deux\nb"), []);
  assert.deepEqual(summaryOutline("Un texte sans rubrique.\n#hashtag\n- # pas un titre"), []);
  assert.deepEqual(summaryOutline("```\n# a\n# b\n# c\n```"), []);
  assert.deepEqual(summaryOutline(""), []);
});

test("titles keep underscores and asterisks inside words", () => {
  const summary = "# snake_case et 2*3\n# Deux\n# Trois";
  assert.equal(summaryOutline(summary)[0].title, "snake_case et 2*3");
});
