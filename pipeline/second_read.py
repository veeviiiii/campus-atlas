"""Second reading: a page read by two different models, compared question by question.

The Flash-Lite models misread about 3 questions in 131 (20 Dec 2026: an infinity sign as alpha, a row
of stars as dashes, a missed question), and two different models rarely make the same slip. So each page
is read again by another model; where the two readings say the same thing the page stands, and where they
differ a stronger model (ARBITER_MODEL_ID) reads the page and its reading is used. When it cannot be asked
(its free quota for the day is used up), the questions the readers disagree on go to the unsure list with
both readings, and a later run settles them from the cache.

"The same thing" ignores how it is written (LaTeX or Unicode, $ or $$, table borders, spacing, part
labels, a marks note such as "(2.5+2.5)") and nothing that is read: words, digits, decimal points,
symbols, operators and marks must all match.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

# Unicode and LaTeX spellings of one symbol become one word.
SYMBOLS = {
    "∞": "infty", "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "Δ": "delta", "θ": "theta",
    "λ": "lambda", "μ": "mu", "π": "pi", "σ": "sigma", "Σ": "sum", "∑": "sum", "ρ": "rho", "φ": "phi",
    "ω": "omega", "ε": "epsilon", "τ": "tau", "η": "eta", "≤": "le", "⩽": "le", "≥": "ge", "⩾": "ge",
    "≠": "ne", "×": "times", "÷": "div", "∫": "int", "√": "sqrt", "∂": "partial", "→": "to", "∈": "in",
    "±": "pm", "°": "circ", "∇": "nabla", "·": ".", "−": "-", "–": "-", "—": "-", "…": "...",
}
LATEX_SAME = {"leq": "le", "geq": "ge", "neq": "ne", "rightarrow": "to", "ldots": "...", "dots": "...",
              "cdots": "...", "cdot": ".", "varepsilon": "epsilon", "varphi": "phi", "infin": "infty"}
# Commands that only say how something looks.
LATEX_LOOK = ("text", "textbf", "textit", "textrm", "mathrm", "mathbf", "mathit", "mathcal", "operatorname",
              "hat", "vec", "bar", "overline", "left", "right", "big", "bigl", "bigr", "Big", "displaystyle",
              "quad", "qquad", "begin", "end", "aligned", "array", "limits", "tfrac", "dfrac")
MARKS_NOTE = re.compile(r"\(\s*\d+(?:\.\d+)?(?:\s*[+x×*]\s*\d+(?:\.\d+)?)+\s*(?:marks?)?\s*\)|\(\s*\d+(?:\.\d+)?\s*marks?\s*\)", re.I)
LABEL = re.compile(r"^\s*(?:q\.?\s*)?\(?(?:[a-h]|[ivx]{1,4}|\d{1,2})[).:]\s+", re.I)


def canon(s: str) -> str:
    """What a piece of question text says, without how it is written."""
    s = s or ""
    for u, w in SYMBOLS.items():
        s = s.replace(u, f" {w} " if len(w) > 1 else w)
    s = re.sub(r"\\([%$&#_()])", r"\1", s)  # \% is %; \( \) are maths brackets, gone below with ( )
    s = re.sub(r"\\[\[\]]", " ", s)  # \[ \] display maths
    s = re.sub(r"(?<=\d)\s*[xX]\s*(?=\d)", " times ", s)  # 2x2, as the 2 \times 2 another reader writes
    s = re.sub(r"\\begin\{\w+\*?\}(?:\{[lcr|]*\})?|\\end\{\w+\*?\}", " ", s)  # and an array's {lrll}
    s = re.sub(r"\s*\\cdot\s*", ".", s)  # 1 \cdot 2, as the 1.2 or 1·2 another reader writes
    s = re.sub(r"\\\\|\\[,;:! ]|\\n(?![A-Za-z])", " ", s)  # a LaTeX line break, a space, a "\n" written out
    s = re.sub(r"\\([A-Za-z]+)", lambda m: " " + LATEX_SAME.get(m[1], "" if m[1] in LATEX_LOOK else m[1]) + " ", s)
    s = re.sub(r"\*\*([^*\n]+?)\*\*", r"\1", s)  # **bold** (stars that are text, as in a star pattern, stay)
    s = MARKS_NOTE.sub(" ", s)
    s = re.sub(r"^\s*\|?[\s:|-]+\|?\s*$", " ", s, flags=re.M)  # a table's |---|:---| row
    s = s.lower()
    s = re.sub(r"(?<!\d)\.|\.(?!\d)", "", s)  # full stops and dots; a decimal point (8.7) stays
    s = re.sub(r"[\s$|{}()&~,;:'\"`‘’“”]", "", s)  # and round brackets, which one reader adds round a list
    return s.replace("_", "").replace("^", "")


def question_canon(q: dict) -> str:
    parts = [q.get("text") or "", *(q.get("sub_parts") or [])]
    return "".join(canon(LABEL.sub("", p)) for p in parts) + canon(q.get("table_markdown") or "")


def _marks(q: dict) -> float | None:
    m = q.get("marks")
    return float(m) if m is not None else None


@dataclass
class Comparison:
    agreed: list[tuple[int, int]] = field(default_factory=list)  # (first's index, second's index) that say the same
    marks_from_second: list[int] = field(default_factory=list)  # agreed, but only the second reading gave the marks
    disputed: list[tuple[int, int | None]] = field(default_factory=list)  # (first's index, closest of the second's or None)
    only_second: list[int] = field(default_factory=list)  # the second reading's questions the first has nothing like

    @property
    def same(self) -> bool:
        return not self.disputed and not self.only_second


def compare(first: list[dict], second: list[dict]) -> Comparison:
    """Question by question: a question of the first reading is confirmed when the second has one that
    says exactly the same thing with the same marks. Questions split differently (one with parts against
    several) are not confirmed: the arbiter reads such a page.

    Marks given by one reading only (the other gave none) do not make a dispute: on the pages checked by
    hand that was always a mark printed once for a whole section ("Attempt any five, 5 x 10"), which one
    reader applied and the other did not. Two different numbers do."""
    out = Comparison()
    a = [question_canon(q) for q in first]
    b = [question_canon(q) for q in second]
    used: set[int] = set()
    for i, (ca, qa) in enumerate(zip(a, first)):
        same = [j for j, cb in enumerate(b) if j not in used and cb == ca]
        j = next((j for j in same if _marks(second[j]) == _marks(qa)), None)
        if j is None:
            j = next((j for j in same if None in (_marks(second[j]), _marks(qa))), None)
        if j is not None:
            used.add(j)
            out.agreed.append((i, j))
            if _marks(qa) is None and _marks(second[j]) is not None:
                out.marks_from_second.append(i)
            continue
        best = max(((SequenceMatcher(None, ca, cb, autojunk=False).ratio(), j) for j, cb in enumerate(b) if j not in used), default=(0.0, None))
        out.disputed.append((i, best[1] if best[0] >= 0.5 else None))
    near = {j for _, j in out.disputed if j is not None}
    out.only_second = [j for j in range(len(b)) if j not in used and j not in near]
    return out
