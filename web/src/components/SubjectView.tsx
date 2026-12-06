"use client";

import Link from "next/link";
import { useLayoutEffect, useMemo, useRef, useState } from "react";

import QuestionCard from "./QuestionCard";
import UnitMarks from "./UnitMarks";
import { basedOn, canRank, rankTopics, scoreRule, tooFew } from "@/lib/likely";
import { marksByUnit } from "@/lib/marks";
import {
  cameBackMap,
  classSections,
  examHeading,
  examLabels,
  examWhen,
  isUndated,
  papersInOrder,
  papersOf,
  placedQuestions,
  sessionOf,
  sessionsOf,
  setIn,
  subjectExams,
  withSection,
  type Exam,
} from "@/lib/papers";
import { pageImageUrl, pageLabel } from "@/lib/paths";
import { softScrollToElement } from "@/lib/scroll";
import type { Subject } from "@/lib/types";

type Tab = "papers" | "likely" | "marks";
const NO_YEAR = "no-year"; // the year chip for papers that print no year

/** A paper's React key: its exam id, plus its class section when the sitting had a paper per section. */
const paperKey = (exam: Exam, section: string | null) => (section ? `${exam.id}:${section}` : exam.id);

/** Print one paper on its own: open it, mark it, and let the print styles (globals.css) hide the rest. */
function printPaper(button: HTMLElement) {
  const paper = button.closest("details");
  if (!paper) return;
  paper.open = true;
  paper.setAttribute("data-printing", "");
  document.documentElement.setAttribute("data-print", "paper");
  const done = () => {
    paper.removeAttribute("data-printing");
    document.documentElement.removeAttribute("data-print");
    removeEventListener("afterprint", done);
  };
  addEventListener("afterprint", done);
  print();
}

interface Props {
  collegeId: string;
  exams: Exam[];
  subject: Subject;
  semester: number; // the pack's
}

/** A subject's page: every paper in order (newest first, filter by year), its topics ranked by how often
 *  they were asked (only listed when the subject has too few papers to rank), and its marks by unit. */
export default function SubjectView({ collegeId, exams, subject, semester }: Props) {
  const [tab, setTab] = useState<Tab>("papers");
  const [year, setYear] = useState<string | null>(null); // null = all years, NO_YEAR = the papers with none
  const [openTopic, setOpenTopic] = useState<string | null>(null);
  // Topic to bring into view once the Likely tab has rendered: softly after a click, at once for a link.
  const scrollTo = useRef<{ id: string; soft: boolean } | null>(null);

  const papers = useMemo(() => papersOf(exams, subject), [exams, subject]);
  const paperYears = useMemo(
    () => [...sessionsOf(papers.map((p) => p.exam)), ...(papers.some((p) => isUndated(p.exam)) ? [NO_YEAR] : [])],
    [papers],
  );
  const shown = year ? papers.filter((p) => (year === NO_YEAR ? isUndated(p.exam) : sessionOf(p.exam) === year)) : papers;
  const firstUndated = shown.findIndex((p) => isUndated(p.exam)); // papersOf puts them last, under their own heading
  const likely = useMemo(() => rankTopics(exams, subject), [exams, subject]);
  const examName = useMemo(() => examLabels(exams), [exams]);
  const examOf = useMemo(() => new Map(placedQuestions(subject).map(({ q }) => [q.id, q.exam])), [subject]);
  // Question id -> class section, for the questions of a sitting that had a paper per section.
  const sectionOf = useMemo(
    () => new Map(placedQuestions(subject).flatMap(({ q }) => (q.class_section ? [[q.id, q.class_section] as const] : []))),
    [subject],
  );
  const cameBack = useMemo(() => cameBackMap(exams, subject), [exams, subject]);
  const marks = useMemo(() => marksByUnit(exams, subject), [exams, subject]);
  // The score counts this subject's own papers, not every exam of the semester (a sitting's section papers once).
  const own = useMemo(() => subjectExams(exams, subject), [exams, subject]);
  const sections = useMemo(() => classSections(subject), [subject]);
  // Oldest first, one per paper: the Likely tab groups a topic's questions under them.
  const inPaperOrder = useMemo(() => papersInOrder(exams, subject), [exams, subject]);
  const ranked = canRank(exams, subject);

  function show(next: Tab, topicId: string | null = null) {
    setTab(next);
    setOpenTopic(topicId);
    history.replaceState(null, "", topicId ? `#topic-${topicId}` : next === "papers" ? location.pathname : `#${next}`);
    scrollTo.current = topicId ? { id: topicId, soft: true } : null;
  }

  // Deep links: #likely, #marks, or #topic-<id> from the home page planet and search. A layout effect,
  // so the switch happens before the browser paints and the Papers tab never flashes.
  useLayoutEffect(() => {
    const h = location.hash.slice(1);
    const topicId = h.startsWith("topic-") ? h.slice("topic-".length) : null;
    if (!topicId && h !== "likely" && h !== "marks") return;
    /* eslint-disable react-hooks/set-state-in-effect -- the hash only exists in the browser, after hydration */
    setTab(h === "marks" ? "marks" : "likely");
    setOpenTopic(topicId);
    /* eslint-enable react-hooks/set-state-in-effect */
    scrollTo.current = topicId ? { id: topicId, soft: false } : null;
  }, []);

  useLayoutEffect(() => {
    if (tab === "papers") return;
    // On a reload the page's inline script hid the Papers tab until now (see the subject page).
    document.documentElement.removeAttribute("data-deep-tab");
    const target = scrollTo.current;
    scrollTo.current = null;
    const el = target && document.getElementById(`topic-${target.id}`);
    if (!el) return;
    if (target.soft) softScrollToElement(el);
    else el.scrollIntoView({ block: "start", behavior: "instant" });
  }, [tab, openTopic]);

  return (
    <>
      <div className="tabs" role="tablist" aria-label="View">
        <button role="tab" aria-selected={tab === "papers"} onClick={() => show("papers")}>
          Papers <span>{papers.length}</span>
        </button>
        <button role="tab" aria-selected={tab === "likely"} onClick={() => show("likely")}>
          {ranked ? "Likely topics" : "Topics"} <span>{likely.length}</span>
        </button>
        <button role="tab" aria-selected={tab === "marks"} onClick={() => show("marks")}>
          Marks by unit
        </button>
      </div>

      {tab === "marks" ? (
        <div key="marks" className="stack fade-in" data-panel="marks">
          <UnitMarks table={marks} examName={examName} />
        </div>
      ) : tab === "papers" ? (
        <div key="papers" className="stack fade-in" data-panel="papers">
          <p className="note">
            Questions are read from photos of the papers by an AI model and checked by our pipeline. If something looks off, open the
            original page.
          </p>
          {paperYears.length > 1 && (
            <div className="year-chips" role="group" aria-label="Year">
              {[null, ...paperYears].map((y) => (
                <button key={y ?? "all"} type="button" className="chip" aria-pressed={year === y} onClick={() => setYear(y)}>
                  {y === NO_YEAR ? "No year" : (y ?? "All years")}
                </button>
              ))}
            </div>
          )}
          {shown.map((p, i) => [
            i === firstUndated && (
              <div key="no-year" className="paper-group">
                <h3>Year not printed</h3>
                <p className="note">
                  These papers print no year anywhere, so they are kept apart. Their questions still count in Likely topics, but never
                  as coming before or after another paper.
                </p>
              </div>
            ),
            <details key={paperKey(p.exam, p.section)} className="paper" open={i === 0}>
              <summary>
                <span className="paper-title">
                  {p.exam.name} <em>{withSection(examWhen(p.exam), p.section)}</em>
                  {setIn(p.exam) !== null && <small className="set-in">Sem {setIn(p.exam)} paper</small>}
                </span>
                <span className="mono">{p.questions.length} questions</span>
              </summary>
              {setIn(p.exam) !== null && (
                <p className="note">
                  Set as a Semester {setIn(p.exam)} paper, when the syllabus had {subject.name} there. It is a Semester {semester}{" "}
                  subject now.
                </p>
              )}
              <div className="mono paper-pages">
                Original paper:{" "}
                {p.pages.map((ref) => (
                  <a key={ref} href={pageImageUrl(collegeId, ref)} target="_blank" rel="noreferrer">
                    {pageLabel(ref)} ↗
                  </a>
                ))}
                <button type="button" className="linkish" onClick={(e) => printPaper(e.currentTarget)}>
                  Print this paper
                </button>
              </div>
              <div className="stack">
                {p.questions.map(({ q, topic }, n) => (
                  <QuestionCard
                    key={q.id}
                    q={q}
                    number={n + 1}
                    collegeId={collegeId}
                    examName={examName}
                    examOf={examOf}
                    sectionOf={sectionOf}
                    cameBack={cameBack.get(q.id)}
                    topic={{ name: topic.name, onOpen: () => show("likely", topic.id) }}
                  />
                ))}
              </div>
            </details>,
          ])}
          <p className="note">
            Have this subject&apos;s paper from another year? <Link href="/send/">Send it in →</Link>
          </p>
        </div>
      ) : (
        <div key="likely" className="stack fade-in" data-panel="likely">
          {ranked ? (
            <p className="note">
              {basedOn(own, sections)} {scoreRule(own, sections)}
            </p>
          ) : (
            <p className="note">
              {tooFew(own, inPaperOrder, examName)} These are the topics asked, unit by unit, with no ranking.{" "}
              <Link href="/send/">Send more papers →</Link>
            </p>
          )}
          <ol className={ranked ? "ranked" : "ranked plain"}>
            {likely.map(({ topic, unit, score, reasons }) => (
              <li key={topic.id}>
                <details
                  id={`topic-${topic.id}`}
                  open={openTopic === topic.id}
                  onToggle={(e) => {
                    const open = (e.currentTarget as HTMLDetailsElement).open;
                    if (open !== (openTopic === topic.id)) setOpenTopic(open ? topic.id : null);
                  }}
                >
                  <summary>
                    <span className="ranked-head">
                      <b>{topic.name}</b>
                      <span className="mono">{unit.name}</span>
                    </span>
                    {score != null && (
                      <span className="score" title={scoreRule(own, sections)}>
                        <span className="score-label">Likely score</span>
                        <span className="track">
                          <i style={{ width: `${score}%` }} />
                        </span>
                        <span className="score-num">
                          {score}
                          <small>/100</small>
                        </span>
                      </span>
                    )}
                    <span className="reasons">
                      {reasons.map((r) => (
                        <span key={r} className={`chip ${r.startsWith("Came back") ? "hot" : ""}`}>
                          {r}
                        </span>
                      ))}
                    </span>
                  </summary>
                  <div className="stack" style={{ marginTop: 12 }}>
                    {inPaperOrder.map(({ exam: ex, section }) => {
                      const qs = topic.questions.filter((q) => q.exam === ex.id && (q.class_section ?? null) === section);
                      if (!qs.length) return null;
                      return (
                        <section key={paperKey(ex, section)} className="stack">
                          <div className="mono" style={{ color: "var(--lav)" }}>
                            {withSection(examHeading(examName[ex.id], ex), section)}
                          </div>
                          {qs.map((q) => (
                            <QuestionCard
                              key={q.id}
                              q={q}
                              collegeId={collegeId}
                              examName={examName}
                              examOf={examOf}
                              sectionOf={sectionOf}
                              cameBack={cameBack.get(q.id)}
                            />
                          ))}
                        </section>
                      );
                    })}
                  </div>
                </details>
              </li>
            ))}
          </ol>
        </div>
      )}
    </>
  );
}
