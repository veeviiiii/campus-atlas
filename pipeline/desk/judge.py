"""What the desk works out about subjects once the pages are read, so fewer papers wait for the maintainer.

Three things, each only ever a suggestion with a note saying how it was reached:

1. The same subject under another name. A paper prints "Numerical Methods" and the semester has
   "Numerical Analysis": the model is asked, in words only, whether they are one subject. Two names
   that both have a paper in one sitting (the same test of the same year) are never one subject, and
   neither are two parts of a series ("Mathematics II", "Mathematics III"); those are not even asked.
2. A subject that is not printed. The model is shown how the paper's questions begin and the
   semester's subjects, each with how some of its own questions begin, and names the one it is for.
   Subjects that already have a paper in that sitting are left out.
3. One paper photographed twice (no model): two parts whose questions begin the same way. The copy
   that prints less is suggested Skip, so the one that prints the year stays.

Where a sitting has a paper per class section ("Section-A", "Section-B"), each section's paper is its own
place in the sitting: a subject with a Section A paper in a test can still be the subject of that test's
Section B paper, and two papers that print different sections are never one paper photographed twice.
A paper whose section is not known counts as any of them, as before.

The answers are kept in desk-decisions.json (`judged`) and, like every model answer, in
data/work/cache. Nothing here decides anything: suggest.py shows it and the maintainer accepts it.
"""

import difflib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from pydantic import BaseModel

from pipeline.desk.decisions import PASSED_OVER, SECOND_PHOTO, UNDATED, Desk, different_sections, passed_over, pieces
from pipeline.manifest import normalize
from pipeline.validate import ask

CODE = re.compile(r"\b[a-z]{2,4}\s*[-–—]?\s*\d{3}[a-z]?\b", re.I)  # a course code printed with the name: IT-201, IC-101A
EDGE = " \t:;,.-–—"
SHORT = {"maths": "mathematic", "math": "mathematic", "mathematics": "mathematic"}
SAMPLES = 4  # question beginnings shown for each subject
SAMPLE_CHARS = 110
MIN_QUESTIONS = 2  # a paper needs this many readable questions before its subject is worked out from them
COPY_MIN, COPY_SHARE, COPY_ALIKE, COPY_WORDS = 3, 0.75, 0.86, 9  # see same_questions()

NAME_PROMPT = """Students sent in exam papers of {course}, semester {semester}, at a university in India.
One paper prints its subject as: "{name}"
{questions}
Is that the same subject as one of these, printed under another name (renamed, shortened, or worded differently)?
{candidates}
Reply with JSON only: {{"same_as": <the number of that subject, or null>, "reason": "<one short sentence>"}}
Rules:
- The same subject means one course of study with one syllabus: "Numerical Analysis" and "Numerical Methods" are the same subject; so are "C++ Programming" and "Programming with C++".
- Two parts of a series are different subjects ("Mathematics II" is not "Mathematics III"), and so are two different languages or fields ("Programming using C" is not "Programming with C++").
- Use the questions as evidence when they are given: one subject's papers ask about the same topics.
- When unsure, answer null. A wrong yes puts two subjects' papers together; a wrong null only leaves two names apart."""

SUBJECT_PROMPT = """A student sent in an exam paper of {course}, semester {semester}, at a university in India.
The paper does not print its subject. Its questions begin:
{questions}
Which of these subjects of that semester is the paper for?
{candidates}
Reply with JSON only: {{"subject": <the number of that subject, or null>, "reason": "<the topics that decide it, in one short sentence>"}}
Rules:
- Decide from what the questions ask about, and from how the other papers of each subject begin when that is given.
- Answer null when the questions could belong to two of these subjects, or to none of them. Never pick the nearest one just to give an answer."""


class SameName(BaseModel):
    same_as: int | None = None
    reason: str = ""


class WhichSubject(BaseModel):
    subject: int | None = None
    reason: str = ""


def clean_subject(name: str) -> str:
    """A printed subject name without its course code or brackets: "IC-101A: Mathematics I" -> "Mathematics I";
    a code with the name in brackets, "IT – 203A (Data & Computer Communications)", is that name."""
    rest = CODE.sub(" ", name)
    inner = (re.search(r"\((.*?)\)", rest) or [None, ""])[1]
    out = " ".join(re.sub(r"\(.*?\)", " ", rest).split()).strip(EDGE)
    return out if re.search(r"[a-z]", out, re.I) else inner.strip(EDGE)


def _word(t: str) -> str:
    t = SHORT.get(t) or (t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t)
    return re.sub(r"isation$", "ization", t)


def name_key(name: str) -> str:
    """What stays the same across printed variants of one name: case, "&", I or 1, a plural s, -isation,
    course codes, Maths. "Data Structures" and "Data structure", "Maths-II (IT-201)" and "Mathematics - 2"
    have one key; "C++" keeps its pluses, so it is never "C". (The desk page's subjectKey does the same.)"""
    return " ".join(_word(t) for t in normalize((clean_subject(name) or name).replace("++", " plus plus ")).split())


def series_clash(a: str, b: str) -> bool:
    """Both names carry a number and the numbers differ: two parts of a series."""
    na, nb = re.findall(r"\b\d+\b", name_key(a)), re.findall(r"\b\d+\b", name_key(b))
    return bool(na and nb and na != nb)


@dataclass
class Seen:
    """One paper part of the open folder: what its suggestion says, or its decision where there is one."""

    id: str  # "<key>:<part>"
    key: str
    source: str
    course: str = ""
    semester: int | None = None
    kind: str = ""
    session: str = ""
    date: str = ""
    name: str = ""  # the subject as printed, when it matched no subject of the semester
    subject: str = ""  # a subject of the semester (its id)
    class_section: str = ""  # "B" for a paper that prints "(Section-B)"; "" when none is known
    header: bool = True
    questions: list[str] = field(default_factory=list)
    order: int = 0

    @property
    def where(self) -> str:
        return f"{self.course}/{self.semester}"

    def sittings(self) -> set[tuple]:
        """The sittings this paper may belong to: its test in its year when both are known, and in any
        case its test within its file (one file of internals is most often one sitting). Each ends with
        the paper's class section ("" when none is known): see same_sitting()."""
        out = {("f", self.source, self.kind, self.class_section)}
        when = self.session if self.session and self.session != UNDATED else self.date
        if self.kind and when:
            out.add(("s", self.kind, when, self.class_section))
        return out


def sitting(x) -> tuple:
    """A sitting as a tuple ending with its class section; one given without a section has none."""
    x = tuple(x)
    return x if len(x) == 4 else (*x, "")


def same_sitting(a: set[tuple], b: set[tuple]) -> bool:
    """Two papers (or a subject's papers and a paper) in one sitting, so not one subject's: the same test,
    unless both have a class section and the two differ (Section A and Section B of one test)."""
    return any(x[:-1] == y[:-1] and not different_sections(x[-1], y[-1]) for x in a for y in b)


@dataclass
class Cand:
    """A subject a paper could belong to: one the semester has (id), or a name printed in the folder."""

    node: str  # "id:<subject id>" or "n:<name key>"
    label: str
    names: set[str] = field(default_factory=set)  # every printed form, as name keys
    sittings: set[tuple] = field(default_factory=set)
    samples: list[str] = field(default_factory=list)
    order: int = 10**9  # first place in the folder (printed names only)


def seen_parts(desk: Desk, keys: list[str], sugs: dict[str, dict]) -> list[Seen]:
    """Every part that has a reading, in desk order, with the fields of its suggestion (before any
    judgement); a part the maintainer decided already takes the decision's."""
    out: list[Seen] = []
    for key in keys:
        sug, pg = sugs.get(key), desk.page(key)
        reads = (desk.reads.get(key) or {}).get("parts") or []
        if not sug:
            continue
        decided = len(pg.parts) == len(sug["parts"]) and any(p.status != "todo" for p in pg.parts)
        for i, s in enumerate(sug["parts"]):
            if s["status"] not in ("use", "held"):
                continue
            paper = (reads[i].get("paper") if i < len(reads) else None) or {}
            p = Seen(id=f"{key}:{i}", key=key, source=key[:key.rindex("#")], course=s["course"], semester=s["semester"], kind=s["kind"],
                     session=s["session"], date=s["date"], name=s["new_subject"], subject=s["subject"], class_section=s.get("class_section") or "",
                     header=not s["continues"], questions=[q for q in paper.get("questions") or [] if isinstance(q, str)], order=len(out))
            if decided:
                d = pg.parts[i]
                if d.status == "skip":
                    continue
                for f in ("course", "semester", "kind", "session"):
                    if getattr(d, f):
                        setattr(p, f, getattr(d, f))
                if d.status != "todo":
                    p.class_section = d.class_section  # no section is a decision too
                if d.subject:
                    p.subject, p.name = d.subject, ""
            out.append(p)
    return out


def candidates(where: str, parts: list[Seen], known: dict) -> list[Cand]:
    """The subjects of one course-semester: the ones it has (known["subjects"], with the sittings they
    have a paper in and how some of their questions begin), then the names printed in the folder."""
    cands: dict[str, Cand] = {}
    for sub in known.get("subjects") or []:
        c = Cand(f"id:{sub['id']}", sub["name"], {name_key(n) for n in [sub["name"], *sub.get("aliases", [])]})
        c.sittings |= {sitting(x) for x in known.get("sittings", {}).get(sub["id"], ())}
        c.samples = list(known.get("samples", {}).get(sub["id"], []))[:SAMPLES]
        cands[c.node] = c
    for p in parts:
        if p.where != where or not p.header:
            continue
        if p.subject and f"id:{p.subject}" in cands:
            c = cands[f"id:{p.subject}"]
        elif p.name and name_key(p.name):
            node = f"n:{name_key(p.name)}"
            c = cands.setdefault(node, Cand(node, clean_subject(p.name) or p.name, {name_key(p.name)}, order=p.order))
        else:
            continue
        c.sittings |= p.sittings()
        for q in p.questions:
            if len(c.samples) < SAMPLES and q not in c.samples:
                c.samples.append(q)
    return list(cands.values())


_PACKS: dict[str, tuple[float, dict]] = {}  # pack path -> (its time, samples)


def pack_samples(path: Path) -> dict[str, list[str]]:
    """How some questions of each subject begin, from a pack that is already built: one question from
    each of its first topics. {} when there is no pack yet."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    if _PACKS.get(str(path), (0, {}))[0] != mtime:
        try:
            pack = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return {}
        out = {}
        for sub in pack.get("subjects") or []:
            firsts = [t["questions"][0]["text"] for u in sub.get("units") or [] for t in u.get("topics") or [] if t.get("questions")]
            out[sub["id"]] = [" ".join(q.split()[:14]) for q in firsts[:SAMPLES]]
        _PACKS[str(path)] = (mtime, out)
    return _PACKS[str(path)][1]


def _lines(questions: list[str]) -> str:
    return "\n".join(f"- {q[:SAMPLE_CHARS]}" for q in questions)


def _listed(cands: list[Cand]) -> str:
    return "\n".join(f'{i}. "{c.label}"' + (" — its papers ask: " + " | ".join(q[:SAMPLE_CHARS] for q in c.samples) if c.samples else "")
                     for i, c in enumerate(cands, start=1))


def tasks(desk: Desk, keys: list[str], sugs: dict[str, dict], known_for: Callable[[str, int], dict]) -> list[dict]:
    """What there is to ask the model, from the suggestions as they are before any judgement:
    {"kind": "name", "where", "key", "name", "questions", "cands", "among"} for a printed name its
    semester does not have, and {"kind": "subject", "id", "where", "questions", "cands", "among"} for a
    paper that prints no subject. `among` names the choices, so a question is asked again only when
    they change."""
    parts = seen_parts(desk, keys, sugs)
    by_where: dict[str, list[Cand]] = {}
    out: list[dict] = []
    for p in parts:
        if not p.course or not p.semester or not p.header:
            continue
        if p.where not in by_where:
            by_where[p.where] = candidates(p.where, parts, known_for(p.course, p.semester))
        cands = by_where[p.where]
        if p.name and not p.subject:
            mine = next((c for c in cands if c.node == f"n:{name_key(p.name)}"), None)
            if mine is None or mine.order != p.order:  # asked once, for the first paper printing it
                continue
            others = [c for c in cands if c is not mine and not same_sitting(c.sittings, mine.sittings) and not any(series_clash(p.name, n) for n in c.names)]
            if others:
                out.append({"kind": "name", "where": p.where, "key": name_key(p.name), "name": mine.label, "questions": mine.samples,
                            "cands": others, "among": sorted(c.node for c in others)})
        elif not p.name and not p.subject and len(p.questions) >= MIN_QUESTIONS:
            others = [c for c in cands if not same_sitting(c.sittings, p.sittings())]
            if others:
                out.append({"kind": "subject", "id": p.id, "where": p.where, "questions": p.questions, "cands": others,
                            "among": sorted(c.node for c in others)})
    return out


def answered(judged: dict, t: dict) -> bool:
    """Asked already, among these same choices, and answered (an answer that failed is asked again)."""
    kept = (judged.get("names", {}).get(t["where"], {}).get(t["key"]) if t["kind"] == "name" else judged.get("subjects", {}).get(t["id"]))
    return bool(kept) and kept.get("among") == t["among"] and not kept.get("error")


def waiting(judged: dict, todo: list[dict]) -> list[dict]:
    return [t for t in todo if not answered(judged, t)]


def judge_one(t: dict, prov, course_name: str) -> dict:
    """Ask the model one question; the answer as it is kept: {"to": node or "", "to_name", "reason",
    "among", "model", "error"}. An answer that will not parse is kept as an error, with no subject."""
    sem = t["where"].rsplit("/", 1)[1]
    listed = _listed(t["cands"])
    if t["kind"] == "name":
        qs = ("Its questions begin:\n" + _lines(t["questions"])) if t["questions"] else ""
        prompt = NAME_PROMPT.format(course=course_name, semester=sem, name=t["name"], questions=qs, candidates=listed)
        res, err, _ = ask(prov, prompt, [], SameName, "desk-judge", lambda r: _in_range(r.same_as, t["cands"]))
        n = res.same_as if res is not None and not err else None
    else:
        prompt = SUBJECT_PROMPT.format(course=course_name, semester=sem, questions=_lines(t["questions"]), candidates=listed)
        res, err, _ = ask(prov, prompt, [], WhichSubject, "desk-judge", lambda r: _in_range(r.subject, t["cands"]))
        n = res.subject if res is not None and not err else None
    hit = t["cands"][n - 1] if n else None
    return {"name": t.get("name", ""), "to": hit.node if hit else "", "to_name": hit.label if hit else "",
            "reason": " ".join((res.reason if res is not None else "").split())[:240], "among": t["among"],
            "model": prov.model, "error": (err or "")[:240]}


def _in_range(n: int | None, cands: list) -> str | None:
    return None if n is None or 1 <= n <= len(cands) else f"the number must be 1 to {len(cands)}, or null"


def keep(judged: dict, t: dict, answer: dict) -> None:
    if t["kind"] == "name":
        judged.setdefault("names", {}).setdefault(t["where"], {})[t["key"]] = answer
    else:
        judged.setdefault("subjects", {})[t["id"]] = answer


# ------------------------------------------------------------ one paper photographed twice (no model)


def _start(q: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", q.lower())[:COPY_WORDS])


def same_questions(a: list[str], b: list[str]) -> bool:
    """Two readings of one paper: at least COPY_MIN questions of the shorter list begin (their first
    COPY_WORDS words) almost the same way as a question of the other, and they are most of that list."""
    a, b = [_start(q) for q in a if _start(q)], [_start(q) for q in b if _start(q)]
    if len(a) > len(b):
        a, b = b, a
    if len(a) < COPY_MIN:
        return False
    hits = sum(any(difflib.SequenceMatcher(None, x, y).ratio() >= COPY_ALIKE for y in b) for x in a)
    return hits >= COPY_MIN and hits >= COPY_SHARE * len(a)


def _year(s: dict) -> str:
    """The year a suggestion has from the paper or its file name: its session or date, "" when no year is printed."""
    return ("" if s["session"] == UNDATED else s["session"]) or s["date"]


def _printed(s: dict) -> int:
    """How much a suggestion knows of what a paper must print: its year, its test, its subject."""
    return bool(_year(s)) + bool(s["kind"]) + bool(s["subject"] or s["new_subject"])


def _label(key: str, i: int, n: int) -> str:
    src, page = key.rsplit("#", 1)
    return f'"{src}" page {page}' + (f" (part {i + 1})" if n > 1 else "")


def _sections(desk: Desk, keys: list[str], out: dict[str, dict]) -> dict[str, str]:
    """Each part's class section, by "<key>:<part>". A decided first page has the maintainer's (a skipped
    one, which has none, what its suggestion reads); any other first page has what its suggestion reads. A
    part that continues a paper (decided, or suggested: it prints no header) has the section of the last
    first page before it that is used or held."""
    decided = {p.id: p for p in pieces(desk, keys)}
    sections: dict[str, str] = {}
    last = ""
    for key in keys:
        sug, parts = out.get(key), desk.page(key).parts
        n = len(sug["parts"]) if sug else len(parts)
        for i in range(n):
            p = decided.get(f"{key}:{i}") if len(parts) == n else None
            if p is not None and (p.decision.status != "todo" or p.decision.continues):
                d = p.decision
                # a page with Continues ticked has the section of the last first page (decided or suggested),
                # also when that page is not decided yet (then pieces() leaves this one undecided too)
                section = last if d.continues else d.class_section or (sug and d.status == "skip" and sug["parts"][i].get("class_section")) or ""
                header, kept = not d.continues, d.status in ("use", "held")
            elif sug:
                s = sug["parts"][i]
                section, header, kept = (last if s["continues"] else s.get("class_section") or ""), not s["continues"], s["status"] in ("use", "held")
            else:
                continue
            sections[f"{key}:{i}"] = section
            if header and kept:
                last = section
    return sections


def _decided(desk: Desk, key: str) -> list:
    """The maintainer's parts of a page, or [] while it is not decided."""
    parts = desk.page(key).parts
    return parts if any(p.status != "todo" for p in parts) else []


def part_count(desk: Desk, out: dict[str, dict], key: str) -> int:
    return len(_decided(desk, key) or (out[key]["parts"] if key in out else desk.page(key).parts))


def _passed(desk: Desk, out: dict[str, dict], key: str, j: int) -> bool:
    """Does a later continuing page reach past part (key, j) (decisions.passed_over), as decided or else as suggested?"""
    if decided := _decided(desk, key):
        return j < len(decided) and passed_over(decided[j])
    s = ((out.get(key) or {}).get("parts") or [])[j:j + 1]
    return bool(s) and s[0]["status"] == "skip" and not s[0]["continues"] and s[0]["reason"].strip().lower() in PASSED_OVER


def _copied(desk: Desk, out: dict[str, dict], copy: dict) -> tuple[str, int]:
    """The part a copy copies: {"of": [page, part]}, part -1 for the last part of the page (a picture copy).
    A part the page no longer has (the maintainer split it otherwise than its reading) is its last part."""
    okey, oi = copy["of"]
    n = part_count(desk, out, okey)
    return okey, oi if 0 <= oi < n else n - 1


def _no_paper(desk: Desk, out: dict[str, dict], key: str, j: int) -> str:
    """The reason part (key, j) is skipped as no paper ("answer sheet", "not a question paper"), as decided
    or else as suggested; "" when it is not."""
    if decided := _decided(desk, key):
        d = decided[j] if j < len(decided) else None
        reason = d.reason.strip().lower() if d and passed_over(d) else ""
    else:
        s = ((out.get(key) or {}).get("parts") or [])[j:j + 1]
        reason = s[0]["reason"].strip().lower() if s and s[0]["status"] == "skip" and not s[0]["continues"] else ""
    return reason if reason in PASSED_OVER and reason != SECOND_PHOTO else ""


def _copy_of(desk: Desk, out: dict[str, dict], key: str, j: int) -> tuple[str, int] | None:
    """The part that part (key, j) is suggested Skip as a copy of (see name_copies), while its page is not decided."""
    s = ((out.get(key) or {}).get("parts") or [])[j:j + 1]
    if not s or s[0]["status"] != "skip" or not s[0].get("copy") or _decided(desk, key):
        return None
    return _copied(desk, out, s[0]["copy"])


def second_photo(desk: Desk, keys: list[str], out: dict[str, dict], at: tuple[str, int], of: tuple[str, int]) -> bool:
    """Is the copy at part `at` a second photo of the earlier part `of`? Between them there may be only
    parts a continuing page reaches past (decisions.passed_over, as decided or else as suggested) and, on
    `of`'s page, the parts after `of` when `at`'s page goes on with copies of them (the whole split page
    photographed again). Then the page after it still goes on with that paper. Any other copy, a page
    already in data/raw/ above all, starts another copy of the paper: its next pages are skipped with it."""
    index = {k: n for n, k in enumerate(keys)}
    if of[0] not in index or at[0] not in index or index[of[0]] > index[at[0]]:
        return False
    key, j = at
    while (key, j) != of:
        if j > 0:
            j -= 1
        elif index[key] > index[of[0]]:
            key = keys[index[key] - 1]
            j = part_count(desk, out, key) - 1
        else:
            return False
        if (key, j) == of or _passed(desk, out, key, j):
            continue
        if key == of[0] and j > of[1] and key != at[0] and _copy_of(desk, out, at[0], at[1] + j - of[1]) == (key, j):
            continue  # the other half of the page, photographed again after this one
        return False
    return True


def name_copies(desk: Desk, keys: list[str], out: dict[str, dict]) -> None:
    """Give each part suggested Skip as a copy (by its picture, or by its questions in mark_copies) its
    reason, in desk order, so the parts before it have theirs: the reason of the part it copies when that
    is skipped as no paper (an answer sheet photographed twice is no paper either), "second photo" when it
    is a second photo of that part (second_photo), else "duplicate". Then a page with no header after a
    copy (suggested, or skipped by the maintainer as one) is never sure: the copy may be matched wrongly,
    and then that page is the next page of another paper. The maintainer checks it."""
    for key in keys:
        for i, s in enumerate((out.get(key) or {"parts": []})["parts"]):
            if s["status"] != "skip" or not s.get("copy"):
                continue
            c, of = s["copy"], _copied(desk, out, s["copy"])
            if none := _no_paper(desk, out, *of):
                s["reason"] = none
                s["notes"].insert(0, f"{c['note']}, which is skipped ({none}): so is this one")
                continue
            second = second_photo(desk, keys, out, (key, i), of)
            s["reason"] = SECOND_PHOTO if second else "duplicate"
            s["notes"].insert(0, c["note"] + (": a second photo of it, so the paper's next page still goes with that paper" if second
                                              else c["otherwise"]) + c["check"])
    copy = ""  # the reason of the copy since the last first page of a paper, as decided or else as suggested
    for key in keys:
        decided = _decided(desk, key)
        for s in decided or (out.get(key) or {"parts": []})["parts"]:
            status, reason, continues = (s.status, s.reason, s.continues) if decided else (s["status"], s["reason"], s["continues"])
            reason = reason.strip().lower()
            if status == "skip" and not continues and reason in COPY_REASONS:
                copy = reason
            elif continues:
                if copy and not decided and status == "use":
                    s.update(sure=False, likely=False)
                    s["notes"].insert(0, "comes after a second photo, so it goes on with the paper before it: check it is that paper's next page" if copy == SECOND_PHOTO else "continues a copy (duplicate), so it is skipped with it: check it belongs to that copy")
            elif not (status == "skip" and reason in PASSED_OVER):  # a page of no paper is passed over (decisions.passed_over)
                copy = ""


COPY_REASONS = ("duplicate", SECOND_PHOTO)  # the skip reasons that say a page is a copy of another


def mark_copies(desk: Desk, keys: list[str], out: dict[str, dict]) -> None:
    """Suggest Skip for the copy of a paper whose questions begin the same way as another part's. The
    copy that prints more (the year above all) is the one kept; of two that print the same, the first.
    Two papers that print different years are both kept: the same questions were set again. So are two
    that print different class sections: the Section A and B papers of one test may ask much the same.
    A page that continues a paper has that paper's section (see _sections). A part the maintainer
    skipped as a copy is matched like any other (to its own original first) but is never the copy that is
    kept: a later photo of it is a copy too. A part skipped as no paper is never matched (an answer sheet
    may copy out the questions of the paper), nor one skipped for a reason of its own (blurred): a later
    photo of it may be the one to keep. name_copies then gives each copy its reason."""
    seen: list[tuple[str, int, dict, list[str], str]] = []
    sections = _sections(desk, keys, out)
    for key in keys:
        sug = out.get(key)
        reads = (desk.reads.get(key) or {}).get("parts") or []
        if not sug or sug.get("duplicate"):
            continue
        decided = _decided(desk, key)
        for i, s in enumerate(sug["parts"]):
            qs = ((reads[i].get("paper") if i < len(reads) else None) or {}).get("questions") or []
            skipped = i < len(decided) and decided[i].status == "skip"
            if s["status"] not in ("use", "held") or len(qs) < COPY_MIN or (skipped and decided[i].reason.strip().lower() not in COPY_REASONS):
                continue
            section = sections.get(f"{key}:{i}", "")
            for okey, oi, o, oqs, osection in seen:
                if o["status"] == "skip" or not same_questions(qs, oqs):
                    continue
                if s["course"] and o["course"] and (s["course"], s["semester"]) != (o["course"], o["semester"]):
                    continue
                mine, theirs = _year(s), _year(o)
                here, there = _label(key, i, len(sug["parts"])), _label(okey, oi, len(out[okey]["parts"]))
                if mine and theirs and mine != theirs:
                    s["notes"].append(f"the same questions as {there}, which prints {theirs}: set again in another year, so both are kept")
                    break
                if different_sections(section, osection):  # and look on: a copy of this section's paper may come later
                    note = f"the same questions as {there}, which is Section {osection}: another class section's paper, so both are kept"
                    if note not in s["notes"]:
                        s["notes"].append(note)
                    continue
                kept_decided = bool(_decided(desk, okey))
                loser, loser_key, kept = (o, okey, here) if _printed(s) > _printed(o) and not kept_decided and not skipped else (s, key, there)
                # its reason and note come in name_copies, once every copy is known
                loser.update(status="skip", reason="duplicate", continues=False, likely=False,
                             sure=bool(mine and mine == theirs and not loser["error"]),
                             copy={"of": [okey, oi] if loser is s else [key, i], "note": f"its questions begin the same way as those of {kept}",
                                   "otherwise": ": one paper photographed twice",
                                   "check": "" if mine and theirs else " (or set again in a year one of them does not print: check)"})
                if len(out[loser_key]["parts"]) == 1:
                    out[loser_key]["duplicate"] = {"label": kept, "of": okey if loser is s else key, "by": "questions"}
                break
            seen.append((key, i, s, qs, section))


# ------------------------------------------------------------ putting the answers into the suggestions


def apply(desk: Desk, keys: list[str], out: dict[str, dict], subjects_for: Callable[[str, int], list[dict]]) -> None:
    """Put what was worked out into the suggestions: a subject for a paper that prints none, one
    subject for two names, Skip for a copy. Every change adds a note saying how it was reached, sets
    `worked` ("questions" or "name") and, when nothing else about the part is in doubt, `likely`:
    the page counts with the sure ones, and its note goes into the manifest."""
    judged = desk.judged or {}
    order: dict[tuple[str, str], int] = {}  # (where, name key) -> first place in the folder
    parts = [(key, i, s) for key in keys if key in out for i, s in enumerate(out[key]["parts"])]
    for n, (key, i, s) in enumerate(parts):
        if s["new_subject"] and s["course"] and s["semester"]:
            order.setdefault((f"{s['course']}/{s['semester']}", name_key(s["new_subject"])), n)

    for key, i, s in parts:  # 1. a subject worked out from the questions
        got = judged.get("subjects", {}).get(f"{key}:{i}")
        if not got or not got.get("to") or s["subject"] or s["new_subject"] or "no subject" not in s["reason"] or not s["course"] or not s["semester"]:
            continue
        subs = {x["id"]: x for x in subjects_for(s["course"], s["semester"])}
        kind, _, ref = got["to"].partition(":")
        if kind == "id" and ref in subs:
            s["subject"] = ref
        elif kind == "n" and (f"{s['course']}/{s['semester']}", ref) in order:
            s["new_subject"] = got["to_name"]
        else:
            continue  # that subject is no longer there (the maintainer renamed or removed it)
        held = [r for r in s["reason"].split(", ") if r and r != "no subject"]
        s.update(status="held" if held else "use", reason=", ".join(held), worked="questions")
        s["notes"].append(f'no subject printed: "{got["to_name"]}" worked out from the questions' + (f" ({got['reason']})" if got.get("reason") else ""))

    for key, i, s in parts:  # 2. one subject under two names
        if not s["new_subject"] or not s["course"] or not s["semester"]:
            continue
        where = f"{s['course']}/{s['semester']}"
        names = judged.get("names", {}).get(where, {})
        subs = {x["id"]: x for x in subjects_for(s["course"], s["semester"])}
        group = _group(f"n:{name_key(s['new_subject'])}", names, subs, {k for (w, k) in order if w == where})
        ids = sorted(m[3:] for m in group if m.startswith("id:"))
        own = name_key(s["new_subject"])
        why = (names.get(own) or {}).get("reason") or next((names[m[2:]].get("reason", "") for m in group if m.startswith("n:") and m[2:] in names), "")
        if len(ids) == 1:
            s.update(subject=ids[0], same_as=subs[ids[0]]["name"], alias=s["new_subject"], new_subject="", worked=s.get("worked") or "name")
            s["notes"].append(f'"{s["alias"]}" taken as "{s["same_as"]}" under another name' + (f" ({why})" if why else ""))
        elif not ids and len(group) > 1:
            first = min((m[2:] for m in group if m.startswith("n:")), key=lambda k: order.get((where, k), 10**9))
            if first != own:
                label = next(clean_subject(x["new_subject"]) or x["new_subject"] for _, _, x in parts
                             if x["new_subject"] and x["course"] == s["course"] and x["semester"] == s["semester"] and name_key(x["new_subject"]) == first)
                s.update(alias=s["new_subject"], new_subject=label, same_as=label, worked=s.get("worked") or "name")
                s["notes"].append(f'"{s["alias"]}" taken as "{label}" under another name' + (f" ({why})" if why else ""))

    mark_copies(desk, keys, out)
    for key, i, s in parts:
        s["likely"] = bool(s.get("worked") and s["status"] == "use" and s["subject"] and not s["error"] and not s["doubts"]
                           and all(s[k] for k in ("course", "semester", "kind", "session")))


def _group(start: str, names: dict, subs: dict, present: set[str]) -> set[str]:
    """Every name and subject joined to `start` by a kept answer, in either direction, among the
    subjects the semester still has and the names still printed in the folder."""
    edges: dict[str, set[str]] = {}
    for k, got in names.items():
        to = got.get("to") or ""
        if not to or k not in present:
            continue
        if (to.startswith("id:") and to[3:] in subs) or (to.startswith("n:") and to[2:] in present):
            edges.setdefault(f"n:{k}", set()).add(to)
            edges.setdefault(to, set()).add(f"n:{k}")
    group, todo = {start}, [start]
    while todo:
        for nxt in edges.get(todo.pop(), ()):
            if nxt not in group:
                group.add(nxt)
                todo.append(nxt)
    return group
