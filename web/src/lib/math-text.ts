/** Question text cut into plain text and maths ($...$ inline, $$...$$ displayed), as the question card shows it.
 *  The card keeps the paper's line breaks (answer options, programs, star patterns: `.qtext`), so a break
 *  between two inline equations stays a break. A displayed equation is a block of its own already: a break
 *  beside it would only add an empty line, so it goes. */
export type MathPart = { kind: "text" | "inline" | "display"; value: string };

const MATH = /(\$\$[^$]+\$\$|\$[^$]+\$)/g;

const isDisplay = (p: string | undefined) => p != null && p.length > 4 && p.startsWith("$$") && p.endsWith("$$");
const isInline = (p: string) => !isDisplay(p) && p.length > 2 && p.startsWith("$") && p.endsWith("$");

export function splitMath(text: string): MathPart[] {
  const raw = text.split(MATH);
  return raw.map((p, i): MathPart => {
    if (isDisplay(p)) return { kind: "display", value: p.slice(2, -2) };
    if (isInline(p)) return { kind: "inline", value: p.slice(1, -1) };
    let t = p;
    if (isDisplay(raw[i - 1])) t = t.replace(/^[ \t]*\r?\n/, "");
    if (isDisplay(raw[i + 1])) t = t.replace(/\r?\n[ \t]*$/, "");
    // Only spaces (around or between pieces of maths): one space, or one line break if it held one.
    if (t.trim() === "") t = t.includes("\n") ? "\n" : " ";
    return { kind: "text", value: t };
  });
}
