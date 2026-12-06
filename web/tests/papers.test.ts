import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";

import { EXAMS, logic, physics, question } from "./fixture";
import {
  cameBackMap,
  classSections,
  examDate,
  examHeading,
  examKind,
  examLabels,
  examName,
  examsSummary,
  examWhen,
  inOrder,
  isUndated,
  papersInOrder,
  papersOf,
  questionOrder,
  sessionOf,
  sessionsOf,
  setIn,
  subjectExams,
  withSection,
} from "../src/lib/papers";
import type { Pack } from "../src/lib/types";

test("exam dates and kinds", () => {
  assert.equal(examDate("2025-10"), "Oct 2025");
  assert.equal(examDate("someday"), "someday");
  assert.equal(examDate("2025"), "2025"); // the paper printed no month
  assert.equal(examKind("end-2024-25"), "end");
  assert.equal(examKind("mst1"), "mst1");
});

test("a session starts in July; packs before schema 1.1 have none", () => {
  assert.equal(sessionOf({ id: "mst1", name: "MST-1", date: "2025-07" }), "2025-26");
  assert.equal(sessionOf({ id: "end", name: "End Sem", date: "2026-01" }), "2025-26");
  assert.equal(sessionOf({ id: "end", name: "End Sem", date: "2025-06" }), "2024-25");
  assert.equal(sessionOf({ id: "end", name: "End Sem", date: "2026-01", session: "2030-31" }), "2030-31");
});

test("exams in the order they were held", () => {
  assert.deepEqual(
    inOrder(EXAMS).map((e) => e.id),
    ["mst1", "mst2", "end"],
  );
  const sameMonth = [
    { id: "end", name: "End Sem", date: "2025-12" },
    { id: "mst2", name: "MST-2", date: "2025-12" },
  ];
  assert.deepEqual(
    inOrder(sameMonth).map((e) => e.id),
    ["mst2", "end"],
  );
  const yearOnly = [
    { id: "end", name: "End Sem", date: "2025", session: "2024-25" },
    { id: "mst3", name: "MST-3", date: "2025", session: "2024-25" },
    { id: "mst1", name: "MST-1", date: "2025-02", session: "2024-25" },
    { id: "end-2023-24", name: "End Sem", date: "2024-05", session: "2023-24" },
  ];
  assert.deepEqual(
    inOrder(yearOnly).map((e) => e.id),
    ["end-2023-24", "mst1", "mst3", "end"],
  );
});

test("exam labels name the year only when a pack has several", () => {
  assert.deepEqual(examLabels(EXAMS), { end: "End Sem", mst1: "MST-1", mst2: "MST-2" });
  const twoYears = [...EXAMS, { id: "end-2024-25", name: "End Sem", date: "2025-01", session: "2024-25" }];
  assert.equal(examLabels(twoYears)["end-2024-25"], "End Sem 2024-25");
  assert.equal(examLabels(twoYears).mst1, "MST-1 2025-26");
  assert.deepEqual(sessionsOf(twoYears), ["2025-26", "2024-25"]);
  assert.equal(examsSummary(EXAMS), "MST-1 Oct 2025 · MST-2 Dec 2025 · End Sem Jan 2026");
  assert.equal(examsSummary(twoYears), "2025-26 · 2024-25");
});

test("papers with no year printed: no session, a label of their own, listed after every dated paper", () => {
  const noYear = [
    ...EXAMS,
    { id: "end-undated-2", name: "End Sem", date: null, session: null },
    { id: "end-undated", name: "End Sem", date: null, session: null },
  ];
  assert.equal(isUndated(noYear[3]), true);
  assert.equal(sessionOf(noYear[3]), null);
  assert.deepEqual(sessionsOf(noYear), ["2025-26"]);
  assert.equal(examDate(null), "no year");
  assert.equal(examWhen(noYear[3]), "no year (2)");
  assert.deepEqual(
    inOrder(noYear).map((e) => e.id),
    ["end-undated", "end-undated-2", "mst1", "mst2", "end"],
  );
  assert.equal(examLabels(noYear)["end-undated-2"], "End Sem, no year (2)");
  assert.equal(examLabels(noYear).end, "End Sem"); // still one year with a date
  assert.equal(examsSummary(noYear), "End Sem, no year · End Sem, no year (2) · MST-1 Oct 2025 · MST-2 Dec 2025 · End Sem Jan 2026");

  const s = physics();
  s.units[2].topics[0].questions.push({ ...s.units[2].topics[0].questions[0], id: "physics-end-undated-q1", exam: "end-undated" });
  assert.deepEqual(
    papersOf(noYear, s).map((p) => p.exam.id),
    ["end", "mst2", "mst1", "end-undated"], // newest first; the paper with no year goes last
  );
});

test("a paper that prints no date but whose session is known goes with its year, not under no year", () => {
  const noDate = [
    ...EXAMS,
    { id: "end-2024-25", name: "End Sem", date: null, session: "2024-25" },
    { id: "mst1-2024-25", name: "MST-1", date: null, session: "2024-25" },
  ];
  assert.equal(isUndated(noDate[3]), false);
  assert.equal(sessionOf(noDate[3]), "2024-25");
  assert.equal(examWhen(noDate[3]), "2024-25");
  assert.deepEqual(sessionsOf(noDate), ["2025-26", "2024-25"]);
  assert.deepEqual(
    inOrder(noDate).map((e) => e.id),
    ["mst1-2024-25", "end-2024-25", "mst1", "mst2", "end"], // by session, then MST-1 before End Sem
  );
  assert.equal(examLabels(noDate)["end-2024-25"], "End Sem 2024-25");
  assert.equal(examsSummary(noDate), "2025-26 · 2024-25"); // no "with no year"
  const one = [noDate[4], noDate[3]];
  assert.equal(examsSummary(one), "MST-1 2024-25 · End Sem 2024-25");
  // A heading names the year once: from the label when the pack has several years, else after it.
  assert.equal(examHeading(examLabels(one)["mst1-2024-25"], noDate[4]), "MST-1 · 2024-25");
  assert.equal(examHeading(examLabels(noDate)["mst1-2024-25"], noDate[4]), "MST-1 2024-25");
  assert.equal(examHeading("MST-2", EXAMS[2]), "MST-2 · Dec 2025");
  assert.equal(examHeading("End Sem, no year", { date: null, session: null }), "End Sem, no year");
});

test("a paper set in another semester: its name says so, and it sits in its own half of the session", () => {
  const moved = [
    { id: "mst1-2024-25", name: "MST-1", date: "2025-03", session: "2024-25" },
    { id: "end-2025-26", name: "End Sem", date: "2026-05", session: "2025-26" },
    { id: "mst2-2025-26-sem5", name: "MST-2", date: "2025-10", session: "2025-26", set_in_semester: 5 },
    { id: "end-2025-26-sem5", name: "End Sem", date: "2025-12", session: "2025-26", set_in_semester: 5 },
    { id: "mst1-2025-26", name: "MST-1", date: "2026-02", session: "2025-26" },
  ];
  assert.equal(setIn(moved[2]), 5);
  assert.equal(setIn(moved[0]), null);
  assert.equal(examName(moved[2]), "MST-2 (Sem 5)");
  assert.equal(examName(moved[0]), "MST-1");
  // A Semester 4 pack: Semester 5 (odd) runs July to December, before this semester's own sittings.
  assert.deepEqual(
    inOrder(moved).map((e) => e.id),
    ["mst1-2024-25", "mst2-2025-26-sem5", "end-2025-26-sem5", "mst1-2025-26", "end-2025-26"],
  );
  // A Semester 5 pack: a paper set in Semester 6 (even, January to June) comes after its own sittings.
  // (The other semester always has the other parity: the pipeline refuses the same one.)
  const odd = [
    { id: "mst1-2025-26-sem6", name: "MST-1", date: "2026-02", session: "2025-26", set_in_semester: 6 },
    { id: "end", name: "End Sem", date: "2025-12", session: "2025-26" },
    { id: "mst1", name: "MST-1", date: "2025-09", session: "2025-26" },
  ];
  assert.deepEqual(
    inOrder(odd).map((e) => e.id),
    ["mst1", "end", "mst1-2025-26-sem6"],
  );
  assert.equal(examLabels(moved)["end-2025-26-sem5"], "End Sem 2025-26 (Sem 5)");
  assert.equal(examLabels(moved)["end-2025-26"], "End Sem 2025-26");
  const oneYear = moved.filter((e) => e.id.endsWith("-sem5"));
  assert.deepEqual(examLabels(oneYear), { "mst2-2025-26-sem5": "MST-2 (Sem 5)", "end-2025-26-sem5": "End Sem (Sem 5)" });
  assert.equal(examsSummary(oneYear), "MST-2 (Sem 5) Oct 2025 · End Sem (Sem 5) Dec 2025");
});

test("papers: newest first, questions in the order printed on the paper", () => {
  const papers = papersOf(EXAMS, physics());
  assert.deepEqual(
    papers.map((p) => p.exam.id),
    ["end", "mst2", "mst1"],
  );
  // q10 after q3: by number, not as text
  assert.deepEqual(
    papers[0].questions.map((p) => p.q.id),
    ["physics-end-q1", "physics-end-q3", "physics-end-q10"],
  );
  assert.deepEqual(papers[0].pages, ["paper_end.pdf#p1"]);
});

test("a question that a later exam asked again knows it came back", () => {
  const back = cameBackMap(EXAMS, physics());
  assert.deepEqual(back.get("physics-mst1-q1"), { exam: "end", type: "exact" });
  assert.equal(back.size, 1);
});

test("a sitting with a paper per class section: one exam, two papers, Section A first, each from its own Q1", () => {
  const s = logic();
  assert.deepEqual(classSections(s), ["A", "B"]);
  assert.deepEqual(classSections(physics()), []);
  assert.deepEqual(
    subjectExams(EXAMS, s).map((e) => e.id),
    ["mst1", "end"], // two exams: the End Sem's two papers are one sitting
  );
  const papers = papersOf(EXAMS, s);
  assert.deepEqual(
    papers.map((p) => [p.exam.id, p.section]),
    [
      ["end", "A"], // newest exam first, and still Section A before B
      ["end", "B"],
      ["mst1", null],
    ],
  );
  assert.deepEqual(
    papers[0].questions.map((p) => p.q.id),
    ["logic-end-q1", "logic-end-q2"],
  );
  assert.deepEqual(
    papers[1].questions.map((p) => p.q.id),
    ["logic-end-b-q1", "logic-end-b-q2", "logic-end-b-q3"],
  );
  assert.deepEqual(
    papers[1].questions.map((p) => questionOrder(p.q)),
    [1, 2, 3],
  );
  assert.deepEqual(papers[0].pages, ["paper_end.pdf#p1"]);
  assert.deepEqual(papers[1].pages, ["paper_end.pdf#p2"]);
  assert.deepEqual(
    papersInOrder(EXAMS, s).map((p) => [p.exam.id, p.section]),
    [
      ["mst1", null],
      ["end", "A"],
      ["end", "B"],
    ],
  );
  // Without sections a paper has none, and the order is today's.
  assert.ok(papersOf(EXAMS, physics()).every((p) => p.section === null));
});

test("the published packs: a subject without class sections has one paper per exam, newest first", () => {
  const dir = path.join(process.cwd(), "..", "packs", "davv-sdsf");
  const files = fs.readdirSync(dir).filter((f) => f.endsWith(".json"));
  assert.ok(files.length > 0);
  for (const f of files) {
    const pack = JSON.parse(fs.readFileSync(path.join(dir, f), "utf-8")) as Pack;
    for (const s of pack.subjects) {
      if (classSections(s).length) continue;
      const papers = papersOf(pack.sources.exams, s);
      assert.ok(papers.every((p) => p.section === null));
      assert.deepEqual(
        papers.map((p) => p.exam.id),
        subjectExams(pack.sources.exams, s)
          .map((e) => e.id)
          .reverse(),
        `${f} ${s.id}`,
      );
    }
  }
});

test("a paper's name adds its class section, and only then", () => {
  assert.equal(withSection("End Sem 2024-25", "B"), "End Sem 2024-25 · Section B");
  assert.equal(withSection("End Sem", null), "End Sem");
  assert.equal(withSection("End Sem", undefined), "End Sem");
});

test("came back in one section's paper names it; in both, only the exam", () => {
  const s = logic();
  assert.deepEqual(cameBackMap(EXAMS, s).get("logic-mst1-q1"), { exam: "end", type: "near", class_section: "B" });
  s.units[0].topics[0].questions[1].repeat_of = [{ id: "logic-mst1-q1", type: "exact" }]; // Section A asked it too
  // Section A word for word, Section B nearly the same: the closer one, as on the Likely topics tab.
  assert.deepEqual(cameBackMap(EXAMS, s).get("logic-mst1-q1"), { exam: "end", type: "exact" });
});

test("two questions of one exam asked an earlier one again: the closest repeat wins, in either order", () => {
  for (const nearFirst of [true, false]) {
    const s = physics(); // no class sections; physics-end-q1 repeats physics-mst1-q1 word for word
    const near = question("physics-end-q4", "end", 6, "State the Lorentz transformation.", [{ id: "physics-mst1-q1", type: "near" }]);
    const qs = s.units[0].topics[0].questions;
    if (nearFirst) qs.unshift(near);
    else qs.push(near);
    assert.deepEqual(cameBackMap(EXAMS, s).get("physics-mst1-q1"), { exam: "end", type: "exact" }, `near first: ${nearFirst}`);
  }
  // Strength counts only within one exam: a later exam still comes first.
  const s = physics();
  s.units[0].topics[0].questions[1].repeat_of = [{ id: "physics-mst1-q1", type: "same-topic" }];
  s.units[1].topics[0].questions[0].repeat_of = [{ id: "physics-mst1-q1", type: "exact" }]; // MST-2, before the End Sem
  assert.deepEqual(cameBackMap(EXAMS, s).get("physics-mst1-q1"), { exam: "end", type: "same-topic" });
});
