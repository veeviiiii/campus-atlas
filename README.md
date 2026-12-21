# Campus Atlas

**Every past paper for your university, by subject, exam and year, with the topics that keep coming back.**

Starting with DAVV, Indore. Pick your course and semester, open a subject, and you get:

- **Papers:** every mid-sem (MST-1, 2, 3) and End Sem paper, question by question (maths and tables included),
  each question linked to the photo of its original page.
- **Likely topics:** the subject's topics ranked by how often and how heavily they were asked, each with
  its reasons ("asked in MST-2 and End Sem", "came back word for word", "25 marks in total"). With so
  few years of papers this is a frequency score, not a prediction model; it gets more useful as older
  papers are added. It counts only the papers that subject has, and a subject with fewer than three
  papers gets a plain list of its topics, with no score.
- **Marks by unit:** how many marks each unit carried in each exam, and the units only the End Sem
  asked about ("Optics and Lasers were never asked in the mid-sems, but carried 90 of 150 marks").
- **Search** every question on the site by a word, a topic or a subject, and **print** any paper on
  clean white pages.
- **Coming next: a notes exchange.** Share notes or ask for them by topic. Topics are shared across
  departments, so a request reaches anyone studying the same subject, whatever their branch.

Made for freshers first, useful to every year. The papers are read by an AI model (Google's Gemini
Flash-Lite; the first papers by the open-weight Gemma 4) inside our own checking pipeline, the **PYQ Trust Harness**; an open-standard **Agent Skill** lets
anyone add a course. Apache-2.0.

> Live site: **https://campus-atlas.vercel.app**

![Home page: "your semester is a WORLD, go explore it", with the real topics drawn as squares on a planet](docs/screenshots/home.jpg)

| Course page | Papers | Likely topics |
|---|---|---|
| ![The seven subjects of M.Tech AI&DS Semester 1, each card with a small planet of its topics, its papers and most-asked topic](docs/screenshots/course.jpg) | ![Physics-I End Sem, January 2026, question by question with repeat badges](docs/screenshots/papers.jpg) | ![Descriptive Statistics topics ranked by how often they were asked, with reasons](docs/screenshots/likely.jpg) |

## What it found (DAVV, M.Tech AI&DS, Semester 1)

From 39 papers of two years (2025-26 and 2022-23: the mid-sems and End Sems of 7 subjects, 40 phone
photos), the pipeline found, without any of this being hard-coded:

- **37 End Sem questions that came back** from an earlier paper (14 word for word, 23 nearly so):
  25 from the same year's mid-sems, and 12 in the 2025-26 End Sem that only 2022-23 papers had asked
  (5 of them in its End Sem). Plus 45 more End Sem questions on the same specific topic as an earlier
  question.
- **Blind spots:** units asked in an End Sem but never in a mid-sem, in either year, e.g. Mathematics
  *Integral Calculus* and *Vector Calculus*, Physics *Lasers and Fiber Optics*, Statistics
  *Index Numbers*, Programming *Object-Oriented Programming*, Electronics *Operational Amplifiers*.
- 370 questions kept, 12 fragments of other papers dropped, 0 left unsure.
  Full run report: [runs/sample/report.md](runs/sample/report.md).
- Also on the site: Semesters 2, 4, 5 and 7 (2022-23 to 2025-26), from seniors' papers.

## The AI inside

- **Gemini 3.1 Flash-Lite** (Google, free tier of the Gemini API; not open weights) does the reading and
  judging: page orientation, header reading, question extraction (LaTeX for maths, markdown for tables),
  the bleed-through check, grouping questions into units and topics, and judging borderline repeats;
  **Gemini 3.5 Flash-Lite** takes over when it is busy or its free daily quota is used up. We measured
  them in December 2026 on 15 pages already checked by hand (131 questions): 3 or 4 real misreadings
  (a symbol or an operator), against none for Gemini 3.5 Flash, whose free tier allows only 20 requests a
  day. The open Gemma 4 models answered "high demand" errors for days on the free API.
- **Every page is read twice.** 3.5 Flash-Lite reads each page again, and the two readings are compared
  question by question (words, digits, symbols, operators and marks; not layout). Where they differ,
  Gemma 4 on Cloudflare's free plan reads the page a third time, and a question two of the three give
  word for word is taken. Where all three differ, Gemini 3.5 Flash reads the page and its reading is
  used; until it can, those questions stay out of the pack. On the hand-checked pages this caught every
  real misreading of the two readers that was not the same in both.
- **Gemma 4** (open weights, Apache-2.0) read the first papers on the site, the M.Tech AI&DS semesters,
  which were then checked by hand; their manifests keep those models, so the packs are rebuilt from
  the answers that were checked. Each pack names the model that read it (`harness.model`), and so does
  the home page.
- **An open embedding model** (`all-MiniLM-L6-v2`, runs locally) finds repeated questions.
- **No proprietary API needed:** set `MODEL_PROVIDER=openai_compatible` and the same pipeline runs on
  an open model with Ollama on your laptop, or on a DigitalOcean GPU Droplet.
- The website never calls a model: it reads one JSON file per college.
- **One check with a closed model, said openly.** In November 2026 a second reader (Claude) compared
  all 859 questions with the public, blacked-out photos of their 107 pages. It changed nothing itself:
  its 34 proposed fixes sit in `corrections.yaml` next to each manifest and are applied only once a
  person has looked at the page and confirmed them.

## The PYQ Trust Harness

AI reading messy phone photos is unreliable, so every step is checked before anything reaches the map.
Nothing is silently dropped: anything the harness cannot verify goes to an "unsure" list.

```mermaid
flowchart LR
  A[1 render<br/>PDF to PNG] --> B[2 orient<br/>model + Pillow]
  B --> C[3 header<br/>manifest overrides,<br/>disagreements logged]
  C --> D[4 extract<br/>strict JSON, LaTeX, tables]
  D --> E[5 validate<br/>pydantic, retry once,<br/>else unsure]
  E --> F[6 contamination<br/>is it on this sheet?<br/>drop bleed-through]
  F --> G[7-8 units + topics<br/>every question placed once]
  G --> H[9 repeats<br/>embeddings + model judge]
  H --> I[10 scoring<br/>repeats, blind spots, marks]
  I --> K[12 pack JSON<br/>+ run report]
```

Things the harness had to handle in the real papers:

- an upside-down photo (the model spotted it and Pillow turned it), and pages photographed landscape;
- **bleed-through**: fragments of other papers under the photo, e.g. an Environmental Science question
  at the bottom of a Physics page, and faint text of the Programming paper showing *through* the Intro to
  CS page. The harness dropped 12 such fragments, each logged with the visual reason;
- unreliable course codes (`DS6A-101` is printed on both Maths and Programming), so subjects are matched
  by name and an alias table, never by code;
- a header that says "test 2" on an MST-1 paper (the human manifest wins and the disagreement is
  logged), and a Semester 1 paper headed "Semester-III".

Every model answer is cached on disk, so a re-run is repeatable and needs no live calls for anything
already answered.

### Eval: did it find the repeats a human found?

[pipeline/eval/expected_repeats.json](pipeline/eval/expected_repeats.json) holds 19 MST to End Sem
repeats from a manual check of the papers. A hit needs a repeat link whose **both** questions match
the topic, by text, never by question number. `python -m pipeline.eval` prints every matched pair so
a person can check it.

**Repeat detection: found 18 of 19 expected.**

The miss (#9) is the same curve, y²(2a−x) = x³, asked as "find the area" in MST-2 and "trace it" in the
End Sem. The two questions are too different for the embedding model and landed in different topics.

How we got there, honestly:

- The first full run caught a harness bug: a text-only bleed-through check dropped 6 real questions
  (including the OOP section) because their topic "looked too advanced". The check now looks at the photo
  and asks whether the text is on the main sheet.
- With the spec thresholds alone (cosine ≥ 0.85 is a repeat, 0.70-0.85 is judged by the model), it found
  16 of 19. Using the topic grouping as a second signal (same-topic pairs are judged from 0.55) found 18.
  The eval set guided that change, so treat the number as optimistic for other colleges.
- The eval itself was tightened after we checked its matches by eye: one "hit" linked two different curves.

## Agent Skill: `pyq-atlas`

[skills/pyq-atlas/](skills/pyq-atlas/SKILL.md) follows the [Agent Skills](https://agentskills.io/specification)
open standard and passes the official checker:

```bash
skills-ref validate ./skills/pyq-atlas    # Valid skill
```

Any skills-compatible agent can add a new college by running this skill: it explains the inputs
(papers + `manifest.yaml`), runs the pipeline through `scripts/run_pipeline.py`, and documents the pack
schema and common problems (rotated pages, bleed-through, old syllabus, API errors).

## Why open matters here

- **Free for every student.** No subscription between a student and their own university's papers.
- **Colleges can run it on their own servers**, on open weights, with nothing leaving campus.
- **No closed AI company is required.** We send our page photos (names and roll numbers already blacked
  out, the same photos the site shows) to Google's free Gemini API because it reads them most accurately
  of what we could use for free; every step also runs on open weights.
- **Anyone can add their college** by pull request, and every number on the map can be traced back to a
  photo of the original page.

## Add your papers

- **Anyone:** photograph the papers and upload them on the site's
  [Send us your papers](https://campus-atlas.vercel.app/send/) page (a Google Form today; an upload
  page on the site itself, with Google sign-in and "My uploads", is built and waits for its
  database: [supabase/README.md](supabase/README.md)). We run the pipeline and publish them.
- **Developers:** see [CONTRIBUTING.md](CONTRIBUTING.md): drop the PDFs, write a short manifest, run the
  skill, open a PR with the pack.
- **Maintainer, publishing form uploads:** [ADDING-PAPERS.md](ADDING-PAPERS.md), step by step. The
  `pipeline.intake` helper turns photos into PDFs, writes the manifest skeleton and checks it, with no model calls.
  For a messy pile (mixed semesters, two papers per photo, sideways pages), double-click
  `intake-desk.cmd`: the intake desk sorts it page by page in the browser, on the maintainer's laptop.

Older years of an existing course are just as welcome: they make Likely topics better.

## Honest limits

- **Few years of papers:** one to three per semester, and not every exam of every year. A topic asked
  once may still be important.
- **Likely topics is a frequency score**, not a prediction model: it ranks what was asked most often and
  most heavily, out of that subject's own papers. Fewer than three exams (a sitting's Section A and B papers count as one): no score, only the list.
  A real model needs 3+ years of papers and a test against a year it has not seen.
- **No syllabus was used** for this pack: units and topics are grouped from the questions themselves.
  When a syllabus is used it is the 2024-29 batch's, which may be outdated, and the site labels it as old.
- **AI extraction can be wrong.** Every question on the site links to a photo of its original page.
  A second reading of every question against its photo proposed a fix for 35 of 859 (about 4%):
  7 where the text or a formula was misread, 2 questions cut in two by a page break, 19 marks values,
  3 printed lines that may not belong to their paper, and some tidying. They wait in
  `corrections.yaml` until a person confirms them.
- **Marks of a question with parts.** When a paper prints one mark for a question with parts (a), (b),
  the pack often gives that whole mark to each part, so Marks by unit can add up to more than the
  paper's maximum. Not fixed yet.
- Repeat detection was measured on one college's papers (18 of 19); expect less elsewhere.

## Run it yourself

```bash
# pipeline (Python 3.11+)
python -m venv .venv
.venv/Scripts/python -m pip install -r pipeline/requirements.txt   # macOS/Linux: .venv/bin/python
cp .env.example .env                                                # choose a provider, add a key
.venv/Scripts/python -m pipeline.build_pack --all                  # the whole harness
.venv/Scripts/python -m pipeline.eval --write                  # stores the result in the pack for the site

.venv/Scripts/python -m unittest discover -s pipeline/tests -t .   # pipeline tests: no API key, no model calls

# website (Node 22.18+)
cd web
npm install
npm run dev        # http://localhost:3000
npm test           # unit tests: papers, Likely score, marks by unit, search, the upload form
npm run build      # static site in web/out
```

GitHub Actions runs both test suites, the lint and the build on every push to `main`
([.github/workflows/check.yml](.github/workflows/check.yml)).

## Deploy (Vercel)

The site is a static export (no server, no AI calls), so Vercel only serves files. Import this
repo at vercel.com/new and choose **Import single project** next to `web` (Next.js): Root
Directory `web`, default build settings, no environment variables (the winter switch and the analytics ones below are
optional). The build reads `packs/` from
the repo root, which Vercel includes by default ("Include files outside the root directory").
Every push to `main` redeploys.

**Winter look.** From 20 November to 6 January the site wears a winter look by the visitor's own date
(snow, a Christmas tree on the home page, baubles, a hat on the logo). One environment variable switches all of it:
`WINTER_LOOK` = `auto` (the default, by date), `on` or `off`. Set it in Vercel (Project → Settings →
Environment Variables), then redeploy. Its styles are all in `web/src/app/winter.css`.

## Site analytics (maintainer)

Every page counts its views with Vercel Web Analytics (no cookies; `web/src/components/SiteAnalytics.tsx`).
Before each build, `web/scripts/fetch-analytics.mjs` asks Vercel's Web Analytics API for the last 30
days. The build turns that into two things:

- **The home page's visits number** (“Visits, last 30 days”), next to papers, questions and subjects.
  It is shown only when the build has real numbers and the last 30 days reach 300 visits
  (`SHOW_VISITS_FROM` in `web/src/components/Site.tsx`); nothing is estimated.
- **`/admin/`**: visits per day, and which courses, semesters and subjects are opened most. The page
  is public static HTML, so its numbers are encrypted with your admin password at build time
  (AES-GCM, key from PBKDF2 then HKDF) and the browser opens them only with that password. It is not
  in the sitemap, search engines are told to skip it, and your own visits to it are not counted.
  After you open it once, that device stays signed in, through reloads and the daily rebuilds, until
  you press **Sign out**: the browser keeps a key made from the password (in IndexedDB, and it cannot
  be read back out), never the password itself. Changing `ADMIN_PASSWORD` signs every device out.

A visit is one person on one day: Vercel recognises a visitor for 24 hours, so someone who comes back
on three days counts three times. Hobby plans keep one month of data.

Set up once:

1. Vercel → the project → **Analytics** → **Enable** (free on Hobby: 50,000 events a month).
2. vercel.com → Account settings → **Tokens** → create a token scoped to the team that owns the
   project, with an expiry date.
3. Vercel → the project → **Settings → Environment Variables**, for Production, marked Sensitive:
   - `VERCEL_ANALYTICS_TOKEN`: the token. Never `NEXT_PUBLIC_`: only the build sees it.
   - `VERCEL_ANALYTICS_TEAM`: the team's slug, the name in `vercel.com/<slug>/campus-atlas`.
   - `ADMIN_PASSWORD`: at least 12 characters (a long phrase is best). It locks `/admin/`.
4. For a fresh `/admin/` every day: Vercel → Settings → Git → **Deploy Hooks** → create one for
   `main`, then GitHub → the repo → Settings → Secrets and variables → Actions → a secret named
   `VERCEL_DEPLOY_HOOK` with the hook's URL. `.github/workflows/refresh-analytics.yml` calls it every
   morning (06:00 IST), which rebuilds the site with the day's numbers.
5. Redeploy once (Deployments → ⋯ → Redeploy), then open `/admin/`.

Without the token (CI, a laptop) the fetch step does nothing and the site builds as before.

## Search engines (maintainer)

Search results update only when a search engine reads the page again, which can take weeks. To ask
Bing (and the other engines that use IndexNow) to come back now, after a change people should see in
search results (new papers, a new title or icon), run in `web/`:

```bash
node scripts/indexnow.mjs
```

It sends the addresses in the live `/sitemap.xml` and nothing else. The key file in `web/public/`
(32 hex characters, then `.txt`) is public by design: it shows the request comes from whoever runs the
site. Google does not use IndexNow: use Google Search Console (URL inspection, Request indexing).

## Repo layout

```
data/raw/      page manifest (human ground truth); the scanned PDFs stay local, every page is in packs/<college>/pages/
pipeline/      PYQ Trust Harness (Python); tests in pipeline/tests
packs/         college packs (JSON) + page photos; the only thing the website reads
catalog/       DAVV course list (names, schools, durations) from the CUET (UG) 2026 counselling guidelines
runs/sample/   run report of the full pipeline run
skills/        pyq-atlas Agent Skill
web/           Next.js website (static export); tests in web/tests
supabase/      database rules and setup for uploads on the site (web/src/app/upload)
intake-desk.cmd  double-click (Windows) to open the intake desk, pipeline/desk, in the browser
```

## License

Apache-2.0. See [LICENSE](LICENSE).
