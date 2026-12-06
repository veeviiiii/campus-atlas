"""Manifest loading plus subject / exam name matching.

Subjects are identified by normalized NAME + alias table, never by course code.

One manifest (and one pack) holds every year of one course-semester. Exam ids are a kind
(mst1 / mst2 / mst3 / end) for the first year added and "<kind>-<session>" for every other year,
e.g. mst1-2024-25, so the first year's question ids never change when older papers arrive.
An exam's date is "YYYY-MM", or just "YYYY" when the paper does not print the month, or null when no
paper of that sitting prints a date: its session (printed, from the file name, or known) then places it
with the other papers of that test and year. The session, not the date, says which year a paper is
from, so a date that is given must fall in its session, and one test and year is one exam: never both
mst1 and mst1-2024-25 for 2024-25.

A paper that prints no year at all is kept too: its exam is "<kind>-undated" (end-undated), with no
date and no session (both null). A second such paper of the same subject and kind goes in
"<kind>-undated-2", and so on: two papers of one subject never share an exam. (A manifest written by
hand may put two class sections' papers of one known sitting in one no-year exam (below); the intake
desk never does, since nothing printed shows two no-year papers are one sitting.)

Some colleges set one paper per class section in a sitting (the paper prints "I Semester (Section-B)").
Each such paper says `class_section: B` (one capital letter) on its first page; its continuing pages
inherit it. The Section A and B papers of one test share that test's exam id (their PDFs may be one or
two): the exam id is what makes them one sitting, so scores count it once. In one exam a subject has
either one paper with no class_section or one paper per letter. This is not the "SECTION A" heading
inside a paper (a question's `section`).

A paper set in another semester of the course (the syllabus moved its subject here) keeps the sitting
it was set in: its exam says `set_in_semester: 5` and its id adds that semester, "<kind>-<session>-sem5"
(mst2-2025-26-sem5), so it never takes the id of this semester's own sitting in that session. Such a
paper needs its session (its date may be null), and its semester must be odd when this one is even (or
the reverse): the two then sit in different halves of the year, which is how half_of orders them.

A page listed with `skip: "<why>"` instead of a subject is left out on purpose (it went to another
manifest, say): it is not read and not in the pack, and its PDF keeps its page numbers.
"""

import difflib
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5"}
EXAM_KINDS = ("mst1", "mst2", "mst3", "end")  # in the order they are held within a semester
UNDATED = re.compile(r"(mst1|mst2|mst3|end)-undated(?:-([2-9]|[1-9]\d+))?")
DATE = re.compile(r"\d{4}(-(0[1-9]|1[0-2]))?")  # an exam date: "2025-10", or "2025" when no paper prints the month
CLASS_SECTION = re.compile(r"[A-Z]")  # a paper's class section: "B" for one printed "(Section-B)"


@dataclass
class PageInfo:
    file: str
    exam: str
    page: int
    subject: str
    rotation: int | None = None
    continues_previous: bool = False
    class_section: str | None = None  # "A", "B"...: the paper is one class section's paper of its sitting

    @property
    def ref(self) -> str:
        return f"{self.file}#p{self.page}"

    @property
    def stem(self) -> str:
        return f"{Path(self.file).stem}_p{self.page}"


@dataclass
class Paper:
    """One exam paper of one subject: one or more consecutive pages. class_section is set when its
    sitting has a paper per class section ("A", "B"...), else None."""

    subject: str
    exam: str
    pages: list[PageInfo]
    class_section: str | None = None

    @property
    def ref(self) -> str:
        return ", ".join(p.ref for p in self.pages)


def load_manifest(path: Path) -> dict:
    m = yaml.safe_load(path.read_text(encoding="utf-8"))
    m["_dir"] = path.parent
    check_exams(m)
    return m


def exam_kind(eid: str) -> str:
    """'mst1' -> 'mst1', 'end-2024-25' -> 'end', 'end-undated-2' -> 'end'."""
    return eid.split("-", 1)[0]


def is_undated(eid: str) -> bool:
    """An exam whose papers print no year: 'end-undated', 'mst1-undated-2'."""
    return UNDATED.fullmatch(eid) is not None


def undated_id(kind: str, n: int = 1) -> str:
    """The n-th exam of this kind with no year printed: 'end-undated', then 'end-undated-2'."""
    return f"{kind}-undated" if n == 1 else f"{kind}-undated-{n}"


def session_of(date: str) -> str:
    """Academic session of an exam month: '2025-10' and '2026-01' -> '2025-26' (sessions start in July)."""
    if not re.fullmatch(r"\d{4}-\d{2}", date):
        raise ValueError(f"date {date!r} has no month, so the session can't be worked out: add session: \"YYYY-YY\"")
    y, mo = (int(x) for x in date.split("-"))
    start = y if mo >= 7 else y - 1
    return f"{start}-{(start + 1) % 100:02d}"


def date_problem(date: str, session: str) -> str | None:
    """What is wrong with this exam date in this session, or None: a month must fall in the session
    (July to June), a year alone must be one of its two years. The intake desk checks with this too."""
    if not DATE.fullmatch(date):
        return f"date {date!r} should look like \"2025-10\", or \"2025\" when no paper prints the month"
    if len(date) == 7 and session_of(date) != session:
        return f"{date} falls in session {session_of(date)}, not {session}"
    if len(date) == 4 and int(date) not in (int(session[:4]), int(session[:4]) + 1):
        return f"{date} is not a year of session {session}"
    return None


def check_exams(m: dict) -> None:
    """Give every exam its session (from its date unless the manifest says) and its date as text (an
    unquoted `date: 2025` reads as a number), and refuse what the pack builder would misread: a bad id,
    a date outside its session, or two exams for one test and year."""
    ids = [e["id"] for e in m["exams"]]
    here = (m.get("course") or {}).get("semester")
    for e in m["exams"]:
        other = e.get("set_in_semester")
        if is_undated(str(e["id"])):  # no year printed: nothing to place it in time
            if other is not None:
                raise ValueError(f"exam {e['id']!r}: a paper set in another semester needs the session it was set in")
            if e.get("date") is not None or e.get("session") is not None:
                raise ValueError(f"exam {e['id']!r} is for papers with no year printed: give it date: null and session: null")
            e["date"] = e["session"] = None
            continue
        if e.get("date") is None:  # no paper prints the date: its session (printed "2025-26", or known) places it
            e["date"] = None
            if e.get("session") is None:
                said = re.fullmatch(r"[a-z0-9]+-(\d{4}-\d{2})(?:-sem\d+)?", str(e["id"]))
                raise ValueError(f"exam {e['id']!r} has no date and no session: give it session: \"{said[1] if said else '2025-26'}\""
                                 f" (or, if no paper prints the year, call it {exam_kind(str(e['id']))}-undated)")
        else:
            e["date"] = str(e["date"])
            if not DATE.fullmatch(e["date"]):
                raise ValueError(f"exam {e['id']!r}: date {e['date']!r} should look like \"2025-10\", or \"2025\" when no paper"
                                 " prints the month, or null when no paper prints a date (then give its session)")
        if "session" not in e or e["session"] is None:
            e["session"] = session_of(e["date"])
        if not re.fullmatch(r"\d{4}-\d{2}", str(e["session"])) or int(str(e["session"])[5:]) != (int(str(e["session"])[:4]) + 1) % 100:
            raise ValueError(f"exam {e['id']!r}: session {e['session']!r} should look like \"2025-26\" (July 2025 to June 2026)")
        if e["date"] is not None and (why := date_problem(e["date"], e["session"])):
            raise ValueError(f"exam {e['id']!r}: {why}")
        kind = exam_kind(e["id"])
        if other is not None:  # set in another semester of the course: its id says which
            if not isinstance(other, int) or isinstance(other, bool) or other < 1 or other == here:
                raise ValueError(f"exam {e['id']!r}: set_in_semester is the other semester the paper was set in, a whole number (not {here}, this one)")
            if isinstance(here, int) and (other - here) % 2 == 0:
                # Both sat in the same half of the year, so half_of could not place it among this semester's
                # own sittings: refused rather than put in the wrong order (repeat links would point the wrong way).
                raise ValueError(
                    f"exam {e['id']!r}: semester {other} sits in the same half of the year as semester {here}; "
                    "only a paper from an odd semester in an even one's manifest (or the reverse) is supported"
                )
            want =f"{kind}-{e['session']}-sem{other}"
            if kind not in EXAM_KINDS or e["id"] != want:
                raise ValueError(f"exam id {e['id']!r}: a paper set in semester {other} in {e['session']} is {want!r}")
            continue
        if kind not in EXAM_KINDS or e["id"] not in (kind, f"{kind}-{e['session']}"):
            raise ValueError(f"exam id {e['id']!r}: use mst1 / mst2 / mst3 / end, or add the session for another year (e.g. mst1-{e['session']})")
    if len(set(ids)) != len(ids):
        raise ValueError(f"exam ids must be unique: {ids}")
    sittings: dict[tuple, str] = {}
    for e in m["exams"]:  # mst1 and mst1-2024-25 both in 2024-25 would show as two papers of one test
        key = (exam_kind(e["id"]), e["session"], e.get("set_in_semester"))
        if e["session"] is not None and key in sittings:
            raise ValueError(f"exams {sittings[key]!r} and {e['id']!r} are both {e.get('name') or key[0]} {e['session']}:"
                             " one test and year is one exam, so put all its papers in one of them")
        sittings[key] = e["id"]
    files = [f["file"] for f in m["files"]]
    if len(set(files)) != len(files):
        raise ValueError("file names must be unique (page photos are named after them)")
    for f in m["files"]:
        if f["exam"] not in ids:
            raise ValueError(f"{f['file']}: unknown exam {f['exam']!r}")


def undated_number(eid: str) -> int:
    """'end-undated' -> 1, 'end-undated-2' -> 2; 0 for an exam with a year."""
    m = UNDATED.fullmatch(eid)
    return int(m.group(2) or 1) if m else 0


def half_of(e: dict) -> int:
    """Where a sitting goes within its session: a paper set in another semester comes before this
    semester's own sittings when that semester is odd (July to December), after them when it is even
    (January to June). The site's inOrder (web/src/lib/papers.ts) uses the same rule."""
    other = e.get("set_in_semester")
    return 1 if other is None else 0 if other % 2 else 2


def exam_order(m: dict) -> dict[str, int]:
    """Exam id -> position in time, oldest first: by session, then the odd semester's sittings before
    the even one's (only differs for a paper set in another semester), then MST-1, MST-2, MST-3, End Sem
    (dates alone can't order them when a paper prints only the year, or no date at all; one test and year
    is one exam, so among a semester's own sittings the date never decides: it only breaks a tie between
    papers set in two other semesters of the same half). Exams with no year printed
    come first. That is only a convention so that repeat links have a direction: nothing may read
    it as "older" (pack.came_back and the site never do)."""
    ranked = sorted(m["exams"], key=lambda e: (e["session"] or "", half_of(e), EXAM_KINDS.index(exam_kind(e["id"])), e["date"] or "", undated_number(e["id"])))
    return {e["id"]: i for i, e in enumerate(ranked)}


def sessions(m: dict, exam_ids: set[str] | None = None) -> list[str]:
    """The academic sessions in the manifest (or of these exams), oldest first; no-year exams have none."""
    return sorted({e["session"] for e in m["exams"] if e["session"] and (exam_ids is None or e["id"] in exam_ids)})


def class_section_problem(value) -> str | None:
    """What is wrong with a page's class_section, or None. The intake check uses this too."""
    if value is None or (isinstance(value, str) and CLASS_SECTION.fullmatch(value)):
        return None
    return f"class_section {value!r} should be one capital letter, e.g. class_section: B for a paper that prints \"Section-B\""


def page_infos(m: dict) -> list[PageInfo]:
    """Every page the pipeline reads. A continues_previous page takes its paper's class_section; a
    class_section that is not one capital letter, or a continuing page that gives another letter than its
    paper, is refused (ValueError)."""
    out = []
    for f in m["files"]:
        for p in f["pages"]:
            if "skip" in p:  # left out on purpose; the reason is in the manifest
                continue
            section = p.get("class_section")
            if why := class_section_problem(section):
                raise ValueError(f"{f['file']} page {p['page']}: {why}")
            prev = out[-1] if out else None
            if p.get("continues_previous", False) and prev and (prev.subject, prev.exam) == (p["subject"], f["exam"]):
                if section is None:  # the letter is written on a paper's first page
                    section = prev.class_section
                elif section != prev.class_section:
                    paper = f"Section {prev.class_section}" if prev.class_section else "no class_section"
                    raise ValueError(f"{f['file']} page {p['page']}: continues a paper with {paper}, so it cannot say class_section: "
                                     f"{section} (give the letter on the first page of a paper only)")
            out.append(PageInfo(f["file"], f["exam"], p["page"], p["subject"], p.get("rotation"), p.get("continues_previous", False), section))
    return out


def papers(m: dict) -> list[Paper]:
    """Group pages into papers; a page with continues_previous joins the paper before it when that paper
    has the same subject, exam and class_section."""
    out: list[Paper] = []
    for p in page_infos(m):
        if p.continues_previous and out and (out[-1].subject, out[-1].exam, out[-1].class_section) == (p.subject, p.exam, p.class_section):
            out[-1].pages.append(p)
        else:
            out.append(Paper(p.subject, p.exam, [p], p.class_section))
    return out


def same_sitting_twice(m: dict) -> list[str]:
    """Two papers of one subject in one exam that the pipeline cannot tell apart: their questions would get
    the same ids, so grouping them into topics cannot work and every question would end up unsure. In one
    exam a subject has either one paper with no class_section or one paper per class section (A, B...).
    Refused: two papers with no class_section, two of the same section, and one with no class_section
    next to a lettered one. Found here, before any model call, instead of after a run's worth of them.
    Raises ValueError for a page with a bad class_section (see page_infos)."""
    first: dict[tuple[str, str], dict[str | None, str]] = {}  # (subject, exam) -> class_section -> its first paper
    out = []
    for paper in papers(m):
        seen = first.setdefault((paper.subject, paper.exam), {})
        s = paper.class_section
        if s is None and None in seen:
            out.append(f"{paper.subject} has two papers in exam {paper.exam} ({seen[None]}, and {paper.ref}): the pipeline "
                       "keeps one paper of a subject per exam, or one per class section. If the second page continues the "
                       "first paper, mark it continues_previous: true; if the two papers print different class sections "
                       "(\"Section-A\", \"Section-B\"), give each its class_section on its first page; if it is the same paper "
                       "twice, skip one with its reason")
        elif s in seen:
            out.append(f"{paper.subject} has two Section {s} papers in exam {paper.exam} ({seen[s]}, and {paper.ref}): a "
                       "class section has one paper per exam. If the second page continues the first paper, mark it "
                       "continues_previous: true; if it is another section's paper, fix its class_section; if it is the same "
                       "paper twice, skip one with its reason")
        elif seen and (s is None or None in seen):
            other = None if s is not None else next(iter(seen))
            was, now = (f"Section {x} paper" if x else "paper with no class_section" for x in (other, s))
            out.append(f"{paper.subject} has a {was} and a {now} in exam {paper.exam} ({seen[other]}, and {paper.ref}): "
                       "when a sitting has a paper per class section, every paper of the subject in that exam needs its "
                       "class_section (on its first page); if one is not a paper of that sitting, skip it with its reason")
        else:
            seen[s] = paper.ref
    return out


def normalize(name: str) -> str:
    """'PHYSICS-I' -> 'physics 1', 'Fundamentals & X' -> 'fundamentals and x'."""
    s = re.sub(r"[^a-z0-9]+", " ", name.lower().replace("&", " and "))
    return " ".join(ROMAN.get(t, t) for t in s.split())


def _strip_number(s: str) -> str:
    return re.sub(r"\s\d+$", "", s)


def match_subject(m: dict, name: str | None) -> str | None:
    """Map a subject name read from a header to a subject id, or None."""
    if not name:
        return None
    s = normalize(name)
    variants = []  # (normalized variant, subject id)
    for subj in m["subjects"]:
        for v in [subj["name"], *subj.get("aliases", [])]:
            variants.append((normalize(v), subj["id"]))

    for v, sid in variants:  # 1. exact
        if s == v or _strip_number(s) == _strip_number(v):
            return sid
    hits = [(len(v), sid) for v, sid in variants if len(_strip_number(v)) >= 5 and re.search(rf"\b{re.escape(_strip_number(v))}\b", s)]
    if hits:  # 2. a known name appears inside the header text; longest wins
        return max(hits)[1]
    best = max(variants, key=lambda x: difflib.SequenceMatcher(None, s, x[0]).ratio())  # 3. fuzzy
    return best[1] if difflib.SequenceMatcher(None, s, best[0]).ratio() >= 0.85 else None


def match_exam(title: str | None) -> str | None:
    """Map an exam title read from a header ('Mid Semester -1 Test', 'TEST-II', ...) to its kind: mst1 / mst2 / mst3 / end.
    An internal test is a mid-semester test: 'II Internal Test' is mst2."""
    if not title:
        return None
    s = normalize(title)
    # A number glued to the word: 'TestI', 'TESTII', 'MSTI' (normalize splits only 'Test-I' and 'Test I').
    s = re.sub(r"\binternaltest", "internal test ", s)
    s = re.sub(r"\b(test|mst|ut|internal)(iii|ii|i|\d)\b", r"\1 \2", s)
    s = re.sub(r"\b(iii|ii|i)(st|nd|rd|th)\b", r"\1", s)  # 'IInd Internal'
    s = normalize(s)  # the roman numerals split off above become digits
    s = re.sub(r"\b(internal|test)s\b", r"\1", s)  # '1 internals'
    # A roman II or III read as a mix of 1, I and l: 'Internal Test 1I', 'll Internal'. Its length is the number.
    s = re.sub(r"\b(test|mst|ut|internal)\s+([1il]{2,3})\b", lambda m: f"{m[1]} {len(m[2])}", s)
    s = re.sub(r"\b(?=[1il]*[il])([1il]{2,3})\s+(test|mst|ut|internal)\b", lambda m: f"{len(m[1])} {m[2]}", s)
    s = re.sub(r"\b(no|number)\s+(\d)\b", r"\2", s)  # 'Internal Test No. 2'
    # An internal test is a mid-semester test: 'II Internal Test' (normalized '2 internal test') is internal 2.
    # Not a semester number: 'Semester II Internal Test I' is internal 1.
    s = re.sub(r"(?<!sem )(?<!semester )\b([1-3])(?:st|nd|rd|th)?\s+(internal|mst|ut)\b", r"\2 \1", s)
    if re.search(r"\bend\b", s):
        return "end"
    for n, word, nth in (("3", "third", "3rd"), ("2", "second", "2nd"), ("1", "first", "1st")):
        if (re.search(rf"\b(test|mst|ut|internal|mid semester|exam)\s*{n}(st|nd|rd|th)?\b", s) or re.search(rf"\b{word}\b", s)
                or re.search(rf"\b{nth}\s+(term|test|class|mid|internal)", s)):  # "1st Term exam", not "3rd semester"
            return f"mst{n}"
    return None


def subject_name(m: dict, sid: str) -> str:
    return next(s["name"] for s in m["subjects"] if s["id"] == sid)


def exam_name(m: dict, eid: str) -> str:
    return next(e["name"] for e in m["exams"] if e["id"] == eid)


def work_dir(m: dict) -> Path:
    """Intermediate files for one course: data/work/<college>/<course>-sem<N>/ (pages, oriented, extracted).
    Kept apart per course so two colleges with a 'physics-1' subject never overwrite each other."""
    root = Path(__file__).resolve().parent.parent
    return root / "data" / "work" / m["college"]["id"] / f"{m['course']['id']}-sem{m['course']['semester']}"
