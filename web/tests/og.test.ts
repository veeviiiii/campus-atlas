import assert from "node:assert/strict";
import { test } from "node:test";

import { ogVersion } from "../src/lib/og";

const card = { winter: false, papers: 99, questions: 857, subjects: 26 };

test("the preview picture gets a new address whenever the card changes", () => {
  const v = ogVersion(card, 2);
  assert.equal(v, "2-99-857-26");
  assert.notEqual(ogVersion({ ...card, winter: true }, 2), v);
  assert.notEqual(ogVersion({ ...card, papers: 100 }, 2), v);
  assert.notEqual(ogVersion({ ...card, questions: 858 }, 2), v);
  assert.notEqual(ogVersion({ ...card, subjects: 27 }, 2), v);
  assert.notEqual(ogVersion(card, 3), v);
  assert.match(v, /^[0-9a-z-]+$/, "safe in a URL as it is");
});
