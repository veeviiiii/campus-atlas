# CAMPUS ATLAS — PRODUCT BRIEF (AGENTS.md)

Same brief for every coding agent: CLAUDE.md (Claude Code) mirrors this file. Change both together.

## 1. What we are building (one line)
Every past paper and the best notes for our university (DAVV, Indore), organised by subject, with
the topics most likely to come next. Mainly for freshers, useful to every year.

History: this started as a Hacktoberfest 2026 hackathon entry (3D planet, quizzes, fog of war,
"Exam tomorrow" arcs). It did not win, mostly because it did too many things to explain in one
sentence. We are now turning it into a simple, useful product. When in doubt, cut, don't add.

## 2. The product: three things, nothing else
1. **Past papers (PYQs).** Browse department -> course -> semester -> subject. Every paper shows its
   exam (MST-1, MST-2, MST-3, End Sem), month and year, the questions as text (LaTeX for maths, tables as
   markdown) and a link to the original photo of each page.
2. **Likely topics.** Per subject, topics ranked by a transparent score, each with its reasons
   ("asked in 2 of 3 exams", "came back from MST-2 in the End Sem, word for word", "12 marks").
   Honesty rule: with fewer than 3 years of papers this is a frequency score, NOT machine learning,
   and the UI must say what it is based on. It counts only the subject's own papers (not every exam
   of the semester); a subject with fewer than 3 exams (a sitting's Section A and B papers count as one) lists its topics with no score and no ranking. A learned model only once there are 3+ years, and only
   with a backtest (predict last year's End Sem from earlier years, publish the hit rate).
3. **Notes exchange (phase 3, not built yet).** Upload notes or request them, tagged by subject and
   topic. Topics are shared across departments, so a request reaches students in other departments
   who study the same subject. Requests + uploads + a "helpful" count. No chat, no feed, no DMs.

Small extras that come free from the data: marks by unit per subject (done: a tab on the subject
page), search across all questions (done: /search/); later, "same subject in other departments" links
(needs a second department's papers).

CUT (do not bring back without asking): quizzes (incl. the Mentee quiz builder), "mark as studied" /
fog / progress, "Exam tomorrow" routes and arcs, the Constellation view, the study-space tabs, the
made-up demo dataset, the language picker (its Hindi was an unreviewed partial AI translation),
study sessions, the Earth globe, the 3D globe ("Map" tab). The planet look survives as the home-page
hero and as small spinning planets on the subject cards: decoration on a link, never a separate way
to navigate.

## 3. Build order
1. Simplify: remove the cut features; course page (subject cards with mini planets) and subject page
   (Papers, Likely topics). Static site. Done.
2. More papers: one pack holds every year of a course-semester (done: exam ids mst1/mst2/mst3/end for the
   first year added, <kind>-<session> such as mst1-2024-25 for every other year; year chips on the
   Papers tab; a date is just the year when no paper prints the month, and null when no paper prints a
   date but the session is known (printed, in the file name, or known to the maintainer): it goes in
   <kind>-<session> with the other papers of that test and year; a paper that prints no year
   goes in <kind>-undated (end-undated-2 for a second one of the same subject), date and session
   null, shown under "Year not printed" and never placed before or after another paper; a subject
   the syllabus moved keeps all its papers in the semester it is in now, the older ones with
   set_in_semester and ids like end-2025-26-sem5, shown as "End Sem (Sem 5)"; a sitting split by
   class section keeps each section's paper in its one exam, class_section on the page, shown as
   "End Sem · Section B"); collect older papers from seniors. <- current
3. Community: sign-in, PYQ uploads into a review queue (an admin approves, then the pipeline runs),
   notes exchange. Papers come in on /upload/ (piece A, below) or through a Google Form owned by the maintainer (link in
   web/src/lib/site.ts, shown on /send/); the maintainer runs the pipeline on the uploads
   (ADDING-PAPERS.md; pipeline/intake.py makes PDFs from photos and writes and checks the manifest;
   the intake desk, pipeline/desk, sorts a pile page by page and suggests each page's fields. Its
   judge.py works out, as suggestions with a note saying how: a subject printed under another name
   (model, words only; never two names with a paper in one sitting, where a test's Section A and B
   papers are separate places), a subject that is not printed (model, from how the questions begin),
   and one paper photographed twice (no model; never two papers that print different class sections).
   A year is never worked out). Stack: Supabase (Postgres + Storage + Auth, free plan) with the Next.js site on Vercel.
   Piece A is live (24 Nov 2026): Google sign-in and the upload form on /upload/, "My uploads",
   the database rules (supabase/migrations/0001_uploads.sql; 0002_keep_alive.sql plus a daily GitHub
   Action keep the free project from being paused) and pipeline/fetch_uploads.py, which
   brings waiting uploads to data/inbox/ for the intake desk (the desk is the review queue; there is
   no admin page). Two Supabase projects (live and test); `npm run test:access` passes on the test
   one (17 of 17), and one test upload went the whole way: sent, fetched, marked rejected, photos deleted.
   Still to build: the notes exchange, which
   first needs topic ids that do not move when a subject is regrouped.
4. Backtested prediction once there are 3+ years.
Ask before starting a new phase. Ask before adding a backend, auth or any paid service.

## 4. Data we have
Path: data/raw/davv-sdsf/mtech-aids-dual/sem<N>/ — PDFs of phone photos plus one manifest.yaml per
semester (page -> subject/exam, human ground truth). Sem 1: 2025-26 (MST-1 Oct 2025, MST-2 Dec 2025,
End Sem Jan 2026, 7 subjects) and 2022-23 (MST-1/2/3, End Sem). Sem 2: one Physics-II test. Sem 4:
2024-25, 2023-24, one 2022-23 End Sem, and the 2025-26 Python Programming MST-2 and End Sem, set in
Sem 5 when batch 2023-28 took Python there (the current syllabus has it in Sem 4; their pages are
skipped in the Sem 5 manifest).
Sem 5: 2025-26 and 2024-25. Sem 7: 2025-26 mid-sems. Each
manifest notes the papers still held back because they print no test number or subject (or no
year, from before papers with no year could go in as <kind>-undated).
The PDFs stay local (gitignored); every page is public as a photo in packs/<college>/pages/.
Handwritten names and roll numbers are blacked out before the PDFs are made. No syllabus was used: units and topics are grouped bottom-up from the questions.
Known data problems the pipeline handles (keep it that way): unreliable course codes (match subjects
by name + alias table), name variants, bleed-through fragments of other papers (drop and log),
an upside-down page, handwritten ticks/renumbering (match by text, never by question number),
"Semester-III" misprint (manifest wins).
Old syllabus rule (if a syllabus is ever added): use it only as a hint for naming units, never present
it as current, label it "old syllabus".

## 5. Architecture
A. pipeline/ (Python 3.11, .venv): the PYQ Trust Harness. Raw PDFs + manifest -> one pack JSON.
   render (PyMuPDF) -> orient -> header (manifest overrides, disagreements logged) -> extract (strict
   JSON) -> validate (pydantic, retry once, else unsure list) -> bleed-through check -> group units and
   topics -> repeats (open embedding model all-MiniLM-L6-v2 + model judge) -> scoring -> pack + run
   report. Model: Gemini 3.1 Flash-Lite via the Gemini API's free tier, Gemini 3.5 Flash-Lite behind it
   (chosen 20 Dec 2026: on 131 hand-checked questions they read as accurately as any model whose free
   quota allows a semester a day, about 500 requests a day each; 3.5 Flash made no mistake but allows 20 a
   day, and the free Gemma 4 models answered 503 for days), or any OpenAI-compatible endpoint (e.g.
   Ollama) — switch in .env. Second reading (pipeline/second_read.py, SECOND_READER_ID, TIEBREAKER_ID and
   ARBITER_MODEL_ID in .env): every page is read again by the other Flash-Lite model; where the two differ
   in anything but how it is written, the Cloudflare backup reads it a third time and a question two of the
   three give word for word is taken; what all three read differently, Gemini 3.5 Flash reads (one try a
   page: a failed try counts against its 20 a day) and its reading is used, and when it cannot be asked
   those questions wait in the unsure list for the next run. Counted in harness.second_reading.
   `python -m pipeline.todo` says which semester to run next (no model calls); the maintainer's daily task asks
   before it runs that one, and never commits or publishes.
   The published M.Tech AI&DS packs were read by Gemma 4 and checked by hand: their manifests pin those
   models (`models:`), so they are rebuilt from the cached answers they were checked on. An optional backup on another service (BACKUP_* in .env: Gemma 4 26B
   on Cloudflare Workers AI's free plan) takes the calls both Gemini API models refuse; the intake desk never
   uses it. Every model answer is cached in data/work/cache, so re-runs are
   reproducible with no live calls. The quiz stage (build_pack --stage quiz) is legacy: the site no
   longer shows quizzes.
   Eval: `python -m pipeline.eval --write` checks 19 hand-found repeats
   (pipeline/eval/expected_repeats.json); current result 18 of 19, stored in the pack.
   Human corrections: corrections.yaml next to a manifest (pipeline/corrections.py) holds fixes a
   person confirmed against the page photo; only `status: confirmed` entries are applied, at the pack
   stage, and listed in harness.corrections. harness.reading_audit counts a second reader's check.
   A pack is still never edited by hand.
B. skills/pyq-atlas/: Agent Skill (agentskills.io standard) wrapping the pipeline, so any
   skills-compatible agent can add a course. Must keep passing `skills-ref validate`.
C. web/ (Next.js 16 App Router, static export, TypeScript, Tailwind v4, KaTeX; planets are 2D canvas, no 3D library).
   Reads ONLY pack JSON at build time; no AI calls at runtime. One exception to "no backend":
   /upload/ talks to Supabase from the browser (web/src/lib/supabase.ts; sign-in, the upload form,
   "My uploads"). Papers never come from there, no other page loads it, and without the two
   NEXT_PUBLIC_SUPABASE_ variables /upload/ points to the Google Form. Vercel Web Analytics
   (components/SiteAnalytics.tsx, no cookies) counts page views; addresses are cleaned first and /admin/
   is not counted (lib/analytics.ts). Before each build scripts/fetch-analytics.mjs asks Vercel's Web
   Analytics API for the last 30 days (token only in Vercel's env, never NEXT_PUBLIC_; without it the
   step does nothing) for the home page's visits number and /admin/, whose report is encrypted with
   ADMIN_PASSWORD at build time (lib/seal.ts) and opened in the browser (lib/unseal.ts); a device stays
   signed in until Sign out by keeping a key made from the password, never the password (lib/admin-device.ts). A daily
   GitHub Action calls a Vercel deploy hook so the numbers are at most a day old (README, Site analytics). Still a static export: no
   server actions, cookies, proxy file or route handlers that read the request. Fonts are bundled in
   web/src/app/fonts (works offline). This Next.js has breaking changes: read
   web/node_modules/next/dist/docs before using an API you are unsure of.
   Routes: / (home: hero with a count-up of papers, questions and subjects from the packs, and
   real visits from Vercel once the last 30 days reach 300, pick a field, then its courses (?field=<id>; the search box finds any course), how it works),
   /course/<course>/ (pick year and semester; semesters without papers ask for them),
   /c/<college>/<pack>/ (one semester: subject cards), /c/<college>/<pack>/<subject>/ (subject page:
   tabs Papers, Likely topics, Marks by unit; #likely, #topic-<id>, #marks open a tab; "Print this
   paper"), /search/ (every question; matches in the browser on /search-index.json, built from the
   packs), /send/ (send us your papers), /upload/ (sign in, upload a paper, see what became of
   it), /privacy/ (what the site collects and how to have it deleted; Google's sign-in screen links to it,
   so it must match what the code does), /admin/ (the maintainer's analytics, password-locked; not in the sitemap). Also built: /sitemap.xml, /robots.txt, the site icon (app/icon.svg; node scripts/make-icons.mjs draws favicon.ico and
   apple-icon.png from it), the IndexNow key (public/<32 hex>.txt; node scripts/indexnow.mjs asks Bing to
   re-read the sitemap's pages), /og.png (link
   preview: the home hero with the home page's numbers, in the winter look from 20 November to 6 January
   by India's date on the day of the build; its address carries a version (lib/og.ts) so apps fetch it
   again; python scripts/og-art.py re-takes its planet and tree from the built site). Deploy: Vercel, project Root Directory web (Next.js
   preset; the build reads ../packs and ../catalog; web/vercel.json holds redirects for addresses that
moved, such as the old Sem 5 Python page). Live: https://campus-atlas.vercel.app
   Design: keep the current look (dark theme, lime/violet palette, Space Grotesk / Inter / Plex Mono,
   pixel accents). Must stay readable on a phone. Every colour has a name at the top of
   web/src/app/globals.css (the canvas planets take theirs from web/src/lib/colors.ts): use the names,
   do not write a new hex value in a rule. Motion goes off under prefers-reduced-motion. A winter look
   (web/src/lib/season.ts) is one switch: WINTER_LOOK in Vercel (auto = 20 November to 6 January by the
   visitor's date, the default; on; off), all its rules in web/src/app/winter.css under
   html[data-season="winter"]. It adds snow to the home hero, a Christmas tree in place of the hero planet
   (2D canvas, web/src/components/ChristmasTree.tsx; its 7 baubles are the most asked topics), snow caps
   on WORLD (a click drops a letter's snow under it), a good-luck line
   and glowing snowflakes in the marquee, an outline pattern on the course area, baubles for the course and field circles and
   the subject planets, and a hat on the logo on every page.
D. Tests (no API key, no model calls): `python -m unittest discover -s pipeline/tests -t .` and, in
   web/, `npm test` (node --test on web/tests; Node 22.18+). `npm run check` = lint + tests + build.
   `npm run test:access` tries the upload database's access rules against a Supabase TEST project
   (needs its keys in web/.env.test.local; skipped without them, never part of CI).
   .github/workflows/check.yml runs both on pushes to main and on pull requests.

Pack schema 1.5 (packs/<college>/<course>-sem<N>.json, all years): college, course, sources.exams
[{id, name, date, session, set_in_semester?}] (date null with a session for a paper that prints no date;
date and session null for a paper with no year printed, so test session, not date, for that;
set_in_semester only for a paper set in another semester), subjects[] -> units[] (blind_spot) -> topics[] (exams_count, is_repeat, total_marks,
questions[] with id, exam, class_section? (only on a sitting split by class section; ids other than
Section A's get the letter, e.g. x-end-b-q3), text, marks, has_table, table_markdown, sub_parts, page_ref,
repeat_of [{id, type: exact|near|same-topic}], confidence), unsure[], stats, harness (models, eval).
Full reference: skills/pyq-atlas/references/pack-schema.md. Page photos: packs/<college>/pages/*.jpg.

## 6. Repo layout
data/raw/ (papers + manifest + corrections) · pipeline/ (+ tests/) · packs/ · catalog/ (course list) · runs/sample/ · skills/pyq-atlas/ ·
supabase/ (upload database rules + setup) ·
web/ (+ tests/) · .github/workflows/ (CI) · README.md · CONTRIBUTING.md · ADDING-PAPERS.md · LICENSE (Apache-2.0)

## 7. Rules for coding agents
- Never hardcode findings or invent data, papers, colleges, numbers or answers. Everything shown
  comes from a pack built by the pipeline, except the course list: catalog/davv.json, copied from
  DAVV's CUET (UG) 2026 counselling guidelines (names, schools, durations; the source is in the file).
- Never call a frequency score "AI prediction" or "machine learning". Say what it is based on.
- Every AI output is JSON validated by pydantic. Failures go to the unsure list, never silently dropped.
- Keep it simple. A feature must be explainable in one sentence to a fresher, or it waits.
- Commit small and often with clear messages. Git author: veeviiiii <vedantkhare007@gmail.com>.
- Secrets only in .env (never committed). Check git history before anything goes public. The
  Supabase service key is one of them: root .env only, never in web/ or Vercel. The Vercel
  analytics token and ADMIN_PASSWORD live only in Vercel's environment variables.
- When unsure, ask before building.
