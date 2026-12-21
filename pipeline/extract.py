"""Harness steps 2-4: orient each page, read its header, extract the questions of each paper."""

import os
from pathlib import Path

from PIL import Image

from pipeline.manifest import PageInfo, Paper, exam_kind, exam_name, match_exam, match_subject, subject_name
from pipeline.providers import answered_by, backup_provider, get_provider, light_provider
from pipeline.report import RunReport
from pipeline.second_read import compare, vote
from pipeline.validate import Extraction, Header, Orientation, Question, ask, validate_items


ORIENT_PROMPT = """This is a phone photo of one page of a printed exam paper.
Which way is the printed text facing?
Reply with JSON only: {"rotation": R}
R is how many degrees the image must be rotated CLOCKWISE so the printed text reads normally:
0 (already upright), 90, 180 (upside down) or 270."""

HEADER_PROMPT = """This is a phone photo of one page of a university exam paper.
Read only the PRINTED header at the top of the paper. Ignore handwriting and any other paper visible at the edges.
Reply with JSON only:
{"has_header": true or false,
 "exam_title": "<exam name exactly as printed, e.g. 'Mid Semester -1 Test', 'TEST-II', 'Semester End Examination'> or null",
 "subject_name": "<subject exactly as printed> or null",
 "course_code": "<course code as printed> or null",
 "date": "<date as printed> or null",
 "semester": "<semester as printed> or null",
 "max_marks": <number or null>}
If the page has no header (it continues a previous page), set has_header to false and everything else to null."""

EXTRACT_PROMPT = """These {n} image(s) are phone photos of a university exam paper, in page order.
Subject: "{subject}". Exam: "{exam}".

Extract EVERY question printed on the page(s).

Rules:
- One item per independently answerable question. If a question has parts (a), (b) that ask about different things, make each part its own item. Each alternative of an OR choice is its own item with "is_or_choice": true.
- Small listed parts that belong to one ask (e.g. "Write short notes on (i) X (ii) Y") stay in one item; put them in "sub_parts".
- Copy the wording as printed (fix only obvious misreadings). Ignore handwritten ticks, marks and renumbering.
- Write all mathematics in LaTeX inside $...$, e.g. $\\sum_{{n=1}}^{{\\infty}} \\frac{{1}}{{n^2}}$.
- If a question includes a data table, set "has_table": true and copy the table as a markdown table in "table_markdown".
- "marks": marks for this item if printed or given by a section rule (e.g. "each question carries 5 marks"), else null.
- "position_on_page": "top", "middle" or "bottom" third of its page.
- "page": 1-based index of the image the item is on.
- "looks_cut_off": true if the item is partly outside the photo or hidden, or looks like a fragment of a DIFFERENT paper lying underneath (often at the bottom edge). Do not skip such fragments; include them with "looks_cut_off": true. Another check decides.
- "label": the question number as printed (e.g. "Q2(b)"), or null. "section": section as printed, or null.

Reply with JSON only, no commentary:
{{"questions": [{{"label": null, "section": null, "text": "...", "marks": null, "sub_parts": [], "has_table": false, "table_markdown": null, "is_or_choice": false, "position_on_page": "top", "page": 1, "looks_cut_off": false}}]}}"""


def orient_page(page: PageInfo, report: RunReport, work: Path) -> Path:
    """Step 2: ask which way the page faces; rotate with Pillow. A rotation in the manifest is used as it
    is, with no model call: it wins anyway, and the intake desk writes rotation: 0 on every page of the
    PDFs it makes, because it has already turned each page the way the maintainer set (the desk's own
    page reading suggests the turn). Of 120 orient answers, 118 said 0; the one time a manifest and the
    model disagreed, the model was wrong."""
    src = work / "pages" / f"{page.stem}.png"
    if page.rotation is not None:
        rot = page.rotation
    else:
        res, err, retried = ask(light_provider(), ORIENT_PROMPT, [src], Orientation, "orient")
        if retried:
            report.add("retries", page_ref=page.ref, step="orient", error=err or "invalid JSON", fixed=res is not None and err is None)
        ai_rot = res.rotation if res and err is None else None
        if ai_rot is None:
            report.add("unsure", page_ref=page.ref, step="orient", error=err or "no answer", raw="")
        rot = ai_rot or 0

    (work / "oriented").mkdir(parents=True, exist_ok=True)
    out = work / "oriented" / f"{page.stem}.png"
    Image.open(src).rotate(-rot, expand=True).save(out)  # PIL rotates counter-clockwise
    report.add("pages", page_ref=page.ref, rotation=rot)
    return out


def read_header(page: PageInfo, image: Path, m: dict, report: RunReport) -> Header | None:
    """Step 3: read exam type, subject, code, date. The manifest overrides; disagreements are logged."""
    res, err, retried = ask(light_provider(), HEADER_PROMPT, [image], Header, "header")
    if retried:
        report.add("retries", page_ref=page.ref, step="header", error=err or "invalid JSON", fixed=err is None)
    if res is None or err:
        report.add("unsure", page_ref=page.ref, step="header", error=err or "no answer", raw="")
        return None
    ai_subject = match_subject(m, res.subject_name)
    ai_exam = match_exam(res.exam_title)
    with report._lock:
        rec = next(x for x in report.pages if x["page_ref"] == page.ref)
        rec.update(header_subject=res.subject_name, header_exam=res.exam_title, header_code=res.course_code)
    if res.has_header:
        if ai_subject != page.subject:
            report.add("disagreements", page_ref=page.ref, field="subject", ai=f"{res.subject_name!r} -> {ai_subject}", manifest=page.subject)
        if ai_exam != exam_kind(page.exam):
            report.add("disagreements", page_ref=page.ref, field="exam", ai=f"{res.exam_title!r} -> {ai_exam}", manifest=page.exam)
    elif not page.continues_previous:
        report.add("disagreements", page_ref=page.ref, field="header", ai="no header found", manifest="first page of a paper")
    return res


PAGE_NOTE = "\n\nNote: this image is page {k} of {n} of the same paper. It may start or end in the middle of a question."


# Off for a manifest that pins its models (build_pack): those pages were read once and checked by hand.
SECOND_READING = True


def second_reader_ids() -> list[str]:
    """Who may read a page again, in order: SECOND_READER_ID, then MODEL_ID and FALLBACK_MODEL_ID (the
    one that gave the first reading is skipped). Empty without SECOND_READER_ID: no second reading."""
    first = os.environ.get("SECOND_READER_ID", "").strip()
    if not first:
        return []
    return list(dict.fromkeys(x for x in (first, os.environ.get("MODEL_ID", ""), os.environ.get("FALLBACK_MODEL_ID", "")) if x))


# Tries per page for the arbiter. Google counts a failed try ("high demand", 503) against a free daily
# quota too: with 6 tries a page, 4 pages used up 3.5 Flash's 20 a day on 21 Dec 2026 without one answer.
# A page it could not read waits in unsure for the next run.
ARBITER_ATTEMPTS = 1


def _read(model: str, prompt: str, images: list[Path], check, step: str, attempts: int = 0) -> tuple[list[dict] | None, str | None]:
    """One reading by exactly this model (no fallback, no backup): the questions as dicts, or the error.
    "backup" is the backup service's model (BACKUP_MODEL_ID, e.g. Gemma 4 on Cloudflare)."""
    if model == "backup":
        provider = backup_provider()
        if provider is None:
            return None, "TIEBREAKER_ID is backup, but BACKUP_* is not set"
    else:
        provider = get_provider(model, fallback="", backup=False, attempts=attempts)
    res, err, _ = ask(provider, prompt, images, Extraction, step, check)
    return (res.questions, None) if res is not None and err is None else (None, err or "no answer")


def _read_again(good: list[Question], prompt: str, images: list[Path], check, max_marks: float | None, n: int,
                ref: str, report: RunReport) -> list[Question]:
    """Second reading (pipeline/second_read.py): another model reads the page; where the two differ,
    TIEBREAKER_ID reads it and a question two of the three give the same is taken; what is still open,
    ARBITER_MODEL_ID reads and its reading of the page is used; when it cannot, the open questions go to
    unsure with both readings (a later run settles them from the cache)."""
    first = answered_by()
    second, theirs, err = "", None, "no second reader"
    for model in (x for x in second_reader_ids() if x != first):
        theirs, err = _read(model, prompt, images, check, "second-read")
        if theirs is not None:
            second = model
            break
    record = {"page_ref": ref, "first": first, "second": second or None, "questions": len(good)}
    if theirs is None:
        report.add("second_reads", **record, result="read once", error=(err or "")[:200])
        return good
    other, _ = validate_items(theirs, max_marks, n)
    mine = [q.model_dump() for q in good]
    c = compare(mine, [q.model_dump() for q in other])
    if c.same:
        for i, j in c.agreed:  # marks one reading took from a section heading
            if i in c.marks_from_second:
                good[i] = good[i].model_copy(update={"marks": other[j].marks})
        report.add("second_reads", **record, result="agreed", marks_from_second=len(c.marks_from_second))
        return good

    # A third reading: two of three decide (its free allowance is large; Flash's 20 a day are kept for
    # what all three read differently).
    tiebreaker, v, terr = os.environ.get("TIEBREAKER_ID", "").strip(), None, ""
    if tiebreaker and tiebreaker not in (first, second):
        third, terr = _read(tiebreaker, prompt, images, check, "tiebreak")
        if third is not None:
            v = vote(mine, [q.model_dump() for q in other], [q.model_dump() for q in validate_items(third, max_marks, n)[0]], c)
            record["tiebreaker"] = answered_by() if tiebreaker == "backup" else tiebreaker
            record["voted"] = v.decided
        else:
            terr = f"; the tie-breaker {tiebreaker} could not be asked: {terr}"[:300]
    if v is not None and not v.open and not v.open_second:
        report.add("second_reads", **record, result="voted", disputed=len(c.disputed) + len(c.only_second))
        return _voted(good, other, c, v)

    arbiter = os.environ.get("ARBITER_MODEL_ID", "").strip()
    if arbiter and arbiter not in (first, second):
        settled, aerr = _read(arbiter, prompt, images, check, "arbiter", attempts=ARBITER_ATTEMPTS)
        if settled is not None:
            final, bad = validate_items(settled, max_marks, n)
            for raw, e in bad:
                report.add("unsure", page_ref=ref, step="validate", error=e, raw=raw.get("text", raw))
            report.add("second_reads", **record, result="settled", arbiter=arbiter, disputed=len(c.disputed) + len(c.only_second))
            return final
        err = f"{arbiter} could not be asked: {aerr}"
    else:
        err = "no ARBITER_MODEL_ID to settle it" if not arbiter else f"ARBITER_MODEL_ID {arbiter} gave a reading already"
    if v is None:
        v = vote(mine, [q.model_dump() for q in other], [], c)  # no third reading: every difference is open
        err += terr
    else:
        err = f"the tie-breaker {record['tiebreaker']} read it a third way; {err}"
    for i, j in v.open:
        report.add("unsure", page_ref=ref, step="second-read", error=f"{first} and {second} read this differently; {err}",
                   raw=good[i].text, second_reading=other[j].text if j is not None else None)
    for j in v.open_second:
        report.add("unsure", page_ref=ref, step="second-read", error=f"only {second} read this question; {err}", raw=other[j].text)
    report.add("second_reads", **record, result="unsettled", disputed=len(v.open) + len(v.open_second), error=err[:200])
    return _voted(good, other, c, v)


def _voted(good: list[Question], other: list[Question], c, v) -> list[Question]:
    """The questions kept after a second reading and a vote, in the order they are printed: the agreed
    ones, and those two of three readings gave the same. Open ones are left out (they are in unsure)."""
    take = {i: good[i].model_copy(update={"marks": other[j].marks}) if i in c.marks_from_second else good[i] for i, j in c.agreed}
    take |= {i: good[i] for i in v.from_first}
    j_of = dict(c.agreed) | {i: j for i, j in c.disputed if j is not None}
    keyed, last = [], -1.0
    for i in range(len(good)):  # the first reading's order, placed by the second's where it has the question
        last = float(j_of[i]) if j_of.get(i) is not None else last + 0.001
        if i in take:
            keyed.append((last, 0, take[i]))
    for j in v.from_second:
        keyed.append((float(j), 1, other[j]))
    return [q for _, _, q in sorted(keyed, key=lambda x: (x[0], x[1]))]


def _extract_once(paper: Paper, images: list[Path], note: str, ref: str, max_marks: float | None, m: dict, report: RunReport) -> tuple[list[Question], bool]:
    prompt = EXTRACT_PROMPT.format(n=len(images), subject=subject_name(m, paper.subject), exam=exam_name(m, paper.exam)) + note
    n = len(paper.pages)  # one page of a longer paper may be numbered "page k of n"; extract_paper renumbers it

    def check(ex: Extraction) -> str | None:
        _, bad = validate_items(ex.questions, max_marks, n)
        return "; ".join(f"item {ex.questions.index(raw)}: {e}" for raw, e in bad) or None

    res, err, retried = ask(get_provider(), prompt, images, Extraction, "extract", check)
    if retried:
        report.add("retries", page_ref=ref, step="extract", error=err or "first reply invalid", fixed=err is None)
    if res is None:
        report.add("unsure", page_ref=ref, step="extract", error=err or "no answer", raw="whole page(s)")
        return [], retried

    good, bad = validate_items(res.questions, max_marks, n)
    for raw, e in bad:
        report.add("unsure", page_ref=ref, step="validate", error=e, raw=raw.get("text", raw))
    if SECOND_READING and good:
        good = _read_again(good, prompt, images, check, max_marks, n, ref, report)
    return good, retried


def extract_paper(paper: Paper, images: list[Path], max_marks: float | None, m: dict, report: RunReport) -> list[dict]:
    """Steps 4-5: extract questions from all pages of one paper, validate each, retry once, unsure the rest.

    Multi-page papers are read one page at a time and merged (one big request with several photos
    kept failing on the API).
    """
    if len(images) == 1:
        good, retried = _extract_once(paper, images, "", paper.ref, max_marks, m, report)
    else:
        good, retried = [], False
        for k, (img, page) in enumerate(zip(images, paper.pages), start=1):
            qs, r = _extract_once(paper, [img], PAGE_NOTE.format(k=k, n=len(images)), page.ref, max_marks, m, report)
            good += [q.model_copy(update={"page": k}) for q in qs]
            retried = retried or r

    # Ids: <subject>-<exam>-q<N>, and <subject>-<exam>-<letter>-q<N> (x-end-b-q1) for a class section other
    # than A, so the ids of a sitting's Section A paper (or its only paper) never move when a Section B
    # paper is added. N starts at 1 on each paper.
    s = paper.class_section
    stem = f"{paper.subject}-{paper.exam}" + (f"-{s.lower()}" if s and s != "A" else "")
    out = []
    for i, q in enumerate(sorted(good, key=lambda q: q.page), start=1):
        pg = paper.pages[q.page - 1]
        out.append({
            "id": f"{stem}-q{i}",
            "exam": paper.exam,
            **({"class_section": s} if s else {}),
            **q.model_dump(),
            "page_ref": pg.ref,
            "extract_retried": retried,
        })
    return out
