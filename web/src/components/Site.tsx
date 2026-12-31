"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type MouseEvent, useState, useSyncExternalStore } from "react";
import { flushSync } from "react-dom";

import { BottomBar, SiteNav } from "./Chrome";
import ChristmasTree from "./ChristmasTree";
import CountUp from "./CountUp";
import HeroPlanet from "./HeroPlanet";
import { FIELD_COLORS } from "@/lib/colors";
import type { HomeSummary } from "@/lib/home";
import { programmeHref } from "@/lib/paths";
import { softScrollToElement } from "@/lib/scroll";
import type { CourseCard, Field } from "@/lib/types";

/** The visits number appears once the last 30 days have at least this many visits. */
const SHOW_VISITS_FROM = 300;

interface Props {
  summary: HomeSummary;
  /** Visits in the last 30 days from Vercel Web Analytics; null when this build has none. */
  visits: number | null;
  courses: CourseCard[];
  fields: Field[];
}

/** "Sem 1 papers" / "Sem 1 and 3 papers" / "No papers yet". */
function paperStatus(c: CourseCard): string {
  const have = c.semesters.filter((s) => s.key).map((s) => s.semester);
  if (!have.length) return "No papers yet";
  return `Sem ${have.length > 1 ? `${have.slice(0, -1).join(", ")} and ${have[have.length - 1]}` : have[0]} papers →`;
}

const hasPapers = (c: CourseCard) => c.semesters.some((s) => s.key);
const WORLD = ["W", "O", "R", "L", "D"];

/** A six-armed snowflake: the winter look's marker between the marquee's words. */
function Flake() {
  return (
    <svg className="flake" viewBox="-12 -12 24 24" aria-hidden="true">
      {[0, 60, 120, 180, 240, 300].map((a) => (
        <path key={a} transform={`rotate(${a})`} d="M0 0V-10.5M0-6.6L-3.1-9.3M0-6.6L3.1-9.3M0-3.4L-2-5.2M0-3.4L2-5.2" />
      ))}
    </svg>
  );
}
/** A marker in the marquee: its star or diamond, or a snowflake in the winter look. */
const Mark = ({ glyph }: { glyph: string }) => (
  <>
    <span className="mark">{glyph}</span>
    <Flake />
  </>
);
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

// The field picked on the home page lives in the address (/?field=engineering#browse), so Back from a
// course and a shared link open the same list. The static page has no field: it shows the fields.
const FIELD_EVENT = "atlas:field";
function onFieldChange(update: () => void) {
  addEventListener("popstate", update);
  addEventListener(FIELD_EVENT, update);
  return () => {
    removeEventListener("popstate", update);
    removeEventListener(FIELD_EVENT, update);
  };
}
const fieldInAddress = () => new URLSearchParams(location.search).get("field");

// The winter look is set on <html> before React runs (lib/season.ts) and does not change while the page
// is open; the static page is built without it, so the planet is drawn until the page knows.
const noChange = () => () => {};
const winterNow = () => document.documentElement.dataset.season === "winter";

/** A plain click on a field link changes the list in place (Link skips a click whose default is
 *  prevented); ctrl/cmd/middle-click still opens a new tab. */
const plainClick = (e: MouseEvent) => e.button === 0 && !(e.metaKey || e.ctrlKey || e.shiftKey || e.altKey);

/** Home: what this is in one line, then the fields; pick one to see its courses. */
export default function Site({ summary, visits, courses, fields }: Props) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const picked = useSyncExternalStore(onFieldChange, fieldInAddress, () => null);
  const winter = useSyncExternalStore(noChange, winterNow, () => false);
  // Winter look only (app/winter.css): a click on a letter of WORLD drops its snow cap under it; another
  // click brings fresh snow back.
  // (Not "back": .back is the "← Home" pill's class in globals.css.)
  const [snow, setSnow] = useState<Record<number, "fell" | "fresh">>({});
  const dropSnow = (n: number) => {
    if (document.documentElement.dataset.season !== "winter") return;
    setSnow((s) => ({ ...s, [n]: s[n] === "fell" ? "fresh" : "fell" }));
  };
  // "How it works" counts every course on the site; the repeat check exists only for the course it was made for.
  const { hero, totals, checked, audited, reading } = summary;

  const allFields = courses.some((c) => c.field === "other") ? [...fields, { id: "other", name: "Other courses", short: "Other" }] : fields;
  const fieldName = Object.fromEntries(allFields.map((f) => [f.id, f.name]));
  const field = allFields.find((f) => f.id === picked) ?? null;
  const q = query.trim().toLowerCase();
  // Typing searches every course, whichever field is open; otherwise the open field's courses.
  const shown = q
    ? courses.filter((c) =>
        `${c.name} ${c.school} ${c.schoolShort ?? ""} ${fieldName[c.field]} ${c.subjects.join(" ")}`.toLowerCase().includes(q),
      )
    : field
      ? courses.filter((c) => c.field === field.id)
      : null; // null: show the fields
  // Courses that have papers first; otherwise the catalogue's order (grouped by field).
  const cards = (shown ?? [])
    .map((c, i) => ({ c, i, ready: hasPapers(c) }))
    .sort((x, y) => Number(y.ready) - Number(x.ready) || x.i - y.i)
    .map(({ c }) => c);
  const tiles = allFields
    .map((f) => {
      const mine = courses.filter((c) => c.field === f.id);
      return { f, n: mine.length, ready: mine.filter(hasPapers).length };
    })
    .filter((t) => t.n);

  function pick(e: MouseEvent, id: string | null) {
    if (!plainClick(e)) return;
    e.preventDefault();
    // No #browse here: Next would scroll to it on every switch.
    history.replaceState(null, "", id ? `/?field=${id}` : "/");
    flushSync(() => dispatchEvent(new Event(FIELD_EVENT))); // the new list is on the page before it is measured
    // A field picked low in the grid: bring the search box and the top of the new list into view.
    const list = document.getElementById("course-list");
    const search = document.getElementById("course-search");
    if (list && search && list.getBoundingClientRect().top < 100) softScrollToElement(search);
  }

  return (
    <>
      <SiteNav />

      <header className="hero">
        {/* Falling snow, shown only in the winter look (lib/season.ts): three layers at three speeds. */}
        <div className="snow" aria-hidden="true">
          <i />
          <i />
          <i />
        </div>
        <div>
          <div className="mono" style={{ color: "var(--cyan)", marginBottom: 18, position: "relative" }}>
            ✦ Past papers of DAVV, Indore
          </div>
          <h1>
            <small>your semester is a</small>
            <span className="word" aria-label="WORLD">
              {WORLD.map((letter, n) => (
                <i key={letter} className={`w${n + 1} ${snow[n] ?? ""}`} onClick={() => dropSnow(n)}>
                  {letter}
                </i>
              ))}
            </span>
            <br />
            go explore it.
          </h1>
          <p>
            Every past paper from your course, sorted by subject, exam and year, with the topics that keep coming back ranked at the top.
            Made by students, for freshers and everyone after.
          </p>
          <div className="cta">
            <a className="pill lime" href="#browse">
              Find your course ↓
            </a>
            <a className="pill" href="#how">
              How it works
            </a>
          </div>
          {/* Counted at build time: the packs, and Vercel's visits when the build has them. Nothing is estimated. */}
          {totals.papers > 0 && (
            <dl className="counter">
              <div>
                <dt className="mono">Past papers</dt>
                <dd>
                  <CountUp value={totals.papers} />
                </dd>
              </div>
              <div>
                <dt className="mono">Questions</dt>
                <dd>
                  <CountUp value={totals.questions} />
                </dd>
              </div>
              <div>
                <dt className="mono">Subjects</dt>
                <dd>
                  <CountUp value={totals.subjects} />
                </dd>
              </div>
              {visits !== null && visits >= SHOW_VISITS_FROM && (
                <div>
                  <dt className="mono">Visits, last 30 days</dt>
                  <dd>
                    <CountUp value={visits} />
                  </dd>
                </div>
              )}
            </dl>
          )}
        </div>
        {hero && (
          <div style={{ position: "relative" }}>
            {winter ? (
              <ChristmasTree cities={hero.cities} onPick={(c) => router.push(c.href)} />
            ) : (
              <HeroPlanet cities={hero.cities} onPick={(c) => router.push(c.href)} />
            )}
            <div className="mono" style={{ color: "var(--muted)", textAlign: "center", marginTop: 8 }}>
              <span className="no-winter">Real topics from every course and semester on the site · click one</span>
              <span className="winter-only">The baubles are the most asked topics on the site · click one</span>
            </div>
          </div>
        )}
      </header>

      <div className="mq" aria-hidden="true">
        <div>
          {Array.from({ length: 8 }).map((_, i) => (
            <span key={i} style={{ color: "inherit", margin: 0 }}>
              <Mark glyph="✦" />
              Past papers
              <Mark glyph="◆" />
              By subject
              <Mark glyph="✦" />
              By exam and year
              <Mark glyph="◆" />
              Likely topics
              <span className="winter-only">
                <Flake />
                Good luck in your End Sems
              </span>
            </span>
          ))}
        </div>
      </div>

      <section className="camp" id="browse">
        <div className="crt" aria-hidden="true">
          <div>:)</div>
        </div>
        <div className="mono">01 / Past papers</div>
        <div className="pix" style={{ margin: "14px 0 8px" }}>
          find your
          <br />
          course
        </div>
        <h2 style={{ marginTop: 20 }}>Pick your field, then your course.</h2>
        <form id="course-search" className="search" role="search" onSubmit={(e) => e.preventDefault()}>
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Or type a course, school or subject" aria-label="Search courses" />
          <button type="button" onClick={() => setQuery("")}>
            Clear
          </button>
        </form>
        {q && (
          <p className="search-questions">
            <Link href={`/search/?q=${encodeURIComponent(query.trim())}`}>Search the questions for “{query.trim()}” →</Link>
          </p>
        )}

        <div id="course-list">
          {!q && field && (
            <div className="field-head">
              <Link className="field-back" href="/#browse" prefetch={false} onClick={(e) => pick(e, null)}>
                ← All fields
              </Link>
              <h3>
                <i style={{ background: (FIELD_COLORS[field.id] ?? FIELD_COLORS.other)[0] }} />
                {field.name}
              </h3>
              <span className="mono">{plural(cards.length, "course")}</span>
            </div>
          )}
          {q && <p className="mono field-head">{cards.length ? `${plural(cards.length, "course")} match` : "No course matches"}</p>}

          {shown === null ? (
            <div className="cards fields swap" key="fields">
              {tiles.map(({ f, n, ready }) => {
                const [a, b] = FIELD_COLORS[f.id] ?? FIELD_COLORS.other;
                return (
                  <Link
                    key={f.id}
                    className={`card course-card field-card ${ready ? "" : "empty"}`}
                    href={`/?field=${f.id}#browse`}
                    prefetch={false}
                    onClick={(e) => pick(e, f.id)}
                  >
                    <div className="orb" style={{ background: `linear-gradient(135deg,${a},${b})` }} />
                    <h3>{f.name}</h3>
                    <span className="mono">{plural(n, "course")}</span>
                    <span className="mono course-status">{ready ? `Papers for ${plural(ready, "course")} →` : "No papers yet"}</span>
                  </Link>
                );
              })}
            </div>
          ) : (
            <div className="cards swap" key={q ? "search" : field?.id}>
              {cards.map((c) => {
                const [a, b] = FIELD_COLORS[c.field] ?? FIELD_COLORS.other;
                const mock = c.semesters.some((s) => s.mock);
                return (
                  <Link key={c.id} className={`card course-card ${hasPapers(c) ? "" : "empty"}`} href={programmeHref(c.id)}>
                    <div className="orb" style={{ background: `linear-gradient(135deg,${a},${b})` }} />
                    {q && (
                      <span className="field-tag">
                        <i style={{ background: a }} />
                        {fieldName[c.field]}
                      </span>
                    )}
                    <h3>{c.name}</h3>
                    <span className="mono">{c.schoolShort ? `${c.school} (${c.schoolShort})` : c.school}</span>
                    {c.years && (
                      <span className="mono">
                        {c.years} years · {c.years * 2} semesters{c.honoursYear ? " · 4th year optional" : ""}
                      </span>
                    )}
                    <span className="mono course-status">{mock ? "Mock data · dev only" : paperStatus(c)}</span>
                  </Link>
                );
              })}
              <Link className="card add" href="/send/">
                <h3>{cards.length ? "Have papers for your course?" : "No match yet."}</h3>
                <span>Send us photos of your past papers and we&apos;ll add them →</span>
              </Link>
            </div>
          )}
        </div>
      </section>

      {hero && (
        <section className="how" id="how">
          <div className="mono" style={{ color: "var(--cyan)" }}>
            02 / How it works
          </div>
          <h2>Photos in. Searchable papers out.</h2>
          <div className="how-grid">
            <div className="how-card">
              <div className="mono" style={{ color: "var(--lav)" }}>
                1 · Collect
              </div>
              <div className="big">{totals.papers} papers</div>
              <h3>Students photograph their papers.</h3>
              <p style={{ color: "var(--muted)", margin: 0 }}>
                Mid-sems and End Sems, every subject. Each paper keeps its exam, month and year, and every question links back to the photo
                of its page.
              </p>
            </div>
            <div className="how-card">
              <div className="mono" style={{ color: "var(--lav)" }}>
                2 · Read and check
              </div>
              <div className="big">{totals.questions} questions</div>
              <h3>{reading.open ? "An open AI model reads them." : "An AI model reads them."}</h3>
              <p style={{ color: "var(--muted)", margin: 0 }}>
                {reading.say} every question, maths and tables included. Our pipeline checks each answer and drops
                bits of other papers caught in the photo ({totals.dropped} so far).
                {audited &&
                  ` A second reader then compared ${audited.questions} questions with the photos of their pages; ${audited.fixed} ${audited.fixed === 1 ? "was" : "were"} corrected by hand.`}
              </p>
            </div>
            <div className="how-card">
              <div className="mono" style={{ color: "var(--lav)" }}>
                3 · Rank
              </div>
              <div className="big">{totals.repeats} repeats</div>
              <h3>Topics that keep coming back go first.</h3>
              <p style={{ color: "var(--muted)", margin: 0 }}>
                Questions are grouped into topics and ranked by how often and how heavily they were asked.
                {checked &&
                  ` Repeat finding was checked on ${checked.course} against ${checked.expected} repeats we found by hand: it caught ${checked.found}.`}
              </p>
            </div>
          </div>
        </section>
      )}

      <BottomBar />
    </>
  );
}
