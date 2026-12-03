/** Question text cut into plain text and maths ($...$ inline, $$...$$ displayed), as the question card shows it.
 *  The card keeps the paper's line breaks and spaces (answer options, programs, star patterns: `.qtext`), so a
 *  break between two inline equations stays a break. A displayed equation is a block of its own already: any
 *  space or break beside it, and at the start or end of the text, would only add an empty line, so it goes. */
export type MathPart = { kind: "text" | "inline" | "display"; value: string };

const MATH = /(\$\$[^$]+\$\$|\$[^$]+\$)/g;

const isDisplay = (p: string | undefined) => p != null && p.length > 4 && p.startsWith("$$") && p.endsWith("$$");
const isInline = (p: string) => !isDisplay(p) && p.length > 2 && p.startsWith("$") && p.endsWith("$");

export function splitMath(text: string): MathPart[] {
  const raw = text.split(MATH);
  const parts: MathPart[] = [];
  raw.forEach((p, i) => {
    if (isDisplay(p)) parts.push({ kind: "display", value: p.slice(2, -2) });
    else if (isInline(p)) parts.push({ kind: "inline", value: p.slice(1, -1) });
    else {
      let t = p;
      if (i === 0 || isDisplay(raw[i - 1])) t = t.replace(/^\s+/, "");
      if (i === raw.length - 1 || isDisplay(raw[i + 1])) t = t.replace(/\s+$/, "");
      // Only spaces between two inline equations: one space, or one line break if it held one.
      if (t !== "" && t.trim() === "") t = t.includes("\n") ? "\n" : " ";
      if (t) parts.push({ kind: "text", value: t });
    }
  });
  return parts;
}
