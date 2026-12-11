// Run by frontend-tests: node --experimental-strip-types --test tests/firstSteps.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { doneCount, firstSteps, showFirstSteps } from "../lib/firstSteps.ts";

const state = (steps, hidden = false) => ({ hidden, steps: { import: false, ask: false, rename: false, review: false, ...steps } });

test("shown until every step is done or the list is hidden", () => {
  assert.equal(showFirstSteps(null), false);
  assert.equal(showFirstSteps(state({})), true);
  assert.equal(showFirstSteps(state({ import: true, ask: true, rename: true })), true);
  assert.equal(showFirstSteps(state({ import: true, ask: true, rename: true, review: true })), false);
  assert.equal(showFirstSteps(state({ import: true }, true)), false);
  assert.equal(doneCount(state({ import: true, review: true })), 2);
});

test("the four steps, in order; renaming opens the latest video when there is one", () => {
  assert.deepEqual(firstSteps(null).map(step => step.key), ["import", "ask", "rename", "review"]);
  assert.equal(firstSteps(null).find(step => step.key === "rename").href, "/library");
  assert.equal(firstSteps("abc").find(step => step.key === "rename").href, "/videos/abc");
  assert.equal(firstSteps(null)[0].href, null);
});
