import assert from "node:assert/strict";
import { test } from "node:test";

import { splitMath } from "../src/lib/math-text";

const show = (text: string) => splitMath(text).map((p) => (p.kind === "text" ? p.value : `<${p.kind}:${p.value}>`)).join("");

test("plain text keeps its line breaks and spaces", () => {
  const stars = "Write a program to print:\n*\n* *\n*   *";
  assert.deepEqual(splitMath(stars), [{ kind: "text", value: stars }]);
});

test("a line break between two inline equations stays a line break", () => {
  assert.equal(
    show("Subject to $x_1 + x_2 \\ge 5$\n$x_1 + 2x_2 \\ge 6$"),
    "Subject to <inline:x_1 + x_2 \\ge 5>\n<inline:x_1 + 2x_2 \\ge 6> ",
  );
  assert.equal(show("$a$ $b$"), " <inline:a> <inline:b> ");
});

test("a displayed equation is its own block: no line break beside it", () => {
  assert.equal(
    show("Find the radius of curvature.\n$$x = a(t + \\sin t)$$\n$$y = a(1 - \\cos t)$$\nat any point."),
    "Find the radius of curvature.<display:x = a(t + \\sin t)> <display:y = a(1 - \\cos t)>at any point.",
  );
});

test("dollars that are not maths stay text", () => {
  assert.deepEqual(splitMath("costs $5"), [{ kind: "text", value: "costs $5" }]);
});
