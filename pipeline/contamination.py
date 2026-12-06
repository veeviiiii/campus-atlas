"""Harness step 6 (contamination check): drop bleed-through from other papers.

Phone photos often capture part of a DIFFERENT exam paper lying underneath, usually at the
bottom edge. Every bottom-of-page or cut-off question is checked against the page photo:
is it printed on the main sheet, or on another sheet visible at the edge?

The first version asked "does this question belong to <subject>?" from the text alone. On the
full run it dropped 6 real questions (e.g. the OOP section of the Programming paper) because
their topic looked "too advanced" for the rest of the paper. The check is now visual and told
not to judge by topic. "Not on the main sheet" -> dropped and logged; unclear -> unsure.

A page with several questions to check is asked about once, with the questions numbered (one call
instead of one per question; it was 40% of a run's model time). Each question still gets its own
verdict; one the answer leaves out, or a page answer that stays invalid, is asked about on its own as
before. A page whose questions were all checked one by one in an earlier run keeps those answers, so
re-running a pack already on the site changes nothing.
"""

from pathlib import Path

from pipeline.providers import light_provider
from pipeline.report import RunReport
from pipeline.validate import Belongs, PageBelongs, ask

BELONGS_PROMPT = """This is a phone photo of a page from a university "{subject}" exam paper.
Phone photos sometimes also capture part of a DIFFERENT sheet of paper lying underneath or beside it, usually at an edge of the photo (a fragment of another exam).

This text was read from the photo ({where}):
"{text}"

Is this text printed on the main "{subject}" paper as one of its own questions, or on a different sheet visible at the edge of the photo?
Judge ONLY by what you can see: is it on the same sheet, with the same layout, font and numbering as the paper's other questions?
Do NOT judge by topic. Exam papers often include advanced or unexpected topics.

Reply with JSON only: {{"on_main_paper": true or false, "likely_subject": "<subject of the other sheet, or null>", "reason": "<one short sentence about the visual evidence>"}}"""


def needs_check(q: dict) -> bool:
    return q["position_on_page"] == "bottom" or q["looks_cut_off"]


def is_partial(text: str) -> bool:
    """The extractor writes '...' where it could not read the text."""
    return "..." in text or "…" in text


PAGE_PROMPT = """This is a phone photo of a page from a university "{subject}" exam paper.
Phone photos sometimes also capture part of a DIFFERENT sheet of paper lying underneath or beside it, usually at an edge of the photo (a fragment of another exam).

These {k} pieces of text were read from the photo:
{items}

For EACH piece: is it printed on the main "{subject}" paper as one of its own questions, or on a different sheet visible at the edge of the photo?
Judge ONLY by what you can see: is it on the same sheet, with the same layout, font and numbering as the paper's other questions?
Do NOT judge by topic. Exam papers often include advanced or unexpected topics.

Reply with JSON only, one entry for each number from 1 to {k}:
{{"items": [{{"n": 1, "on_main_paper": true or false, "likely_subject": "<subject of the other sheet, or null>", "reason": "<one short sentence about the visual evidence>"}}]}}"""


def _where(q: dict) -> str:
    if q["looks_cut_off"] and q["position_on_page"] == "bottom":
        return "near the bottom of the page, partly cut off"
    return "near the bottom of the page" if q["position_on_page"] == "bottom" else "partly cut off"


def _one_prompt(q: dict, subject: str) -> str:
    return BELONGS_PROMPT.format(subject=subject, where=_where(q), text=q["text"])


def _ask_one(q: dict, subject: str, image: Path, report: RunReport) -> Belongs | None:
    """One question on its own (the check as it always was). None: no valid answer, already sent to unsure."""
    res, err, retried = ask(light_provider(), _one_prompt(q, subject), [image], Belongs, "contamination")
    if retried:
        report.add("retries", page_ref=q["page_ref"], step="contamination", error=err or "invalid JSON", fixed=err is None)
    if res is None or err:
        report.add("unsure", page_ref=q["page_ref"], step="contamination", error=err or "no answer", raw=q["text"])
        return None
    return res


def _ask_page(qs: list[dict], subject: str, image: Path, report: RunReport) -> dict[int, Belongs]:
    """Every question of one page in one call: index in `qs` -> its verdict. Any it leaves out are not in it."""
    items = "\n".join(f'{n}. ({_where(q)}) "{q["text"]}"' for n, q in enumerate(qs, start=1))
    prompt = PAGE_PROMPT.format(subject=subject, k=len(qs), items=items)

    def one_each(v: PageBelongs) -> str | None:
        ns = sorted(x.n for x in v.items)
        return None if ns == list(range(1, len(qs) + 1)) else f"expected one entry for each of 1..{len(qs)}, got numbers {ns}"

    res, err, retried = ask(light_provider(), prompt, [image], PageBelongs, "contamination", one_each)
    if retried:
        report.add("retries", page_ref=qs[0]["page_ref"], step="contamination", error=err or "invalid JSON", fixed=err is None)
    if res is None:
        return {}
    got: dict[int, Belongs] = {}
    for x in res.items:  # still usable when a number is missing or twice: those are asked about on their own
        if 1 <= x.n <= len(qs) and sum(y.n == x.n for y in res.items) == 1:
            got[x.n - 1] = Belongs(on_main_paper=x.on_main_paper, likely_subject=x.likely_subject, reason=x.reason)
    return got


def check_paper(questions: list[dict], subject: str, page_images: dict[str, Path], report: RunReport) -> list[dict]:
    """Return the questions that stay; drop (and log) bleed-through; send unclear ones to unsure."""
    verdicts: dict[int, Belongs | None] = {}  # index in `questions` -> verdict (None: sent to unsure)
    by_page: dict[str, list[int]] = {}
    for i, q in enumerate(questions):
        if needs_check(q):
            by_page.setdefault(q["page_ref"], []).append(i)
    p = light_provider()
    for ref, idx in by_page.items():
        image = page_images[ref]
        qs = [questions[i] for i in idx]
        got: dict[int, Belongs] = {}
        if len(qs) > 1 and not all(p.is_cached(_one_prompt(q, subject), [image]) for q in qs):
            got = _ask_page(qs, subject, image, report)
        for k, i in enumerate(idx):
            verdicts[i] = got[k] if k in got else _ask_one(questions[i], subject, image, report)

    kept = []
    for i, q in enumerate(questions):
        if i not in verdicts:
            kept.append({**q, "contamination_checked": False})
            continue
        res = verdicts[i]
        if res is None:
            continue
        if res.on_main_paper and q["looks_cut_off"] and is_partial(q["text"]):
            # On the main sheet but only partly readable: we cannot say what it asks.
            report.add("unsure", page_ref=q["page_ref"], step="contamination", error="cut off and only partly readable", raw=q["text"])
        elif res.on_main_paper:
            kept.append({**q, "contamination_checked": True})
        else:
            report.add("dropped", page_ref=q["page_ref"], text=q["text"], likely_subject=res.likely_subject, reason=res.reason)
    return kept
