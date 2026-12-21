# College pack schema (`packs/<college>/<course>-sem<N>.json`)

One pack holds every year of one course-semester.

```jsonc
{
  "schema_version": "1.5",
  "college": {"id": "davv-sdsf", "name": "...", "city": "Indore", "lat": 22.69, "lng": 75.87},
  "course": {"id": "mtech-aids-dual", "name": "...", "semester": 1},
  "sources": {
    "exams": [                     // every exam of every year; kinds mst1 / mst2 / mst3 / end
      {"id": "mst1", "name": "MST-1", "date": "2025-10", "session": "2025-26"},
      {"id": "mst3-2024-25", "name": "MST-3", "date": "2024", "session": "2024-25"},  // no paper printed the month
      {"id": "end-2024-25", "name": "End Sem", "date": "2025-01", "session": "2024-25"},
      {"id": "mst2-2023-24", "name": "MST-2", "date": null, "session": "2023-24"},  // no paper printed a date
      {"id": "end-undated", "name": "End Sem", "date": null, "session": null}, ...],  // the paper prints no year
    "syllabus": {"batch": "2024-29", "note": "old syllabus, used as a hint only"},  // or null
    "units_from": "..."            // how units were formed when there is no syllabus
  },
  "subjects": [{
    "id": "physics-1", "name": "Physics-I", "aliases": ["Physics"], "codes_seen": ["DS6A-103"],
    "units": [{
      "id": "physics-1-u1", "name": "Oscillations and Waves",
      "from_syllabus": false,       // true when the unit name came from the syllabus
      "blind_spot": false,          // asked in an End Sem, never in a mid-sem (any year)
      "topics": [{
        "id": "physics-1-u1-t1", "name": "Damped oscillation",
        "exams_count": 2,           // distinct exams (sittings, not papers) that asked this topic, all years
        "is_repeat": true,          // an End Sem asked it after an earlier paper (that year's mid-sems or any earlier year)
        "total_marks": 25,          // each printed question counted once; each exam once, at its heavier section paper
        "questions": [{
          "id": "physics-1-end-q8", "exam": "end",
          "text": "... LaTeX inside $...$ ...", "marks": 10,
          "has_table": false, "table_markdown": null, "sub_parts": [], "is_or_choice": false,
          "page_ref": "End_sem_pyq_sem1.pdf#p5",
          "repeat_of": [{"id": "physics-1-mst2-q1", "type": "exact", "similarity": 0.998}],
          "confidence": 0.9,
          "corrected": true,        // only when a human correction changed it (corrections.yaml)
          "class_section": "A"      // only on a paper of a sitting split by class section (schema 1.5)
        }],
        "quiz": [{"q": "...", "options": ["a", "b", "c", "d"], "answer": 1, "why": "..."}]
      }],
      "fog_topics": ["..."]         // syllabus topics never asked (only with a syllabus)
    }],
    "off_syllabus": []              // questions that fit no syllabus unit
  }],
  "unsure": [{"subject": "...", "page_ref": "...", "step": "...", "error": "...", "raw": "..."}],
  "stats": {"papers": 21, "questions": 0, "repeats": 0, "dropped_bleed_through": 0},
  "harness": {"model": "...", "fallback_model": "...", "light_model": "...", "embedding_model": "...",
              "backup_model": "...",          // only when BACKUP_MODEL_ID was set: asked when both Gemini models refused
              "second_reading": {             // only when pages were read twice (SECOND_READER_ID)
                "readers": ["..."], "tiebreaker": ["..."], "arbiter": ["..."], "pages": 0, "agreed": 0,
                "voted": 0,                   // pages the third reading decided: two of three gave each open question the same
                "settled": 0,                 // pages the arbiter read
                "unsettled": 0,               // their questions are in unsure (step "second-read") until a later run settles them
                "read_once": 0,               // no second reader could be asked
                "questions_voted": 0,         // questions taken because two of three readings gave them the same
                "marks_from_one_reader": 0},  // texts matched; only one reading gave the marks
              "dropped_bleed_through": [...], "manifest_disagreements": [...], "repeat_judgements": [...],
              // only with a corrections.yaml next to the manifest (see manifest.md):
              "corrections": [{"id": "...", "subject": "...", "page_ref": "...", "fields": ["marks"], "drop": false, "why": "..."}],
              "reading_audit": {"reader": "...", "pages": 40, "questions_checked": 370, "corrected": 9,
                                "dropped": 1, "missed": 0, "proposed": 0}}
}
```

- Exam ids: `mst1` / `mst2` / `end` for the first year added, `<kind>-<session>` (e.g. `mst1-2024-25`)
  for every other year, so question ids (`<subject>-<exam>-q<N>`) never change when a year is added.
  `session` is the academic session (July to June). Packs from before 1.1 have no `session`; derive it from `date`.
- A paper that prints no year (schema 1.2): exam `<kind>-undated`, `date` and `session` null. A second
  such paper of the same subject and kind is another sitting: `<kind>-undated-2`, and so on. These
  exams have no place in time. They sort first only so that repeat links have a direction, and
  `is_repeat` counts them only where order cannot matter (two End Sems are two sittings). The site
  lists them under "Year not printed".
- A paper that prints no date but whose session is known (schema 1.4): `date` null, `session` set, an
  ordinary id (`mst2-2023-24`). It is placed by its session and kind like a year-only date. Only
  `session: null` (a `<kind>-undated` id) means no year printed: readers test the session, not the date.
- A paper set in another semester (schema 1.3): its exam has `set_in_semester` (e.g. 5 in a Semester 4
  pack, when the syllabus moved the subject) and an id ending in `-sem<N>` (`mst2-2025-26-sem5`). Absent
  for the semester's own papers. In its session it sorts before the pack's own sittings when that
  semester is odd, after them when it is even (the manifest check only accepts a semester of the other
  parity than the pack's). The site names it "MST-2 (Sem 5)".
- A sitting split by class section (schema 1.5): the test has a separate paper per class section and
  each prints its section ("I Semester (Section-A)"). The papers share the sitting's one exam (in
  `sources.exams`, unchanged), and their questions carry `class_section` (`"A"`, `"B"`, ...). The key
  is absent on every other question, never null. Ids: `<subject>-<exam>-q<N>` for Section A, as with
  no section, so they do not move when a Section B paper is added later; `<subject>-<exam>-<letter>-q<N>`
  for the other sections (`digital-electronics-end-b-q3`). N starts at 1 on each paper. Within an
  exam, Section A comes before Section B. Scores count exams (sittings), not papers: `exams_count`
  counts the exam once, `repeat_of` never links two questions of one exam, and `total_marks` sums each
  section paper (each printed question once), keeps the larger per exam and adds over exams. The site
  shows each section's paper on its own, with "Section B" in its title.
- `repeat_of` always points back in time (a later question links to an earlier one, possibly from an earlier year).
- `repeat_of.type`: `exact` | `near` | `same-topic`.
- `confidence`: 0.9 for a validated extraction, minus 0.1 if it sat at the page edge and needed the
  visual check, minus 0.1 if the first extraction failed validation.
- `harness.reading_audit`: what a second reader's check of the questions against the page photos came
  to, counted from `corrections.yaml` and the pack. `proposed` is the number of fixes still waiting for
  a person to confirm; the site shows the audit only when it is 0.
- The website reads only this file (plus `pages/*.jpg`); it never calls a model.
