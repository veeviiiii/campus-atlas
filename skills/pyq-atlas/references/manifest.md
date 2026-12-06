# manifest.yaml

Human ground truth for which page is which subject and exam. Put it next to the PDFs.
The model reads each page header too; this file wins, and the run report lists every disagreement.
One manifest holds every year of one course-semester; add older (or newer) papers to the same file.

```yaml
schema_version: "1.0"
college: {id: my-college, name: "My College, My University", city: Pune, lat: 18.52, lng: 73.86}
course: {id: btech-cse, name: "B.Tech CSE", semester: 3}
exams:
  - {id: mst1, name: MST-1, date: "2025-09", session: "2025-26"}
  - {id: mst2, name: MST-2, date: "2025-11", session: "2025-26"}
  - {id: end, name: End Sem, date: "2025-12", session: "2025-26"}
  - {id: mst1-2024-25, name: MST-1, date: "2024-09", session: "2024-25"}   # another year
  - {id: end-2024-25, name: End Sem, date: "2024-12", session: "2024-25"}
subjects:                       # matched by normalized name + aliases, never by course code
  - id: data-structures
    name: Data Structures
    aliases: [DS, Data Structure]
files:
  - file: End_sem.pdf
    exam: end
    pages:
      - {page: 1, subject: data-structures}
      - {page: 2, subject: data-structures, continues_previous: true}   # same paper, 2nd page
      - {page: 3, subject: other-subject, rotation: 180, notes: "photo is upside down"}
      - {page: 4, subject: maths-1, class_section: A}   # the header prints "I Semester (Section-A)"
      - {page: 5, subject: maths-1, class_section: B}   # the same test's Section B paper
      - {page: 6, subject: maths-1, continues_previous: true}   # Section B's 2nd page: takes B
```

Rules:
- Exam ids: `mst1`, `mst2`, `mst3` (a third mid-sem) and `end` for the first year you add; every other year adds its session,
  e.g. `mst1-2024-25`. Never rename the first year's ids: question ids, cached model answers and
  links depend on them. A year with no MST-2 paper simply leaves it out.
- `date` is the year and month (`"2025-10"`), or just the year (`"2025"`) when no paper prints the month,
  or `null` when no paper of that sitting prints a date: `{id: mst2-2023-24, name: MST-2, date: null,
  session: "2023-24"}`. Never guess a date. A paper that prints no year at all is
  `{id: end-undated, name: End Sem, date: null, session: null}` (a second one: `end-undated-2`).
  Exams are ordered by session, then MST-1, MST-2, MST-3, End Sem.
- `session` is the academic session (July to June), e.g. `"2024-25"`. If left out it is worked out from
  `date`, so a year-only or null date needs it. A date that is given must fall in its session (a month
  from July to June; a year alone, one of its two years), and one test and year is one exam: never both
  `mst1` and `mst1-2024-25` for 2024-25.
- A subject the syllabus moved to another semester keeps its older papers with the semester it is in
  now. Such a paper's exam says where it was set: `set_in_semester: 5` in the Semester 4 manifest, with
  the semester in the id (`{id: mst2-2025-26-sem5, name: MST-2, date: "2025-10", session: "2025-26",
  set_in_semester: 5}`), so it never takes the id of this semester's own sitting that year. It needs its
  session, and a semester of the other parity (an odd one in an even semester's manifest, or the reverse):
  within its session it then sorts before this semester's sittings when the other semester is odd (July
  to December), after them when it is even.
- `skip: "why"` on a page leaves it out (no subject on that page): for a page that is read in another
  manifest, such as the moved subject's page in a PDF that also holds this semester's papers.
- File names must be unique: page photos are named after them in `packs/<college>/pages/`, which all
  courses of the college share. Name new files after the course, year and exam, e.g. `btech-cse-sem3_2024-25_end.pdf`.
- Every page of every PDF appears once. `page` starts at 1.
- `rotation` (0/90/180/270, clockwise) is optional; without it the model detects rotation on its own.
  With it, the page is turned that way and the model is not asked (the intake desk writes `rotation: 0`:
  its PDFs are already upright).
- `class_section` (one capital letter, `A` to `Z`) is for a test that has a separate paper per class
  section and prints it ("I Semester (Section-A)", "(Section B)"). Its papers are one sitting, so they
  share one exam id (that is what makes them one sitting; one PDF or two does not matter); put
  `class_section` on the first page of each paper. A `continues_previous` page takes its paper's
  section (writing the same letter again is fine, another letter is an error). Set it only when the paper prints its class section: a "SECTION A" heading
  inside a paper is a part of that paper, not a class section.
- In one exam a subject has either one paper with no `class_section`, or several papers each with its
  own letter. `intake check` and the pipeline refuse two papers with no letter, two with the same
  letter, and a paper with no letter next to a lettered one. A paper photographed twice is still one
  paper: skip the copy with its reason, or mark a page that continues a paper `continues_previous`.
- `notes` are for people and the eval; the pipeline never reads them.
- Use real coordinates for the college (e.g. from OpenStreetMap).

## corrections.yaml (optional, next to the manifest)

A pack is never edited by hand. When a person has compared a question with the photo of its page and
the pack is wrong, the fix goes in `corrections.yaml` in the same folder; like the manifest it is human
ground truth, and the pipeline applies it at the pack stage and lists it in `harness.corrections`.

```yaml
audited_pages: ["btech-cse-sem3_2024-25_end.pdf#p1"]   # pages a second reader compared with the pack
reader: "who checked, and when"
corrections:
  - page: "btech-cse-sem3_2024-25_end.pdf#p1"
    match: "Derive the Lorentz transformation"         # a piece of the question's text as the pack has it
    set: {marks: 10}                                   # any of: text, marks, sub_parts, table_markdown
    why: "the photo prints 10 marks, the pack says 16"
    status: confirmed                                  # "proposed" (the default) is NOT applied
  - {page: "...", match: "...", drop: true, why: "belongs to the paper underneath", status: confirmed}
missed:                                                # printed on the page, absent from the pack
  - {page: "...", text: "...", why: "..."}             # counted, never typed into the pack: re-read the page
```

- A question is found by its page and its text, never by its number. An entry that finds no question,
  or several, is not applied and goes to the pack's `unsure` list (a `drop` may take every copy of a
  line printed twice; a `match` that is one question's whole text means that question).
- Use single quotes around text with LaTeX: YAML then leaves the backslashes alone.
- Corrections are applied after topics and repeats are worked out, so a fix never moves a topic.
- `python -m pipeline.intake check <manifest.yaml>` checks this file too.
