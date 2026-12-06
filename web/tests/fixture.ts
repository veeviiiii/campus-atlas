// A small made-up subject for the tests: three units, one question that came back word for word, one
// unit only the End Sem asked about, one question printed without marks. Never shown on the site.

import type { Exam } from "../src/lib/papers";
import type { Pack, PackEntry, Question, RepeatLink, Subject, Topic, Unit } from "../src/lib/types";

export const EXAMS: Exam[] = [
  { id: "end", name: "End Sem", date: "2026-01", session: "2025-26" },
  { id: "mst1", name: "MST-1", date: "2025-10", session: "2025-26" },
  { id: "mst2", name: "MST-2", date: "2025-12", session: "2025-26" },
];

export function question(id: string, exam: string, marks: number | null, text: string, repeat_of: RepeatLink[] = []): Question {
  return { id, exam, text, marks, has_table: false, page_ref: `paper_${exam}.pdf#p1`, repeat_of };
}

export function topic(id: string, name: string, questions: Question[], is_repeat = false): Topic {
  return {
    id,
    name,
    exams_count: new Set(questions.map((q) => q.exam)).size,
    is_repeat,
    total_marks: questions.reduce((n, q) => n + (q.marks ?? 0), 0),
    questions,
    quiz: [],
  };
}

export function unit(id: string, name: string, topics: Topic[], blind_spot = false): Unit {
  return { id, name, from_syllabus: false, blind_spot, topics, fog_topics: [] };
}

export function physics(): Subject {
  return {
    id: "physics",
    name: "Physics",
    aliases: ["Applied Physics"],
    codes_seen: [],
    off_syllabus: [],
    units: [
      unit(
        "physics-u1",
        "Relativity",
        [
          topic(
            "lorentz",
            "Lorentz Transformation",
            [
              question("physics-mst1-q1", "mst1", 5, "Derive the Lorentz transformation equations."),
              question("physics-end-q1", "end", 12, "Derive the Lorentz transformation equations.", [{ id: "physics-mst1-q1", type: "exact" }]),
            ],
            true,
          ),
        ],
      ),
      unit("physics-u2", "Oscillations", [
        topic("damped", "Damped Oscillations", [
          question("physics-mst2-q2", "mst2", 5, "Explain damped oscillations with an example."),
          question("physics-end-q10", "end", null, "Write a short note on resonance."),
        ]),
      ]),
      unit("physics-u3", "Optics", [topic("lasers", "Lasers", [question("physics-end-q3", "end", 10, "Explain the working of a He-Ne laser.")])], true),
    ],
  };
}

/** A question on one class section's paper (schema 1.5): "B" ids carry "-b-" before the number. */
export function inSection(q: Question, section: string, page: string): Question {
  return { ...q, class_section: section, page_ref: page };
}

/**
 * A subject at a college that sets one paper per class section: an MST-1 paper, then an End Sem with a
 * Section A and a Section B paper (one exam, "end"). The topics carry what the pipeline would write:
 * exams_count counts exams, total_marks counts each exam once at its heavier section paper, and a topic
 * asked only in the two End Sem papers is not a repeat (no link between papers of one exam).
 *
 *   MST-1:           q1 Binary Codes 5, q2 Flip-Flops 5
 *   End Sem, Sec A:  q1 Logic Gates 10, q2 Binary Codes 10
 *   End Sem, Sec B:  q1 Binary Codes 10 (near MST-1 q1), q2 Logic Gates 10, q3 Flip-Flops 8
 */
export function logic(): Subject {
  const a = (q: Question) => inSection(q, "A", "paper_end.pdf#p1");
  const b = (q: Question) => inSection(q, "B", "paper_end.pdf#p2");
  const codes = topic(
    "codes",
    "Binary Codes",
    [
      question("logic-mst1-q1", "mst1", 5, "Convert 45 to Gray code."),
      a(question("logic-end-q2", "end", 10, "Explain the Gray code with an example.")),
      b(question("logic-end-b-q1", "end", 10, "Explain the Gray code and where it is used.", [{ id: "logic-mst1-q1", type: "near" }])),
    ],
    true,
  );
  codes.total_marks = 15; // 5 + the heavier End Sem paper's 10
  const gates = topic("gates", "Logic Gates", [
    a(question("logic-end-q1", "end", 10, "Realise XOR with NAND gates only.")),
    b(question("logic-end-b-q2", "end", 10, "Realise an XOR gate using only NAND gates.")),
  ]);
  gates.total_marks = 10;
  const flipflops = topic(
    "flipflops",
    "Flip-Flops",
    [question("logic-mst1-q2", "mst1", 5, "Explain the SR flip-flop."), b(question("logic-end-b-q3", "end", 8, "Explain the JK flip-flop."))],
    true,
  );
  return {
    id: "logic",
    name: "Digital Logic",
    aliases: [],
    codes_seen: [],
    off_syllabus: [],
    units: [
      unit("logic-u1", "Number Systems", [codes]),
      unit("logic-u2", "Gates", [gates], true),
      unit("logic-u3", "Sequential Circuits", [flipflops]),
    ],
  };
}

export function pack(subjects: Subject[] = [physics()]): Pack {
  return {
    schema_version: "1.1",
    college: { id: "test-college", name: "Test College", city: "Indore", lat: 0, lng: 0 },
    course: { id: "test-course", name: "Test Course", semester: 1 },
    sources: { exams: EXAMS, syllabus: null },
    subjects,
    unsure: [],
    stats: { papers: 3, questions: 5, repeats: 1, dropped_bleed_through: 0 },
  };
}

export function entry(): PackEntry {
  return { key: "test-college/test-course-sem1", pack: pack() };
}
