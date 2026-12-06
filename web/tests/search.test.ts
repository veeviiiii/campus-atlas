import assert from "node:assert/strict";
import { test } from "node:test";

import { entry, logic, pack } from "./fixture";
import { buildSearchIndex, highlighter, normalize, prepare, queryTokens, search } from "../src/lib/search";

const index = buildSearchIndex([entry()]);
const items = prepare(index);
const ids = (query: string) => search(items, query).map((it) => it.doc.q.id);

test("text is matched as plain lowercase words, LaTeX commands included", () => {
  assert.equal(normalize("\\frac{dy}{dx} in C++"), "frac dy dx in c++");
  assert.equal(normalize("Résumé"), "resume");
  assert.deepEqual(queryTokens("Laser  LASER laser"), ["laser"]);
});

test("the index holds every question, where it is from, and whether it came back", () => {
  assert.equal(index.docs.length, 5);
  assert.deepEqual(
    index.packs[0].exams.map((e) => e.id),
    ["mst1", "mst2", "end"],
  );
  assert.equal(index.packs[0].exams[0].session, "2025-26"); // so a paper with no date printed still shows its year
  const mst1 = index.docs.find((d) => d.q.id === "physics-mst1-q1");
  assert.deepEqual(mst1?.cameBack, { exam: "end", type: "exact" });
  assert.equal(mst1?.topic.unit, "Relativity");
});

test("a word matches the start of a word", () => {
  assert.deepEqual(ids("lase"), ["physics-end-q3"]);
  assert.deepEqual(ids("aser"), []);
});

test("every word must match; equal matches show the newer exam first", () => {
  assert.deepEqual(ids("lorentz equations"), ["physics-end-q1", "physics-mst1-q1"]);
  assert.deepEqual(ids("lorentz laser"), []);
  assert.deepEqual(ids(""), []);
});

test("words in the question count more than its topic, its topic more than its subject", () => {
  // "oscillations" is in the MST-2 question's text, and only in the End Sem question's topic
  assert.deepEqual(ids("oscillations"), ["physics-mst2-q2", "physics-end-q10"]);
  assert.equal(ids("relativity").length, 2); // unit name
  assert.equal(ids("applied physics").length, 5); // subject alias
});

test("a question keeps its class section in the index; a pack without sections has none", () => {
  const sectioned = buildSearchIndex([{ key: "test-college/test-course-sem1", pack: pack([logic()]) }]);
  const b = sectioned.docs.find((d) => d.q.id === "logic-end-b-q1");
  assert.equal(b?.q.class_section, "B");
  assert.equal(sectioned.docs.find((d) => d.q.id === "logic-mst1-q1")?.q.class_section, undefined);
  assert.deepEqual(sectioned.docs.find((d) => d.q.id === "logic-mst1-q1")?.cameBack, { exam: "end", type: "near", class_section: "B" });
  assert.equal(
    sectioned.packs[0].exams.filter((e) => e.id === "end").length,
    1, // one exam, both papers
  );
  assert.doesNotMatch(JSON.stringify(index), /class_section/);
});

test("results mark whole words, maths left alone", () => {
  const re = highlighter("lase c++");
  const parts = "He-Ne laser and C++".split(re!);
  assert.deepEqual(
    parts.filter((_, i) => i % 2),
    ["laser", "C++"],
  );
  assert.equal(highlighter("  "), undefined);
});
