"use client";

import Link from "next/link";
import { useMemo } from "react";

import MiniPlanet from "./MiniPlanet";
import { HEAT, SUBJECT_COLORS } from "@/lib/colors";
import { canRank, rankTopics } from "@/lib/likely";
import { examDate, examName, inOrder, isUndated, papersOf, sessionsOf, setIn } from "@/lib/papers";
import { subjectHref } from "@/lib/paths";
import { heatOf } from "@/lib/planet";
import type { PackEntry } from "@/lib/types";

/** "2 of them (Python Programming) were set in Semester 5, when the syllabus had the subject there. ", or "". */
function movedNote(moved: { subject: string; sem: number | null }[]): string {
  if (!moved.length) return "";
  const subjects = [...new Set(moved.map((x) => x.subject))];
  const sems = [...new Set(moved.map((x) => x.sem))].sort((a, b) => (a ?? 0) - (b ?? 0));
  const one = subjects.length === 1;
  return (
    `${moved.length} of them (${subjects.join(", ")}) ${moved.length === 1 ? "was" : "were"} set in ` +
    `Semester${sems.length > 1 ? "s" : ""} ${sems.join(" and ")}, when the syllabus had ${one ? "the subject" : "those subjects"} there. `
  );
}

/** A course-semester: one card per subject, each with a small planet of its topics. The card is the way in. */
export default function CourseView({ entry }: { entry: PackEntry }) {
  const { key, pack } = entry;
  const exams = pack.sources.exams;
  const sessions = sessionsOf(exams);
  const noYearPapers = pack.subjects.flatMap((s) => papersOf(exams, s)).filter((p) => isUndated(p.exam)).length;
  // Papers set in another semester, kept here because the syllabus moved their subject (lib/papers.ts setIn).
  const elsewhere = pack.subjects.flatMap((s) =>
    papersOf(exams, s).flatMap((p) => (setIn(p.exam) === null ? [] : [{ subject: s.name, sem: setIn(p.exam) }])),
  );

  const subjects = useMemo(
    () =>
      pack.subjects.map((s) => {
        const topics = s.units.flatMap((u) => u.topics);
        return {
          s,
          planet: topics.map((t) => ({ heat: heatOf(t), weight: t.exams_count + (t.is_repeat ? 1 : 0) })),
          papers: papersOf(exams, s).length,
          questions: topics.reduce((n, t) => n + t.questions.length, 0),
          repeats: topics.filter((t) => t.is_repeat).length,
          top: canRank(exams, s) ? rankTopics(exams, s)[0]?.topic.name : undefined, // too few papers: nothing is "most asked"
        };
      }),
    [pack, exams],
  );

  return (
    <>
      <div className="legend mono" aria-label="Colour key">
        <span>Each square is a topic:</span>
        <span>
          <i style={{ background: HEAT.repeat }} />
          came back in the End Sem
        </span>
        <span>
          <i style={{ background: HEAT.multi }} />
          asked in 2+ exams
        </span>
        <span>
          <i style={{ background: HEAT.once }} />
          asked once
        </span>
      </div>

      <div className="subject-grid">
        {subjects.map(({ s, planet, papers, questions, repeats, top }, i) => (
          <Link key={s.id} href={subjectHref(key, s.id)} className="subj-card">
            <MiniPlanet topics={planet} tint={SUBJECT_COLORS[i % SUBJECT_COLORS.length]} />
            <h3>{s.name}</h3>
            <span className="mono">
              {papers} paper{papers === 1 ? "" : "s"} · {questions} question{questions === 1 ? "" : "s"}
            </span>
            {repeats > 0 && (
              <span className="mono" style={{ color: HEAT.repeat }}>
                {repeats} {repeats === 1 ? "topic" : "topics"} came back in the End Sem
              </span>
            )}
            {top && (
              <span className="subj-top">
                Most asked: <b>{top}</b>
              </span>
            )}
            <span className="subj-go">Open papers →</span>
          </Link>
        ))}
      </div>

      <p className="note">
        Based on {pack.stats.papers} paper{pack.stats.papers === 1 ? "" : "s"}
        {sessions.length > 1
          ? ` from ${sessions.length} years (${[...sessions].reverse().join(", ")})`
          : sessions.length
            ? `: ${inOrder(exams)
                .filter((e) => !isUndated(e))
                .map((e) => `${examName(e)} (${examDate(e.date)})`)
                .join(", ")}`
            : ""}
        {noYearPapers ? `${sessions.length ? ", and" : ","} ${noYearPapers} with no year printed.` : "."}{" "}
        {movedNote(elsewhere)}
        {pack.sources.syllabus
          ? `Units named with help from the ${pack.sources.syllabus.batch} syllabus (old).`
          : "No syllabus was used: units and topics are grouped from the questions themselves."}
      </p>
    </>
  );
}
