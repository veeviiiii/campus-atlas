import Link from "next/link";
import type { ReactNode } from "react";

import { MarkdownTable, MathText } from "./QuestionText";
import { withSection, type CameBack } from "@/lib/papers";
import { pageImageUrl } from "@/lib/paths";
import type { Question } from "@/lib/types";

const REPEAT_LABEL: Record<string, string> = { exact: "word for word", near: "nearly the same", "same-topic": "same topic" };

/** Sub-parts not already spelled out in the question text (the extractor often lists them in both). */
function extraParts(q: Question): string[] {
  const squash = (s: string) =>
    s
      .toLowerCase()
      .replace(/^\s*(\(?[a-z0-9ivx]+[).]\s*)/i, "")
      .replace(/[^a-z0-9]/g, "");
  const text = squash(q.text);
  return (q.sub_parts ?? []).filter((p) => !text.includes(squash(p)));
}

interface Props {
  q: Question;
  collegeId: string;
  examName: Record<string, string>; // exam id -> "MST-2" ("MST-2 2024-25" when the pack has several years)
  examOf: Map<string, string>; // question id -> exam id (for "Repeated from ...")
  sectionOf?: Map<string, string>; // question id -> class section, for questions on a paper of one section ("Section B")
  cameBack?: CameBack;
  number?: number; // position on the paper
  topic?: { name: string; onOpen?: () => void; href?: string }; // a button on the subject page, a link elsewhere
  head?: ReactNode; // where the question is from (search results)
  highlight?: RegExp; // words to <mark> (search results)
}

/** One question as the student sees it: text (maths, tables), marks, repeat badges, original page. */
export default function QuestionCard({ q, collegeId, examName, examOf, sectionOf, cameBack, number, topic, head, highlight }: Props) {
  const parts = extraParts(q);
  const from = (id: string) => {
    const name = examName[examOf.get(id) ?? ""];
    return name ? withSection(name, sectionOf?.get(id)) : "an earlier exam";
  };
  return (
    <div className="q">
      {head && <div className="mono qhead">{head}</div>}
      {(q.repeat_of.length > 0 || cameBack) && (
        <div className="badges">
          {q.repeat_of.map((r) => (
            <span key={r.id} className="badge repeat">
              Repeated from {from(r.id)} · {REPEAT_LABEL[r.type] ?? r.type}
            </span>
          ))}
          {cameBack && (
            <span className="badge repeat">
              Came back in {withSection(examName[cameBack.exam], cameBack.class_section)} · {REPEAT_LABEL[cameBack.type] ?? cameBack.type}
            </span>
          )}
        </div>
      )}
      <p className="qtext">
        {number != null && <b className="qno">Q{number}.</b>}
        <MathText text={q.text} highlight={highlight} />
      </p>
      {parts.length > 0 && (
        <ul className="parts">
          {parts.map((s, i) => (
            <li key={i}>
              <MathText text={s} highlight={highlight} />
            </li>
          ))}
        </ul>
      )}
      {q.has_table && q.table_markdown && <MarkdownTable md={q.table_markdown} />}
      <div className="mono qmeta">
        {q.marks != null && <span>{q.marks} marks</span>}
        {topic?.href && (
          <Link className="linkish" href={topic.href}>
            Topic: {topic.name}
          </Link>
        )}
        {topic && !topic.href && (
          <button type="button" className="linkish" onClick={topic.onOpen}>
            Topic: {topic.name}
          </button>
        )}
        <a href={pageImageUrl(collegeId, q.page_ref)} target="_blank" rel="noreferrer">
          Original page ↗
        </a>
      </div>
    </div>
  );
}
