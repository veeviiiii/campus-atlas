import assert from "node:assert/strict";
import { test } from "node:test";

import { HERO_TOPICS_PER_SUBJECT, homeSummary, readerOf, readersSay } from "../src/lib/home";
import { entry } from "./fixture";

test("the home page gets a summary of the packs, not the packs", () => {
  const one = entry();
  const two = { key: "test-college/test-course-sem2", pack: { ...entry().pack, stats: { papers: 2, questions: 4, repeats: 0, dropped_bleed_through: 3 } } };
  two.pack.harness = { eval: { found: 18, expected: 19, misses: [7], source: "expected_repeats.json" } };
  const s = homeSummary([one, two]);

  const subjects = one.pack.subjects.length + two.pack.subjects.length;
  assert.deepEqual(s.totals, { papers: 5, questions: 9, subjects, repeats: 1, dropped: 3 }); // every course on the site
  assert.deepEqual(s.checked, { course: "Test Course", expected: 19, found: 18 });
  // the planet holds topics from every pack, at most HERO_TOPICS_PER_SUBJECT of each subject: a name, a
  // heat, a weight and a link each, and nothing more
  const lasers = s.hero?.cities.filter((c) => c.name === "Lasers") ?? [];
  assert.deepEqual(
    lasers.map((c) => c.href),
    ["/c/test-college/test-course-sem1/physics/#topic-lasers", "/c/test-college/test-course-sem2/physics/#topic-lasers"],
  );
  assert.deepEqual(Object.keys(lasers[0] ?? {}).sort(), ["heat", "href", "lat", "lng", "name", "rank", "weight"]);
  assert.equal(lasers[0]?.heat, "once");
  for (const c of s.hero?.cities ?? []) assert.ok(c.rank >= 0 && c.rank < HERO_TOPICS_PER_SUBJECT);
  const shown = (e: typeof one) => e.pack.subjects.reduce((n, x) => n + Math.min(HERO_TOPICS_PER_SUBJECT, x.units.flatMap((u) => u.topics).length), 0);
  assert.equal(s.hero?.cities.length, shown(one) + shown(two));
  assert.ok(s.hero?.cities.every((c) => Math.abs(c.lat) < 62), "every topic turns past the front of the planet");
  assert.ok(!JSON.stringify(s).includes("He-Ne"), "no question text");

  assert.deepEqual(homeSummary([]), { hero: null, totals: { papers: 0, questions: 0, subjects: 0, repeats: 0, dropped: 0 }, checked: null, audited: null, reading: { say: "An AI model reads", open: false } });
});

test("the second reader's check is said only once every pack is checked and no proposed fix is waiting", () => {
  const audit = (proposed: number, corrected: number) => ({ reader: "a second reader", pages: 2, questions_checked: 5, corrected, dropped: 1, missed: 0, proposed });
  const withAudit = (proposed: number, corrected: number) => {
    const e = entry();
    e.pack.harness = { ...e.pack.harness, reading_audit: audit(proposed, corrected) };
    return e;
  };
  assert.equal(homeSummary([withAudit(0, 2), entry()]).audited, null); // one pack was never checked
  assert.equal(homeSummary([withAudit(0, 2), withAudit(3, 0)]).audited, null); // three fixes still wait for a person
  assert.deepEqual(homeSummary([withAudit(0, 2), withAudit(0, 0)]).audited, { questions: 10, fixed: 4 });
});

test("the home page names the models that read the questions, from the packs", () => {
  const read = (...models: (string | undefined)[]) =>
    homeSummary(models.map((model) => ({ ...entry(), pack: { ...entry().pack, harness: model ? { model } : undefined } }))).reading;
  // the site today: every pack read by Gemma 4
  assert.deepEqual(read("gemma-4-31b-it", "gemma-4-31b-it"), { say: "Gemma 4, an open-weight model, reads", open: true });
  assert.deepEqual(read("gemma-4-31b-it", "gemini-3.5-flash"), { say: "Gemma 4 (open weights) and Gemini 3.5 Flash read", open: false });
  assert.deepEqual(read("gemini-3.5-flash"), { say: "Gemini 3.5 Flash, Google's AI model, reads", open: false });
  assert.deepEqual(read(undefined), { say: "An AI model reads", open: false });
  assert.deepEqual(readerOf("gemini-3.5-flash-lite"), { name: "Gemini 3.5 Flash-Lite", open: false });
  assert.deepEqual(readerOf("qwen3-vl"), { name: "qwen3-vl", open: false });
  assert.equal(readersSay([{ name: "A", open: true }, { name: "B", open: false }, { name: "C", open: false }]), "A (open weights), B and C read");
});
