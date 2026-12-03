"use client";

import katex from "katex";
import "katex/dist/katex.min.css";

import { splitMath } from "@/lib/math-text";

/** Question text with $...$ (inline) and $$...$$ (display) maths rendered by KaTeX (bundled locally).
 *  `highlight` (search) marks matching words in the plain text; maths is left as it is. */
export function MathText({ text, highlight }: { text: string; highlight?: RegExp }) {
  return (
    <>
      {splitMath(text).map(({ kind, value }, i) => {
        if (kind === "text")
          return <span key={i}>{highlight && value.trim() ? value.split(highlight).map((w, j) => (j % 2 ? <mark key={j}>{w}</mark> : w)) : value}</span>;
        const display = kind === "display";
        return (
          <span
            key={i}
            style={display ? { display: "block", margin: "4px 0" } : undefined}
            dangerouslySetInnerHTML={{ __html: katex.renderToString(value, { throwOnError: false, output: "html", displayMode: display }) }}
          />
        );
      })}
    </>
  );
}

/** A markdown table (as written by the extractor) rendered as a real table (styled by `.q table`). */
export function MarkdownTable({ md }: { md: string }) {
  const rows = md
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l.startsWith("|") && !/^\|[\s:|-]+\|$/.test(l))
    .map((l) => l.replace(/^\||\|$/g, "").split("|").map((c) => c.trim()));
  if (rows.length === 0) return null;
  const [head, ...body] = rows;
  return (
    <div style={{ overflowX: "auto" }}>
      <table>
        <thead>
          <tr>
            {head.map((c, i) => (
              <th key={i}>
                <MathText text={c} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {body.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j}>
                  <MathText text={c} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
