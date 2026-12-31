"""Harness step 5 (validate): every AI output is JSON checked by pydantic.

Invalid -> retry once with the validation error in the prompt; still invalid -> the caller
puts it on the unsure list. Nothing is silently dropped.
"""

import json
import re
from typing import Any, Callable, Literal, TypeVar

from pydantic import BaseModel, Field, ValidationError, field_validator

from pipeline.providers import Provider

MIN_TEXT_LEN = 8
MARKS_SUM = re.compile(r"\s*\d+(\.\d+)?(\s*\+\s*\d+(\.\d+)?)+\s*")  # "1+5", "2 + 2 + 2", "2.5+2.5"

RETRY_SUFFIX = (
    "\n\nYour previous reply was not valid: {error}\n"
    "Reply again with corrected JSON only, no commentary."
)


class Orientation(BaseModel):
    rotation: Literal[0, 90, 180, 270]


class Header(BaseModel):
    has_header: bool
    exam_title: str | None = None
    subject_name: str | None = None
    course_code: str | None = None
    date: str | None = None
    semester: str | None = None
    max_marks: float | None = None


SUP_SUB = re.compile(r"<(sup|sub)>([^<>$]{1,40})</\1>", re.I)
BR = re.compile(r"<br\s*/?>", re.I)


def no_html(s: str) -> str:
    """HTML some models write in a question: "2<sup>nd</sup>" becomes 2$^{\\text{nd}}$, "H<sub>2</sub>O" H$_{2}$O
    (rendered as maths, as printed), "<br>" a space. Only whole <sup>/<sub> pairs and <br>: "a<b<c" in code
    stays as it is."""
    def maths(m: re.Match) -> str:
        mark, inner = ("^" if m[1].lower() == "sup" else "_"), m[2].strip()
        return f"${mark}{{\\text{{{inner}}}}}$" if re.search(r"[A-Za-z]{2}", inner) else f"${mark}{{{inner}}}$"

    return BR.sub(" ", SUP_SUB.sub(maths, s))


class Question(BaseModel):
    label: str | None = None  # as printed; never used for matching
    section: str | None = None
    text: str
    marks: float | None = None
    sub_parts: list[str] = Field(default_factory=list)
    has_table: bool = False
    table_markdown: str | None = None
    is_or_choice: bool = False
    position_on_page: Literal["top", "middle", "bottom"]
    page: int = 1
    looks_cut_off: bool = False

    @field_validator("text")
    @classmethod
    def text_long_enough(cls, v: str) -> str:
        v = no_html(v).strip()
        if len(v) < MIN_TEXT_LEN:
            raise ValueError(f"text too short ({len(v)} chars)")
        return v

    # Two slips behind many re-reads of a page (each re-read costs 2-4 minutes), fixed here only where
    # nothing is lost: marks added up, and a part object that is nothing but its text. A part with marks
    # or a table of its own is left as it is: the re-read splits such parts into questions of their own.
    @field_validator("marks", mode="before")
    @classmethod
    def marks_added_up(cls, v: Any) -> Any:
        """Marks printed per part, "1+5" or "2 + 2 + 2", are the item's marks added up."""
        if isinstance(v, str) and MARKS_SUM.fullmatch(v):
            return sum(float(x) for x in v.split("+"))
        return v

    @field_validator("sub_parts", mode="before")
    @classmethod
    def parts_as_text(cls, v: Any) -> Any:
        """A part given as {"text": ...} (its other fields empty) is its text."""
        def only_text(x: Any) -> bool:
            return isinstance(x, dict) and isinstance(x.get("text"), str) and not any(w for k, w in x.items() if k != "text")

        if isinstance(v, list):
            return [no_html(x) if isinstance(x, str) else x for x in (x["text"] if only_text(x) else x for x in v)]
        return v

    @field_validator("table_markdown")
    @classmethod
    def table_without_html(cls, v: str | None) -> str | None:
        return no_html(v) if v else v


class Extraction(BaseModel):
    questions: list[dict[str, Any]]  # each item is checked separately with Question


class Belongs(BaseModel):
    on_main_paper: bool
    likely_subject: str | None = None
    reason: str = ""


class ItemBelongs(Belongs):
    n: int  # which of the page's numbered questions


class PageBelongs(BaseModel):
    items: list[ItemBelongs]


M = TypeVar("M", bound=BaseModel)


def parse_json(text: str) -> Any:
    """Parse a model reply that should be JSON, tolerating ```json fences or stray prose."""
    t = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text.strip())
    try:
        return _loads(t)
    except json.JSONDecodeError:
        start, end = t.find("{"), t.rfind("}")
        if start != -1 and end > start:
            return _loads(t[start : end + 1])
        raise


# LaTeX commands whose first letter makes a valid JSON escape: written with one backslash, "\\frac" would be
# read as a form feed and "rac", "\\bar" as a backspace and "ar", "\\right" as a carriage return and "ight".
# Only whole command names (not followed by a letter), and none a plain line break could start ("\\ni)").
LATEX_JSON_ESCAPE = re.compile(
    r"(?<!\\)((?:\\\\)*)\\(?=(?:b(?:ar|eta|egin|inom|ig[lr]?|mod|ot|oxed|ullet|f|ackslash)|f(?:rac|orall|lat)"
    r"|n(?:eq?|abla|eg|ot(?:in)?|leq|geq|mid|exists|ewline)|r(?:ight(?:arrow)?|ho|angle|m|ceil|floor)"
    r"|t(?:heta|imes|ext(?:bf|it|rm)?|au|anh?|op|riangle|ilde|herefore|frac|extstyle))(?![A-Za-z]))"
)
# Off for a manifest that pins its models (build_pack): those packs were built and checked by hand before
# this repair, and must come out of the cache as they were (a repaired question would change the prompt
# that grouped its subject).
REPAIR_LATEX = True


def _loads(t: str) -> Any:
    """json.loads, but a LaTeX backslash the model forgot to double ("\\{", "\\s", "\\frac") is read as itself.
    Only backslashes that are not a JSON escape, or begin a LaTeX command (LATEX_JSON_ESCAPE), are touched;
    the result is still schema-checked."""
    if REPAIR_LATEX:
        t = LATEX_JSON_ESCAPE.sub(lambda m: m[1] + "\\\\", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError as e:
        if not e.msg.startswith("Invalid \\escape"):
            raise
        return json.loads(re.sub(r"\\(.)", lambda m: m[0] if m[1] in '"\\/bfnrtu' else "\\\\" + m[1], t, flags=re.S))


def _check(reply: str, model_cls: type[M], extra: Callable[[M], str | None] | None) -> tuple[M | None, str | None]:
    try:
        data = parse_json(reply)
        if model_cls is Extraction and isinstance(data, list):  # the questions without {"questions": ...} round them
            data = {"questions": data}  # (3.5 Flash, 24 Dec 2026); each one is still checked on its own
        value = model_cls.model_validate(data)
    except (json.JSONDecodeError, ValidationError) as e:
        return None, str(e).replace("\n", " ")[:600]
    return value, (extra(value) if extra else None)


def ask(
    provider: Provider,
    prompt: str,
    images: list,
    model_cls: type[M],
    step: str,
    extra_check: Callable[[M], str | None] | None = None,
) -> tuple[M | None, str | None, bool]:
    """Ask for JSON, validate, retry once with the error.

    Returns (value, error, retried). value is the parsed object whenever the schema passed,
    even if extra_check still failed (so callers can keep the good parts).
    """
    try:
        value, err = _check(provider.generate(prompt, images, step), model_cls, extra_check)
    except RuntimeError as e:  # model unreachable after all retries -> caller sends it to unsure
        return None, str(e)[:300], False
    if err is None:
        return value, None, False
    try:
        retry_reply = provider.generate(prompt + RETRY_SUFFIX.format(error=err), images, step + ":retry")
    except RuntimeError:
        return value, err, True
    retry_value, retry_err = _check(retry_reply, model_cls, extra_check)
    if retry_value is None and value is not None:
        return value, err, True  # the retry broke the schema; keep the first parse
    return retry_value, retry_err, True


def validate_items(items: list[dict], max_marks: float | None, n_pages: int) -> tuple[list[Question], list[tuple[dict, str]]]:
    """Check each extracted question: schema, text length, marks plausible for the paper, page index."""
    good, bad = [], []
    for raw in items:
        try:
            q = Question.model_validate(raw)
        except ValidationError as e:
            bad.append((raw, str(e).replace("\n", " ")[:300]))
            continue
        if q.marks is not None and (q.marks <= 0 or (max_marks and q.marks > max_marks)):
            bad.append((raw, f"marks {q.marks} not plausible for a paper of {max_marks}"))
        elif not 1 <= q.page <= n_pages:
            bad.append((raw, f"page {q.page} outside 1..{n_pages}"))
        else:
            good.append(q)
    return good, bad
