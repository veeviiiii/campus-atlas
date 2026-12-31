# Adding papers yourself

How the maintainer turns uploads from the **Send us your papers** form into pages on the site.
No AI assistant needed. About 20 to 40 minutes per course and semester, most of it filling in one file.

All commands run in a terminal (PowerShell or Git Bash) opened in the repository folder,
`E:\Vedant\Campus Atlas`.

## What you need (already set up on this laptop)

- `.venv` with the pipeline's Python packages, and `.env` with `GEMINI_API_KEY` and `MODEL_ID`.
  On another computer: follow "Run it yourself" in [README.md](README.md) and copy `.env.example` to `.env`.
- Node in `web/` (`npm install` once) to look at the site before publishing.

## The whole flow

| Step | You do | Command |
|---|---|---|
| 1 | Download the uploads and the responses sheet | (Google Forms / Drive) |
| 2 | Remove anything private | (look at every photo) |
| 3 | Make the course folder and manifest | `intake new` |
| 4 | Turn each paper's photos into a PDF | `intake photos` |
| 5 | List the PDFs in the manifest and fill it in | `intake new`, then edit `manifest.yaml` |
| 6 | Check the manifest | `intake check` |
| 7 | Run the pipeline | `pipeline.build_pack` |
| 8 | Read the run report, look at the site locally | `npm run dev` |
| 9 | Publish | `git add`, `git commit`, `git push` |

`intake` never calls the AI model and costs nothing. Only step 7 uses the API (and the desk's
**Read pages**, if you press it).

**Steps 2 to 7 in one page:** the [intake desk](#using-the-desk) does them for a whole folder (mixed
semesters, two papers per photo, sideways pages, names to black out) without editing any file by hand.
The commands in steps 3 to 6 still work for a single paper.

## Using the desk

**Double-click `intake-desk.cmd`** in the repository folder. The desk starts without a console window
and opens http://127.0.0.1:8790 in your browser. For a desktop shortcut, right-click the file and pick
**Send to > Desktop (create shortcut)**. Double-clicking again while it runs opens the same desk.
**Close the desk** (top right) stops it; it also stops by itself half an hour after its page was
closed. It needs the project's `.venv` (see "Run it yourself" in README.md); its messages go to
`data/work/desk/desk.log`. From a terminal it is

```bash
.venv/Scripts/python -m pipeline.desk ["E:/uploads/M.Tech Int AIDS 5 year"]
```

It runs only on this laptop: no sign-in, and nothing leaves it except the pages you ask the model to
read. On the start screen:

- **Drop the PDFs or photos** students sent (or **Choose files**). They are copied into a new folder
  in `data/inbox/` (never committed) and opened. You can also drop a whole **folder** (it keeps its
  subfolders, so "Sem 5/..." still tells the desk the semester) or a **.zip**, such as a Google Drive
  download: the desk unpacks its PDFs and photos and leaves everything else out.
- **Carry on** with a folder you opened before; each card shows how many pages are decided.
- **Open a folder or a PDF already on this laptop.** Every page of every PDF and photo in a folder
  (subfolders too) is a card. A single PDF is worked on alone; its work is saved next to it as
  `<file>.desk-decisions.json`.

The step bar at the top shows what is done and the one thing to do next: **Open**, **Read pages**
(optional), **Check** every page, **Write** the PDFs and manifests, **Run** the pipeline. Click a card, then:

- **Turn** it upright: ↺ / ↻ (or `R`).
- **Split** a photo of two papers: **✂ 2 papers** on its card (top and bottom), or in the editor
  **2 papers: top / bottom** or **2 papers: left / right**, then drag the dashed line. **1 paper** on
  the card undoes it. Each half gets its own fields; **Turn this half** if one half is the other way up.
- **Black out** names, roll numbers and signatures: drag a box on the page. The box is burned into
  the PDF's pixels and the new PDFs keep no hidden text layer from the scanner app, so nothing is left
  under it. The small cards show exactly what will be written.
- **Use**, **Skip** (duplicates, second photos, answer sheets, anything that isn't a question paper) or **Held back**
  (a real paper with no year, no test number or no subject). Held-back pages are listed, with their
  reason, at the top of that semester's manifest until you know more. **Held back** above the pages
  shows only those, each with its reason (the other filters: **To do**, **Use**, **Skip**, **All**).
  Fill in what is missing (the year goes in Session) and the paper becomes **Use** by itself;
  shift-click several to fill a field for all of them.
- **No year printed** (next to Session) is for a paper that prints its year nowhere, not even in the
  file name. It becomes **Use** with no date to fill in: its exam is `end-undated` (`mst1-undated`,
  ...), and the site lists it on the subject page under "Year not printed". A second such paper of the
  same subject and exam goes in `end-undated-2`, since it is another sitting. `N` does the same and
  goes on to the next page (the next held-back one when you are going through those). On a page not
  accepted yet, both take the suggestion's course, semester, subject and exam in the same press, even
  when it suggests holding the paper back for its year; on a held-back paper they fill the empty
  fields its suggestion knows. One still missing its test or subject stays held back for that. The model's suggestion
  already says **No year printed** for a paper whose test and subject it read and that prints no date
  or year at all, with none in its file name either; it is never one of the sure ones. Check the
  picture, and if another paper of the same sitting prints the year, set Session instead (once
  accepted, press **No year printed** again to type one). Every other paper without a year stays held
  back with "no year" among its reasons: **Use N with no year** above the pages does it for every paper
  held back only for "no year", and **Fill N held back** never does.
- **Course, semester, subject, exam, session, date.** Shift-click a range (or **Select all** on a file)
  to set course, semester, exam and session for many pages at once, then the subject page by page.
  **+ New** adds a subject with the other names printed on its papers. The date belongs to the exam:
  set it once, or leave it empty when no paper of that exam prints one: once Session is set (printed
  2023-24, from the file name, or because you know it), the paper goes in with the other papers of
  that test and year (`mst1-2023-24`, `date: null`) and the site shows it under that year. A paper with
  no year at all is No year printed (above).
- **Continues the previous page** (`C`) for a paper's second page: it takes that paper's subject and exam,
  and goes with it. Skip a copy's first page (reason **duplicate**) and its next pages are skipped too;
  while a paper's first page is not decided, its next pages are not either. A continuing page reaches
  past only a page skipped as **second photo** (another photo of a page of the paper before it),
  **answer sheet** or **not a question paper**, whatever else is filled in on it. Write points out each
  skipped page whose next pages are skipped with it, in case it is only a second photo. The suggestions
  say **second photo** for a page that looks the same as the page just before it, or whose questions
  begin the same way (only pages of no paper and other second photos of that page may come between), and
  **duplicate** for any other copy. A page with Continues ticked after a copy is never suggested as sure
  (a copy may be matched wrongly): **Accept all sure pages** leaves it for you to check.
- **Section** (A, B, ...) only for a test that has a separate paper per class section and prints it in
  the header ("I Semester (Section-A)", "(Section B)"). Set it on the first page of each paper; a page
  that continues a paper takes its section. Leave it empty otherwise: a "SECTION A" heading inside a
  paper is a part of that paper, not a class section.

Keys: `←` `→` move, `A` accept the suggestion and go on, `N` no year printed (with the suggestion's
course, subject and exam) and go on, `U` use, `S` skip, `H` held back,
`C` continues, `R` turn, `Del` removes the selected black-out box. Everything is saved as you go to
`desk-decisions.json` in the folder of sources: close the page whenever you like and open the folder
again to carry on.

**Read pages** (model) asks the model to read every page you have not decided yet: which way up it is,
one paper or two, whether it is a question paper at all, what its header prints (exam, subject,
course, semester, date) and how its questions begin. The desk turns that into suggested fields with the pipeline's own matching
(subjects by name and the manifest's aliases, never by course code) and marks the card ✦ with a dashed
border. A paper that prints no date or year at all, with none in its file name either, is suggested
as **No year printed** (see above); one that prints a year the desk cannot read, or whose test or
subject was not read either, is suggested as held back "no year" (likewise "no test number", "no
subject"); a page with no printed header continues the paper before it; a paper that prints no
course takes the course and semester of the page before it.

- **File names count too.** Many papers print no year, but the PDF is called something like
  `M.tech_Sem1_ENDSEMQP_2k24-25.pdf` or `Sem 3 Int1 2k25.pdf`. When the paper does not print the
  semester, the exam or the year, the suggestion takes it from the file name, and its notes say so
  ("year from the file name"). What the paper prints always wins; a file name that disagrees adds a
  note to look at. A file name with only a year (`2k25`) is never sure: check the session it worked out.
- **Two years in a row are the session.** `2023 2024` or `2023 & 2024`, printed on the paper or in
  the file's own name (`Mid Term 2023 2024.pdf`), is taken as the session 2023-24, with a note, and is
  never sure: it most often is the session, not always. Not when one of the years is in a folder's
  name (it may be the batch's), the path says "batch", or the file name has a month too. Two years
  that do not follow each other (`2022 2024`) in the year or the file name give no session: the paper
  is held back for its year.
- **What the desk works out about subjects.** After the pages are read, the model is asked a few
  more questions, in words only (no picture is sent), and each answer is a suggestion with a note
  saying how it was reached:
  - *One subject under two names.* A paper prints "Numerical Methods" and the semester has
    "Numerical Analysis": the model says whether they are one subject. If yes, the paper goes to that
    subject and the other name becomes its alias. Two names that both have a paper in one sitting
    (the same test of the same year) are never one subject, nor are two parts of a series
    ("Mathematics II", "Mathematics III"): those are not even asked. Two papers that print different
    class sections (Section A and Section B of one test) are separate places in a sitting, so their
    names are asked. Other spellings of one name ("Maths-II (IT-201)", "Data structure" / "Data
    Structures") match without the model.
  - *A subject that is not printed.* The model is shown how the paper's questions begin and the
    semester's subjects (each with how some of its own questions begin) and names the one it is for.
    Subjects that already have a paper in that sitting are left out, unless that paper prints another
    class section: a test's Section A paper does not rule out its subject for Section B. The paper is
    no longer held back for "no subject"; whatever else is missing still holds it.
  - *One paper photographed twice* (no model). Two pages whose questions begin the same way are one
    paper: the copy that prints less is suggested **Skip**, so the one that prints the year stays.
    When both print a year and the years differ, both are kept (the questions were set again). When
    they print different class sections, both are kept too, with a note: the Section A and B papers
    of one test may ask much the same.

  A page whose subject was worked out, with nothing else in doubt, goes in with **Accept all sure
  pages** (the dialog says how many), and its note ("subject not printed: worked out from the
  questions") is written into the manifest as a comment. A year is never worked out. Pages read
  before this was added have no question beginnings: **Read again** on a page, or the bar says how
  many subject questions wait and **Read pages** asks them.
- **Fill N held back** (above the pages) is for pages you held back before the desk read file names:
  it fills only the empty fields from each page's suggestion and keeps what you set. A paper with
  nothing missing any more becomes **Use**; the others stay held back with what is still missing as
  the reason (often "no subject": pick it page by page). One page at a time: **Fill in what is
  missing** under its suggestion.

- **Accept all sure pages** (in the bar at the top) takes, in one go, every suggestion with nothing to
  doubt: course, semester, subject, exam and session all matched what is printed (no year-only date,
  no new subject, nothing that disagrees), a page that continues a paper already taken, or a copy
  found by its picture. The rest stay suggested for you to check; look over the small pictures of the
  accepted ones, and change any page afterwards.
- **Accept all N** (next to **Select all** on each file) takes every suggestion waiting in that PDF,
  sure or not; it first says how many are not sure. Handy for a PDF you know well; look over its
  small pictures afterwards.
- **Nothing counts until you accept it.** Look at the picture, then **Accept** (`A` accepts and moves
  on), or set the fields yourself. Shift-click a range and **Accept** to take several at once. A subject
  printed on the paper that the semester does not have yet is added to it when you accept (or **Fill**),
  named as printed without its course code, so the next papers printing that name match it. Printed
  variants of the name join that subject as its other names: case, plural, I or 1, Maths or Mathematics,
  -isation or -ization, a course code ("IT-105A (Fundamentals of Computer)") and an all-capitals short form
  ("DCC" for Data and Computer Communication) do not make a second subject; C++ stays apart from C. Look
  over a semester's subjects in the Subject list: to name one yourself, with its other names, use
  **+ Add "…" as a subject** instead.
- One model call per page (two when a page comes in sideways: it is read again upright), three at a
  time in the background (`DESK_READ_WORKERS` in `.env` sets another number, 1 to 8, when your model's
  rate limit allows it); the page being read pulses. **Stop reading** stops it. Answers are cached in `data/work/cache`, so
  reading again costs nothing. **Read again** on a page reads it as it is now (turned or split as you
  set it). A page the model could not read says why.
- It needs `GEMINI_API_KEY` in `.env` (everything else works without it). It uses `DESK_MODEL_ID` from
  `.env` when set, otherwise `MODEL_ID`. Reading a header is a small job, so a fast model does it well:
  a Gemini Flash id from the AI Studio model list, such as `gemini-3.5-flash` (free tier: 20 requests a
  day), or `gemini-3.1-flash-lite`. When it is busy, or its quota for the day is used up, the desk falls
  back to `FALLBACK_MODEL_ID`. The questions on the site are always copied by `MODEL_ID` when the
  pipeline builds the pack.
- Pages are sent as they are: black out names first if you don't want them sent.

**Copies:** when a folder opens, the desk compares a small picture fingerprint of every page (no model,
no cost) and suggests Skip for a page that is the same scan or photo as an earlier page of the folder,
or as a page already in `data/raw/`, even turned or saved again as JPEG: **second photo** when only
pages of no paper and other second photos of it come between it and the page it copies, **duplicate**
otherwise (see Continues, above). A copy of an answer sheet, or of a page that is not a question paper,
gets that reason. If you skipped the earlier photo, or a part of it, yourself for a reason of your own
(blurred, say), the copy's Skip is not sure: use the copy instead if it is the one to keep. Two different photos of one
paper don't match by picture; once they have a subject and exam, Write warns that the manifest already
has that subject in that exam.

**Opening a folder again is quick:** the fingerprints and a small picture of every page (what the
cards show) are kept in `data/work/desk/` (never committed), by each file's size and time. A changed
file is looked at again; small pictures not made for a month are removed when the desk starts. The
pictures are of the pages as they came, before any black-out: they stay on this laptop like the
sources themselves.

**Write PDFs and manifests** first lists what it will write and anything to fix (a page with no
subject, a date outside its session, a subject the manifest already has in that exam). Then it:

- writes one PDF per course-semester, session and exam, named `<course>-sem<N>_<session>_<exam>.pdf`,
  in `data/raw/<school>/<course>/sem<N>/`. If a PDF of that name exists and the desk did not make it,
  it uses `_2`, `_3` and leaves the old one alone;
- adds them to that semester's `manifest.yaml` (made from the usual template if missing). Lines already
  in the manifest are never changed or moved: new exams, subjects and files go at the end, each page
  with a comment naming the source page it came from. Exam ids follow the usual rule: `mst1`, `end`
  for the manifest's first year and `end-2024-25` for any other (in a new manifest, the newest year
  is the first);
- runs `intake check` on every manifest it touched and shows the result.

Writing again after a change replaces only what the desk wrote before. Edit pages in the desk, not
the desk's own lines in the manifest (the next write would put them back). Two folders (two days
of uploads, say) can write the same semester, even folders with the same name: each keeps its own
lines, its "Held back" note (known by the id after "note" in its first line), its exam ids and its
PDF names, whichever writes last. Each file entry the desk writes carries the same id
(`# made by the intake desk from "papers" (note 1a2b3c4d)`), so once both folders have written with
this desk, neither takes the other's entry or PDF: not when you delete a paper by hand and the other
folder files its own under the freed name, and not when both folders file the same photo (the same PDF
bytes). Leave that comment on the entry's first line (a note after it is fine): an entry without it
goes by the desk's record, as before ids. A PDF the desk wrote that is replaced by hand is drawn again
at the next Write. Do not rename one: renamed by hand, it is no longer the desk's, and the next Write
files its paper again under the old name. An exam or
subject one folder added that the other folder's papers now use stays as it is while they use it:
changing the first folder's pages never moves, re-dates or removes it. Once no other paper uses it,
the first folder asks for one more Write, which updates it or removes it if it has no paper left.
A paper filed by hand in a desk's exam keeps that exam too.

The pipeline reads the manifests and PDFs on disk, never the desk's decisions. So step 4 of the bar
shows a tick only while they are what a Write would leave now. The desk checks when a folder opens,
after a Write, and again when step 5 (**Run**) opens. It asks for another Write (**changed: write
again** or **out of date: write again**, and a warning under **Run the pipeline** with the reason
beside each manifest) after:

- a change on the desk, or with the desk closed (`desk-decisions.json` edited, say);
- a manifest edited by hand, or a PDF the desk wrote deleted or replaced (a copy of the same PDF
  from a backup is fine);
- a Write that stopped midway (a PDF open in a viewer, or `desk-decisions.json` that could not be
  saved, say); the next Write replaces what it left, never adding a paper twice or touching what
  another folder wrote in the meantime.

A change the desk could not save (the bar says **Not saved** and why) is never written: Write says
so until it is undone or fixed. When only problems in the decisions are left (**fix, then write
again**), Write lists them.

A folder last written by a desk older than this check, or older than the ids on file entries, asks for
one more Write, once; so does one whose `desk-decisions.json` came back from an older backup. A desk started
before an update says so: close it (top right) and start it again.

**Run the pipeline** (after writing, or step 5 of the bar, on a manifest the desk wrote) runs step 7,
shows its log as it goes and, at the end, the run report's **Unsure** list. Carry on from step 8.
**Stop** (beside "running") ends a run; every model answer is cached as it arrives, so running again
picks up where it stopped.
Runs go one at a time. **Run the pipeline** pressed during a run puts that manifest in a queue: it
starts when the runs before it have ended (finished or failed), so several semesters can be left to
run one after another, overnight say. Stop also drops the ones waiting.
**Section A and Section B of one sitting** are both kept: set **Section** on the first page of each
paper (in the manifest, `class_section: A` and `class_section: B` on those pages). They share one
exam id, since they are one sitting (the exam id says so, not the PDF: one PDF or two does not
matter); the site shows each as its own paper ("End Sem Jan 2026 · Section B") and Likely topics
counts the sitting once. Set it only when the paper prints its section. One paper photographed twice is still a copy: skip it. A manifest with two papers of one
subject in one exam that do not each have their own section (two with none, two with the same letter,
or one with none next to a lettered one) is not run: their questions could get the same ids. `intake
check` and the run both say which; set the section a paper prints, skip a copy with its reason, or mark
a page that continues a paper `continues_previous`.

## 1. Download the uploads

**Papers uploaded on the site** (once `/upload/` is set up, see [supabase/README.md](supabase/README.md)):

```bash
.venv/Scripts/python -m pipeline.fetch_uploads fetch
```

It downloads every upload waiting to be checked into `data/inbox/uploads-<date>/`, one folder per
paper, named so that the desk reads its course, semester, exam and year from the path, and prints the
uploader's note. Open that folder in the desk and carry on from step 2. When a paper prints no year or
test number, ask its uploader instead of holding it back for good:
`fetch_uploads mark <id> held --ask "Which year was this?"`; their answer comes with the next `fetch`.

**Papers sent through the Google Form:**

- **Responses:** Google Forms, open the form, **Responses**, then **Link to Sheets** (or **View in
  Sheets**). Each row says the course, semester, exam, month and year, and subjects of one upload,
  with links to its photos.
- **Photos:** in Google Drive, the form's upload folder is named after the form and ends in
  `(File responses)`. Right-click it, **Download**, and unzip it somewhere outside the repository,
  for example `E:\uploads\`.

## 2. Remove anything private

Every page you publish is shown on the site as a photo. Before going on, open each photo and:

- delete answer sheets, mark lists and anything that isn't a question paper;
- crop or cover names, roll numbers and signatures;
- delete duplicates and blurry shots.

(In the desk: **Skip** and the black-out boxes.)

## 3. Make the course folder and manifest

Each course and semester has one folder and one `manifest.yaml`. The manifest is the human ground
truth: which page is which subject and exam. The pipeline reads every page header too, but the
manifest wins.

```bash
.venv/Scripts/python -m pipeline.intake new --course bca --semester 1
```

- `--course` is a course id from [catalog/davv.json](catalog/davv.json): for example `bca`, `bcom`,
  `mba-tourism-dual`, `ballb-hons`, `mtech-aids-dual`. A wrong id prints the full list.
- It creates `data/raw/<school>/<course>/sem<N>/manifest.yaml` with the college and course already
  filled in, and prints the folder.

## 4. Turn photos into PDFs

Put the photos of **one paper** (or one exam's papers) in a folder, in page order. Rename them
`01.jpg`, `02.jpg`, ... if the order is wrong. Then:

```bash
.venv/Scripts/python -m pipeline.intake photos E:/uploads/bca-mst1 data/raw/davv-scsit/bca/sem1/bca-sem1_2025-26_mst1.pdf
```

- It prints which photo became which page, and turns photos upright using the rotation the phone saved.
- **Name every PDF** `<course>-sem<N>_<session>_<exam>.pdf`. All courses of a school share one folder of
  page photos on the site, so two PDFs must never have the same name (`check` warns you).
- Got PDFs already (scanned)? Copy them into the folder and rename them the same way.

## 5. Fill in the manifest

Run `new` again. It adds every PDF in the folder to the manifest, with one line per page:

```bash
.venv/Scripts/python -m pipeline.intake new --course bca --semester 1
```

Then open `manifest.yaml` and replace every `TODO`:

- **exams:** keep one line per exam you have papers for and delete the rest. `date` is the year and
  month it was held (`"2025-10"`), or just the year (`"2025"`) when no paper prints the month, or
  `null` when no paper prints a date; `session` the academic year (`"2025-26"`), needed when the
  date is null or only a year. A date must fall in its session, and each test of a year has one
  line: all its papers go in that exam. A third mid-sem is `mst3` (name `MST-3`).
- **subjects:** one entry per subject. `id` is short and lowercase with hyphens (`data-structures`).
  `aliases` are other names printed on the papers for the same subject (`[DS, Data Structure]`).
  Use the subject names from the responses sheet and the paper headers.
- **files:** for each PDF, its `exam` id, and each page's `subject` id.
  - A paper's second page: `{page: 2, subject: data-structures, continues_previous: true}`.
  - A test with a separate paper per class section, printed in the header ("Section-A", "Section B"):
    `class_section: A` on the first page of the Section A paper and `class_section: B` on the first page
    of Section B's, in the same exam. Only when the paper prints it.
  - An upside-down photo: add `rotation: 180` (the model also detects this itself).

The format, with examples: [skills/pyq-atlas/references/manifest.md](skills/pyq-atlas/references/manifest.md).

## 6. Check the manifest

```bash
.venv/Scripts/python -m pipeline.intake check data/raw/davv-scsit/bca/sem1/manifest.yaml
```

It lists every problem: TODOs left, pages missing or listed twice, a subject or exam id that does not
exist, a PDF name another course already uses. Fix and run it again until it says **ready**. It then
prints the next command.

## 7. Run the pipeline

```bash
.venv/Scripts/python -m pipeline.build_pack --manifest data/raw/davv-scsit/bca/sem1/manifest.yaml --all
```

- It renders every page, reads the header, extracts the questions, drops bits of other papers caught
  in the photo, groups the questions into units and topics, finds repeats and writes:
  - the pack: `packs/<school>/<course>-sem<N>.json`
  - the page photos: `packs/<school>/pages/*.jpg`
  - the run report: `runs/<date-time>/report.md`
- **API use:** about 4 model answers per page (the questions are read and grouped by `MODEL_ID`,
  Gemini 3.1 Flash-Lite; the quick checks of a page's header and of bleed-through go to `LIGHT_MODEL_ID`,
  set to the same model; pages the intake desk made are already upright, so nobody asks which way they face),
  plus the tries that fail when the API is busy, on the Gemini API key in `.env` (free while billing is off
  on its Google project). A per-minute limit is waited out; once a model's free quota for the day is used
  up (about 500 requests a day each), the log says so and `FALLBACK_MODEL_ID` (Gemini 3.5 Flash-Lite, its
  own quota) takes its calls until the quota comes back at midnight Pacific time. With a backup
  set in `.env` (`BACKUP_*`, see `.env.example`: Gemma 4 26B on Cloudflare Workers AI's free plan), a call
  both Gemini API models refuse goes there instead. If every model is used up, run the same command again
  later: every answer already received is saved in `data/work/cache`, so only the missing ones are asked
  again.
- **Every page is read twice** (with `SECOND_READER_ID` set, as in `.env.example`): by Gemini 3.1
  Flash-Lite and again by 3.5 Flash-Lite. Where the two readings differ, Gemma 4 26B on Cloudflare (the
  free backup, `TIEBREAKER_ID=backup`) reads the page a third time, and a question two of the three
  readings give word for word is taken. Where all three differ, Gemini 3.5 Flash reads the page and its
  reading is used. Flash allows only 20 requests a day, and Google counts a try that fails with
  "high demand" too, so it gets one try per page in a run; once they are used up, the questions still
  open are listed under **Unsure** (step `second-read`, with both readings) and left out of the pack.
  Run the same command the next day: everything else comes from the cache, and only those pages go to
  Flash. The run report's **Second reading** section says how many pages agreed, were decided by the
  vote, were settled by Flash, or still wait.
- **Papers already checked by hand** (the published M.Tech AI&DS semesters) name their models in their
  manifest (`models:` with `MODEL_ID`, `FALLBACK_MODEL_ID`, `LIGHT_MODEL_ID`): they were read by Gemma 4,
  and built again they keep the cached answers the checks were made on. Leave that block out of a new
  manifest.
- Re-running after fixing the manifest is cheap for the same reason.
- **What to run next:** `.venv/Scripts/python -m pipeline.todo` lists every semester as new, changed since
  its last run, waiting for Flash, done, or one you have to fix first, and names the one to run. It makes no
  model calls.

## 8. Check the result

**The run report** (`runs/<newest>/report.md`):

- **AI vs manifest disagreements:** the model read a header differently from your manifest. Usually a
  printed misprint (the manifest is right). If the model is right, fix the manifest and run again.
- **Dropped as bleed-through:** text from another paper under the photo. Glance at it.
- **Unsure:** questions the harness could not verify; they are not on the site. A clearer photo helps.

**The site, locally:**

```bash
cd web
npm run dev
```

Open http://localhost:3000, find the course, open the semester and a few subjects. Compare a few
questions with **Original page**. Stop the server with Ctrl+C.

## 9. Publish

```bash
git add data/raw/davv-scsit/bca/sem1/manifest.yaml packs/davv-scsit
git commit -m "Add BCA semester 1 papers (2025-26)"
git push
```

Vercel rebuilds the site in about a minute. The course card on the home page now says
"Sem 1 papers", and the semester tile links to the subjects.

For papers that came through the site, tell their uploaders (it also deletes their photos from the
upload bucket; `fetch_uploads list` shows the ids):

```bash
.venv/Scripts/python -m pipeline.fetch_uploads mark <id> published --pack davv-scsit/bca-sem1
.venv/Scripts/python -m pipeline.fetch_uploads mark <id> rejected --why "an answer sheet, not a question paper"
```

The PDFs stay on this laptop (`data/raw/**/*.pdf` is gitignored; the page photos in `packs/` are the
public copy). Keep a backup of them, for example in Drive.

## Adding another year to a course that is already on the site

Same folder, same manifest. One pack holds every year:

1. Name the new PDFs with their session (`..._2024-25_end.pdf`) and put them in the folder.
2. Run `intake new` again: it appends the new PDFs and leaves the rest alone.
3. Add their exams with the session in the id. Never rename the first year's ids (`mst1`, `mst2`, `end`):
   ```yaml
   - {id: mst1-2024-25, name: MST-1, date: "2024-10", session: "2024-25"}
   - {id: end-2024-25, name: End Sem, date: "2025-01", session: "2024-25"}
   ```
   One whose papers print no date, with the session known: `{id: mst2-2023-24, name: MST-2, date: null,
   session: "2023-24"}`. A paper that prints no year at all goes in `{id: end-undated, name: End Sem, date: null, session: null}`
   (a second one of the same subject in `end-undated-2`). Never guess its year.
4. `intake check`, then the same `build_pack` command. Papers already done come from the cache; the
   new ones, and the topic grouping across all years, call the model. Topic names may change a little.

The subject page then shows year chips (All years, 2025-26, 2024-25), and Likely topics counts every year.

## A subject the syllabus moved to another semester

A subject goes where the current syllabus has it, with all its papers. Python Programming was a
Semester 5 subject in 2025-26 and is Semester 4 now, so its 2025-26 papers are in the Semester 4 pack:

1. Copy those pages into PDFs of their own in the new semester's folder (for example with PyMuPDF's
   `insert_pdf`, which copies a page without re-encoding it), named with both semesters:
   `mtech-aids-dual-sem4_2025-26-sem5_end.pdf`.
2. In the new semester's manifest add the exams with `set_in_semester` and the old semester in the id:
   ```yaml
   - {id: end-2025-26-sem5, name: End Sem, date: "2025-12", session: "2025-26", set_in_semester: 5}
   ```
   The subject keeps one id in both semesters (`python-programming`). Only a move between an odd and
   an even semester is supported (`intake check` refuses Semester 5 papers in a Semester 3 manifest):
   their sittings fall in different halves of the year, which is how the pack orders them.
3. In the old semester's manifest mark those pages `{page: 3, skip: "Python Programming: in the Semester 4
   manifest"}` and remove the subject. In `corrections.yaml`, move the pages' `audited_pages` and any
   `corrections` or `missed` entries on them to the new folder, with the new page refs
   (`..._2025-26_end.pdf#p3` becomes `..._2025-26-sem5_end.pdf#p1`).
4. Delete the old page photos, `packs/<college>/pages/<old file>_p<N>.jpg` (`git rm`): a build never
   deletes a photo, and only the new names are linked from now on.
5. `intake check` both, then build both packs. The questions come from the cache; the topic grouping
   and the repeat check call the model again. Add a redirect for the old subject address in
   `web/vercel.json` (`npm test` checks that it leads to a subject page).

The site labels those papers "MST-2 (Sem 5)" and says they were set when the syllabus had the subject in
that semester.

## A course that is not on the list

The 30 courses come from DAVV's CUET (UG) brochure. For another programme (for example a
postgraduate course), add it to [catalog/davv.json](catalog/davv.json): `id`, `name`, `school`,
`college` (the school's id, e.g. `davv-iips`), `field`, `years`. Add it to the Google Form's
Course list too. Without a catalogue entry the pack still works and shows under "Other".

## When something goes wrong

| Message | What to do |
|---|---|
| `MODEL_ID is not set` / `GEMINI_API_KEY` | `.env` is missing or empty: copy `.env.example` to `.env` and fill it in. |
| `429`, `RESOURCE_EXHAUSTED`, `503` | API limit or overload. The pipeline retries; if it gives up, run the same command later. When `MODEL_ID` keeps answering 503, the log says `keeps failing: asking <FALLBACK_MODEL_ID> first for the next 2 min` (longer if it keeps failing): the run goes on with the fallback and asks `MODEL_ID` again after that. If both keep answering 503 for days, set the free backup in `.env` (`BACKUP_*`, see `.env.example`): the calls both refuse go to Gemma 4 on Cloudflare. |
| `free allowance for today is used up; not asked again before 05:30` | The backup's free daily allowance is spent. The run goes on with the two Gemini models; run again after that time for the calls that still failed. |
| `exam id ...: use mst1 / mst2 / mst3 / end ...` | An exam id does not match its session; see step 5. |
| A question's text or marks are wrong on the site | Do not edit the pack by hand (the next run overwrites it). Add the fix to `corrections.yaml` next to the manifest with `status: confirmed` ([format](skills/pyq-atlas/references/manifest.md)), then run `build_pack ... --stage pack`. If the photo itself is unreadable: retake it, replace the PDF, run again. |
| A page is upside down on the site | Add `rotation: 180` to that page in the manifest and run again. |
| `ModuleNotFoundError` | The command did not use the project's Python: start it with `.venv/Scripts/python`. |

## Rules

- Publish only question papers. No names, roll numbers or answer sheets.
- Never type questions, topics or numbers into a pack by hand. Everything on the site comes from the pipeline.
- Likely topics is a frequency score, not machine learning. Keep it described that way.
