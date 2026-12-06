import assert from "node:assert/strict";
import { test } from "node:test";

import { EXAMS, logic, physics, question, topic, unit } from "./fixture";
import { basedOn, canRank, MIN_PAPERS, rankTopics, scoreRule, tooFew } from "../src/lib/likely";
import { classSections, examLabels, papersInOrder, subjectExams } from "../src/lib/papers";
import type { Subject } from "../src/lib/types";

test("topics ranked by the published rule: 60 for papers that asked it, 20 for coming back, up to 20 for its share of marks", () => {
  const ranked = rankTopics(EXAMS, physics());
  assert.deepEqual(
    ranked.map((t) => [t.topic.id, t.score]),
    [
      ["lorentz", 80], // 2 of 3 papers (40) + came back (20) + the heaviest topic, 17 marks (20)
      ["damped", 46], // 2 of 3 papers (40) + 5 of 17 marks (5.9; the End Sem question has none printed)
      ["lasers", 32], // 1 of 3 papers (20) + 10 of 17 marks (11.8)
    ],
  );
});

test("every topic says why it is ranked where it is", () => {
  const [lorentz, , lasers] = rankTopics(EXAMS, physics());
  assert.deepEqual(lorentz.reasons, ["Asked in MST-1 and End Sem", "Came back from MST-1 in the End Sem, word for word", "17 marks in total"]);
  assert.ok(lasers.reasons.includes("Its unit was never tested in the mid-sems"));
});

test("with several years the reasons count papers, years and kinds of exam", () => {
  const subject = physics();
  subject.units[2].topics[0].questions.push({ ...subject.units[2].topics[0].questions[0], id: "physics-end-2024-25-q3", exam: "end-2024-25" });
  const exams = [...EXAMS, { id: "end-2024-25", name: "End Sem", date: "2025-01", session: "2024-25" }];
  const lasers = rankTopics(exams, subject).find((t) => t.topic.id === "lasers");
  assert.equal(lasers?.reasons[0], "Asked in 2 of 4 papers (2 of 2 years): 2 End Sems");
});

test("only the subject's own papers count: the pack's other exams change nothing", () => {
  // The semester's pack has two more exams (another subject's papers); Physics has no paper in them.
  const exams = [
    ...EXAMS,
    { id: "mst3", name: "MST-3", date: "2025-12", session: "2025-26" },
    { id: "end-2024-25", name: "End Sem", date: "2025-01", session: "2024-25" },
  ];
  assert.deepEqual(
    subjectExams(exams, physics()).map((e) => e.id),
    ["mst1", "mst2", "end"],
  );
  assert.deepEqual(rankTopics(exams, physics()), rankTopics(EXAMS, physics()));
  // ...and the reasons don't speak of years the subject has no paper from
  assert.equal(rankTopics(exams, physics())[0].reasons[0], "Asked in MST-1 and End Sem");
  assert.match(scoreRule(subjectExams(exams, physics())), /this subject's 3 papers/);
});

test(`fewer than ${MIN_PAPERS} papers: topics are listed in unit order with their reasons, without a score`, () => {
  const thin: Subject = {
    ...physics(),
    units: [
      unit("physics-u1", "Relativity", [topic("lorentz", "Lorentz Transformation", [question("physics-mst1-q1", "mst1", 5, "Derive the Lorentz transformation equations.")])]),
      unit("physics-u2", "Optics", [
        topic("lasers", "Lasers", [
          question("physics-mst1-q2", "mst1", 10, "Explain the working of a He-Ne laser."),
          question("physics-end-q1", "end", 10, "Explain the working of a He-Ne laser.", [{ id: "physics-mst1-q2", type: "exact" }]),
        ], true),
      ]),
    ],
  };
  assert.equal(canRank(EXAMS, thin), false);
  assert.equal(canRank(EXAMS, physics()), true);
  const listed = rankTopics(EXAMS, thin);
  assert.deepEqual(
    listed.map((t) => [t.topic.id, t.score]),
    [
      ["lorentz", null], // the pack's order, although Lasers was asked twice and came back
      ["lasers", null],
    ],
  );
  assert.deepEqual(listed[1].reasons, ["Asked in MST-1 and End Sem", "Came back from MST-1 in the End Sem, word for word", "20 marks in total"]);
});

test("a paper with no year counts as an exam, and never as coming before or after another", () => {
  const subject = physics();
  const lasers = subject.units[2].topics[0];
  lasers.questions.push({ ...lasers.questions[0], id: "physics-end-undated-q4", exam: "end-undated", repeat_of: [] });
  lasers.questions[0].repeat_of = [{ id: "physics-end-undated-q4", type: "exact" }]; // the pipeline links the dated one to it
  lasers.is_repeat = true; // two End Sems: the later one asked it again, whichever that was
  const exams = [...EXAMS, { id: "end-undated", name: "End Sem", date: null, session: null }];
  const ranked = rankTopics(exams, subject).find((t) => t.topic.id === "lasers");
  assert.deepEqual(ranked?.reasons.slice(0, 2), [
    "Asked in 2 of 4 papers (2025-26, 1 with no year): 2 End Sems",
    "Came back: asked in End Sem, no year and End Sem, word for word",
  ]);
  assert.equal(ranked?.score, 62); // 2 of 4 papers (30) + came back (20) + 10 of 17 marks (11.8): the paper with no year counts
  assert.equal(
    basedOn(subjectExams(exams, subject)),
    "Ranked by how often and how heavily each topic was asked in MST-1, MST-2, End Sem (2025-26) and 1 with no year printed. It is a frequency score from one year of papers, not a guarantee.",
  );
  assert.equal(
    basedOn(EXAMS),
    "Ranked by how often and how heavily each topic was asked in MST-1, MST-2, End Sem (2025-26). It is a frequency score from one year of papers, not a guarantee.",
  );
  assert.match(scoreRule(exams), /20 if it came back in an End Sem,/);
});

test("a paper that prints no date but whose session is known counts as its year, in order", () => {
  const subject = physics();
  const lasers = subject.units[2].topics[0];
  lasers.questions.push({ ...lasers.questions[0], id: "physics-end-2024-25-q4", exam: "end-2024-25", repeat_of: [] });
  lasers.questions[0].repeat_of = [{ id: "physics-end-2024-25-q4", type: "exact" }];
  lasers.is_repeat = true;
  const exams = [...EXAMS, { id: "end-2024-25", name: "End Sem", date: null, session: "2024-25" }];
  const ranked = rankTopics(exams, subject).find((t) => t.topic.id === "lasers");
  assert.deepEqual(ranked?.reasons.slice(0, 2), [
    "Asked in 2 of 4 papers (2 of 2 years): 2 End Sems",
    "Came back from End Sem 2024-25 in End Sem 2025-26, word for word",
  ]);
  assert.doesNotMatch(basedOn(subjectExams(exams, subject)), /no year/);
});

test("papers set in another semester count, and the note says how many", () => {
  const moved = [
    { id: "mst1-2024-25", name: "MST-1", date: "2025-03", session: "2024-25" },
    { id: "end-2024-25", name: "End Sem", date: "2025-05", session: "2024-25" },
    { id: "mst2-2025-26-sem5", name: "MST-2", date: "2025-10", session: "2025-26", set_in_semester: 5 },
    { id: "end-2025-26-sem5", name: "End Sem", date: "2025-12", session: "2025-26", set_in_semester: 5 },
  ];
  assert.equal(
    basedOn(moved),
    "Ranked by how often and how heavily each topic was asked in this subject's 4 papers from 2024-25 to 2025-26, 2 of them set in Semester 5. It is a frequency score from 2 years of papers, not a guarantee.",
  );
  assert.equal(
    basedOn(moved.slice(2)),
    "Ranked by how often and how heavily each topic was asked in MST-2 (Sem 5), End Sem (Sem 5) (2025-26). It is a frequency score from one year of papers, not a guarantee.",
  );
  // One year: the reason names the papers, and a moved one keeps its semester.
  const oneYear = [
    { id: "mst2", name: "MST-2", date: "2026-03", session: "2025-26" },
    { id: "mst2-2025-26-sem5", name: "MST-2", date: "2025-10", session: "2025-26", set_in_semester: 5 },
  ];
  const s = physics();
  const t = s.units[0].topics[0];
  t.questions = [
    { ...t.questions[0], id: "physics-mst2-q9", exam: "mst2", repeat_of: [] },
    { ...t.questions[0], id: "physics-mst2-2025-26-sem5-q9", exam: "mst2-2025-26-sem5", repeat_of: [] },
  ];
  assert.equal(rankTopics(oneYear, s).find((r) => r.topic.id === t.id)?.reasons[0], "Asked in MST-2 (Sem 5) and MST-2");
});

test("the note for too few papers says what the subject has", () => {
  const thin = { ...physics(), units: physics().units.slice(2) }; // Optics: the End Sem only
  assert.equal(
    tooFew(subjectExams(EXAMS, thin), papersInOrder(EXAMS, thin), examLabels(EXAMS)),
    "Only 1 paper of this subject so far (End Sem): too few to say which topics are likely.",
  );
});

test("an exam with a Section A and B paper counts once: MST-1 + End Sem (A, B) is 2 exams, too few to rank", () => {
  const s = logic();
  assert.equal(canRank(EXAMS, s), false);
  const listed = rankTopics(EXAMS, s);
  assert.deepEqual(
    listed.map((t) => [t.topic.id, t.score]),
    [
      ["codes", null],
      ["gates", null],
      ["flipflops", null],
    ],
  );
  // Asked in both section papers of one exam: once, and never "came back".
  const gates = listed.find((t) => t.topic.id === "gates");
  assert.deepEqual(gates?.reasons, ["Asked in End Sem", "10 marks in total", "Its unit was never tested in the mid-sems"]);
  assert.ok(!gates?.reasons.some((r) => r.startsWith("Came back")));
  assert.equal(
    tooFew(subjectExams(EXAMS, s), papersInOrder(EXAMS, s), examLabels(EXAMS)),
    "Only 2 exams of this subject so far, in 3 papers (MST-1, End Sem · Section A, End Sem · Section B): too few to say which topics are likely.",
  );
});

test("with 3 exams, one of them in two section papers, the denominator is 3 and the text says exams", () => {
  const s = logic();
  s.units[2].topics[0].questions.push(question("logic-mst2-q1", "mst2", 5, "Explain the D flip-flop."));
  s.units[2].topics[0].total_marks = 18;
  const own = subjectExams(EXAMS, s);
  assert.equal(own.length, 3);
  assert.equal(canRank(EXAMS, s), true);
  const gates = rankTopics(EXAMS, s).find((t) => t.topic.id === "gates");
  assert.equal(gates?.score, Math.round((60 * 1) / 3 + (20 * 10) / 18)); // 1 of 3 exams, not 2 of 4 papers
  assert.match(scoreRule(own, classSections(s)), /this subject's 3 exams asked it/);
  assert.equal(
    basedOn(own, classSections(s)),
    "Ranked by how often and how heavily each topic was asked in MST-1, MST-2, End Sem (2025-26). The Section A and B papers of one exam count as one exam. It is a frequency score from one year of papers, not a guarantee.",
  );
  // With several years the reason counts exams.
  const exams = [...EXAMS, { id: "end-2024-25", name: "End Sem", date: "2025-01", session: "2024-25" }];
  s.units[1].topics[0].questions.push(question("logic-end-2024-25-q4", "end-2024-25", 10, "Realise XOR with NAND gates."));
  const again = rankTopics(exams, s).find((t) => t.topic.id === "gates");
  assert.equal(again?.reasons[0], "Asked in 2 of 4 exams (2 of 2 years): 2 End Sems");
});

test("a subject without class sections reads as before", () => {
  const own = subjectExams(EXAMS, physics());
  assert.equal(basedOn(own, classSections(physics())), basedOn(own));
  assert.equal(scoreRule(own, classSections(physics())), scoreRule(own));
  assert.match(scoreRule(own), /this subject's 3 papers asked it/);
});

test("the score is described as what it is, never as AI or machine learning", () => {
  const words = [scoreRule(EXAMS), ...rankTopics(EXAMS, physics()).flatMap((t) => t.reasons)].join(" ");
  assert.doesNotMatch(words, /machine learning|\bAI\b|\bML\b|predict/i);
});
