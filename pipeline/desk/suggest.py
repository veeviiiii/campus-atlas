"""Turn the model's readings (reader.py) and the picture matches (dupes.py) into suggested decisions.

A suggestion is "sure" when nothing about it needs a second look: every field matched, nothing
worked out from a guess, or a page that only continues the paper before it, or a copy found by its
picture. "Accept all sure pages" takes those in one go and leaves the doubtful ones to the maintainer.

No model calls here (what the model was asked about subjects is kept by judge.py and only put in
here). The printed exam title, subject, course, semester and date become an exam kind,
a subject id, a course id, a semester, a session and an exam date (and a class section when the
course or semester line prints one, "I Semester (Section-B)"), matched the way the pipeline
matches them (subjects by name and aliases, never by course code). What cannot be matched stays
empty, with a note saying what was printed. The maintainer accepts or changes every suggestion. What the paper does not print (often the year) is taken
from the file's name and folders when they say it ('Sem 3 Int1 2k25.pdf'), with a note saying so. A
paper that prints its year nowhere, not even in the file name, is suggested as Use with "No year
printed" (session "undated"), never as sure.
"""

import re
from typing import Callable

from pipeline.desk import judge
from pipeline.desk.decisions import SKIP_REASONS, UNDATED, Desk, pieces
from pipeline.manifest import date_problem, match_exam, match_subject, session_of

ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}
WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}
MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
# Short forms printed on papers -> the words in the course list (catalog/davv.json).
COURSE_WORDS = {"ai": "artificial intelligence", "ds": "data science", "aids": "artificial intelligence data science",
                "ml": "machine learning", "cs": "computer science", "cse": "computer science",
                "it": "information technology", "iot": "internet of things"}
COURSE_STOP = {"and", "of", "in", "the", "with", "years", "year", "yrs", "yr", "integrated", "int", "dual", "hons",
               "honours", "programme", "program", "course", "degree", "five", "four", "three"}
SESSION = r"\b((?:19|20)\d{2})\s*[-–/]\s*(\d{4}|\d{2})\b"
SKIP_FOR = {"answer sheet": "answer sheet"}  # any other kind that is not a question paper: "not a question paper"
QUOTE = "'\"‘’“”"
# "Section-B", "Section 'A'", "Sec. B", "SECTION: A"; a second letter after it ("Section A & B") is caught too
CLASS_SECTION = re.compile(rf"\bsec(?:tion)?s?\b\.?\s*[-–—:]?\s*[{QUOTE}]?([a-z])(?![a-z0-9])[{QUOTE}]?(\s*(?:&|and|,|/|\+)\s*[{QUOTE}]?[a-z](?![a-z0-9]))?", re.I)


def _number(tok: str) -> int | None:
    if tok in WORDS:
        return WORDS[tok]
    tok = re.sub(r"(st|nd|rd|th)$", "", tok)
    if tok.isdigit():
        return int(tok) if 1 <= int(tok) <= 12 else None
    return ROMAN.get(tok)


def parse_semester(text: str | None) -> int | None:
    """'Semester-III', 'III Sem', '5th Semester', 'Fifth Semester', 'Sem. V', 'VII' -> the number."""
    if not text:
        return None
    toks = re.findall(r"[a-z0-9]+", text.lower())
    for i, t in enumerate(toks):
        if t.startswith("sem"):
            for j in (i + 1, i - 1):
                if 0 <= j < len(toks) and (n := _number(toks[j])):
                    return n
    return _number(toks[0]) if len(toks) == 1 else None


def parse_date(text: str | None) -> str | None:
    """A printed date -> "YYYY-MM", or "YYYY" when only the year is printed. Day first (12/10/2025 is October)."""
    if not text:
        return None
    s = re.sub(SESSION, lambda m: " " if parse_session(m[0]) else m[0], text.lower())  # "2024-25" is a session, not a date
    m = re.search(r"\b(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{4}|\d{2})\b", s)
    if m and 1 <= int(m[2]) <= 12:
        y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        return f"{y}-{int(m[2]):02d}"
    m = re.search(r"\b((?:19|20)\d{2})\s*[./-]\s*(\d{1,2})\b", s)  # 2025-10
    if m and 1 <= int(m[2]) <= 12:
        return f"{m[1]}-{int(m[2]):02d}"
    m = re.search(r"(?<![a-z])(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[\s,/'-]*((?:19|20)\d{2})\b", s)  # 'Dec 2024', '26Feb2024'
    if m:
        return f"{m[2]}-{MONTHS[m[1]]:02d}"
    # '26Feb24', '26 Feb 24': a two-digit year counts only with a day before the month (else 'Feb 24' is a day)
    m = re.search(r"(?<!\d)\d{1,2}[\s./-]*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[\s,./'-]*(\d{2})(?!\d)", s)
    if m:
        return f"{2000 + int(m[2])}-{MONTHS[m[1]]:02d}"
    m = re.search(r"\b((?:19|20)\d{2})\b", s)
    return m[1] if m else None


def parse_session(text: str | None) -> str | None:
    """'2024-25', 'Session 2024-2025', '2024–25' -> "2024-25" (only a pair of years in a row)."""
    if not text:
        return None
    m = re.search(SESSION, text)
    if not m:
        return None
    a, b = int(m[1]), int(m[2][-2:])
    return f"{a}-{b:02d}" if b == (a + 1) % 100 else None


def session_from_years(text: str | None) -> str | None:
    """Two years in a row written apart ('2023 2024', '2023 & 2024', '2k23 2k24'): most often the
    session, "2023-24". None unless they are the only two years in the text and follow each other."""
    if not text:
        return None
    s = re.sub(r"(?<![a-z0-9])2k(\d{2})(?!\d)", r"20\1", text.lower())  # 2k24 -> 2024
    s = re.sub(r"(?<!\d)((?:19|20)\d{2})\s*[-–/]\s*(\d{2})(?!\d)", lambda m: f"{m[1]} {m[1][:2]}{m[2]}", s)  # batch 2023-28: 2028 too
    years = sorted({int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", s)})
    return f"{years[0]}-{years[1] % 100:02d}" if len(years) == 2 and years[1] == years[0] + 1 else None


def parse_class_section(text: str | None) -> str:
    """The class section a header prints: "I Semester (Section-B)", "Section 'A'", "Sec. B" -> "B". "" when it
    prints none, or a paper for two sections ("Section A & B"). Only for the course and semester lines,
    never for question text (a question paper's own "SECTION A" heading is not a class section)."""
    if not text:
        return ""
    hits = CLASS_SECTION.findall(text)
    letters = {h[0].upper() for h in hits}
    return letters.pop() if len(letters) == 1 and not any(h[1] for h in hits) else ""


def session_from_year(year: int, semester: int | None, kind: str) -> str | None:
    """The session when a paper prints only a year. Odd semesters run July to December (their End Sem
    can fall in December or January, so it is not guessed); even semesters January to June."""
    if not semester or not kind:
        return None
    if semester % 2 == 0:
        return f"{year - 1}-{year % 100:02d}"
    if kind != "end":
        return f"{year}-{(year + 1) % 100:02d}"
    return None


def plain_name(source: str) -> str:
    """A source's path in plain words: no extension, separators as spaces, 2k24 as 2024, Sem1 as sem 1,
    Int1 as internal 1."""
    s = source.lower()
    s = re.sub(r"\.(pdf|jpe?g|png|webp)$", "", s)
    s = re.sub(r"\(\d+\)", " ", s)  # "(1)": a second download of the same file
    s = re.sub(r"[_./\\]+", " ", s)
    s = re.sub(r"(?<![a-z0-9])2k(\d{2})(?!\d)", r"20\1", s)  # 2k24 -> 2024
    s = re.sub(r"endsem\w*", " end sem ", s)  # ENDSEMQP
    s = re.sub(r"(\d)(st|nd|rd|th)?(sem)", r"\1\2 \3", s)  # 1stSem -> 1st sem
    s = re.sub(r"(sem|semester)(\d)", r"\1 \2", s)  # Sem1 -> sem 1
    s = re.sub(r"\b(int|internal|mst|test|ut)\s*-?\s*(\d)\b", r"internal \2", s)  # Int1 -> internal 1
    return re.sub(r"\b(i{1,3}|l{1,3})\s*-?\s*(int|internal|mst|test)\b", lambda m: f"internal {len(m[1])}", s)  # "ll-internal": II


def from_name(source: str) -> dict:
    """What a source's path inside the folder says: {"semester", "kind", "session", "date"}, None where
    it says nothing. 'M.tech_Sem1_ENDSEMQP_2k24-25.pdf' -> semester 1, end, session 2024-25;
    'Sem 3 Int1 2k25.pdf' -> semester 3, mst1, date 2025; '1st sem ll-internal.pdf' -> semester 1, mst2."""
    s = plain_name(source)
    session = parse_session(s)
    years = set(re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", re.sub(SESSION, " ", s)))
    # Two years in a row in the file's own name, "Mid Term 2023 2024": most often the session. Not with a
    # year from a folder (it may be the batch's), not next to "batch", not with a month (the date decides).
    own = plain_name(re.split(r"[/\\]", source)[-1])
    month = len(parse_date(own) or "") == 7 or re.search(r"(?<!\d)[0-3]?\d[\s-]+(?:0?[1-9]|1[0-2])[\s-]+(?:19|20)\d{2}(?!\d)", own)  # 15.09.2025
    two_years = not session and len(years) == 2 and "batch" not in s and not month and session_from_years(own) is not None
    if two_years:
        session = session_from_years(own)
    date = parse_date(s) if not session and len(years) == 1 else None
    nth = r"(?:\d{1,2}(?:st|nd|rd|th)?|[ivx]+|" + "|".join(WORDS) + ")"
    exam = re.sub(rf"(?:\b{nth}[\s-]+)?\bsem(?:ester)?\b(?:[\s-]+{nth}\b)?", " ", s)  # "Second Sem", "sem 3rd": the semester, not a test number
    return {"semester": parse_semester(s), "kind": match_exam(exam), "session": session, "date": date,
            "years": sorted(years),  # every year it names, apart from a session written as one
            "two_years": two_years}  # the session is two years in a row written apart: most often, not always


def course_words(name: str) -> set[str]:
    s = re.sub(r"[^a-z0-9]+", " ", name.lower().replace(".", "").replace("&", " and "))
    words = " ".join(COURSE_WORDS.get(t, t) for t in s.split())
    return {w for w in words.split() if w not in COURSE_STOP and not w.isdigit()}


def match_course(name: str | None, courses: list[dict]) -> str | None:
    """The one course in the course list whose name shares most words with the printed name, or None
    when none is close or two are equally close (B.Com. is taught in two schools)."""
    if not name:
        return None
    printed = course_words(name)
    if not printed:
        return None
    scored = sorted(((len(printed & (w := course_words(c["name"]))) / len(printed | w), c["id"]) for c in courses), reverse=True)
    if not scored or scored[0][0] < 0.5 or (len(scored) > 1 and scored[0][0] - scored[1][0] < 0.15):
        return None
    return scored[0][1]


def _blank(rotation: int = 0) -> dict:
    return {"status": "todo", "reason": "", "continues": False, "course": "", "semester": None, "subject": "", "kind": "",
            "session": "", "class_section": "", "rotation": rotation, "date": "", "printed": "", "new_subject": "", "notes": [], "error": "", "sure": False,
            # what judge.py worked out: how ("questions" / "name"), the other name, and whether nothing else is in doubt
            "doubts": 0, "worked": "", "alias": "", "same_as": "", "likely": False}


def part_suggestion(reading: dict, ctx: dict, courses: list[dict], subjects_for: Callable[[str, int], list[dict]],
                    source: str = "") -> dict:
    """Suggested fields for one part from its reading {"rotation", "kind", "paper", "error"}.
    ctx: the course and semester of the page before, for a paper that does not print them.
    source: the file's path in the folder, for what the paper does not print (from_name)."""
    s = _blank(reading.get("rotation", 0))
    s["error"] = reading.get("error", "")
    kind = reading.get("kind", "")
    if not kind:
        return s
    if kind != "question paper":
        s.update(status="skip", reason=SKIP_FOR.get(kind, "not a question paper"))
        s["notes"].append(f"the model sees {'an' if kind[0] in 'aeiou' else 'a'} {kind}")
        return s
    paper = reading.get("paper") or {}
    if not paper.get("has_header", True):
        s.update(status="use", continues=True, sure=not s["error"])
        s["notes"].append("no printed header: the next page of the paper before it")
        return s
    s["printed"] = " · ".join(paper[k] for k in ("exam_title", "subject_name", "course_name", "semester", "date", "year") if paper.get(k))
    sems = {c["id"]: c["years"] * 2 for c in courses}
    doubts = 0  # things worked out from a guess or not matching what is printed

    printed_course = paper.get("course_name")  # without its class section, "(Section-B)", which is not part of the course's name
    course = match_course(CLASS_SECTION.sub(" ", printed_course) if printed_course else printed_course, courses)
    if not course and ctx.get("course"):
        course = ctx["course"]
        s["notes"].append("course as the page before" + (f' (printed: "{paper["course_name"]}")' if paper.get("course_name") else ""))
    s["course"] = course or ""

    named = from_name(source)
    sem = parse_semester(paper.get("semester")) or parse_semester(paper.get("course_name"))
    if sem and named["semester"] and named["semester"] != sem:
        s["notes"].append(f"the file name says semester {named['semester']}, the paper {sem}")
        doubts += 1
    if not sem and named["semester"]:
        sem = named["semester"]
        s["notes"].append("semester from the file name")
    if sem and course and sem > sems.get(course, 12):
        s["notes"].append(f"semester {sem} is printed, but the course has {sems[course]}")
        sem = None
        doubts += 1
    if not sem and course and ctx.get("course") == course and ctx.get("semester"):
        sem = ctx["semester"]
        s["notes"].append("semester as the page before")
    s["semester"] = sem
    # "I Semester (Section-B)": one class section's paper of its sitting. Read from these two header lines only.
    s["class_section"] = parse_class_section(" · ".join(paper[k] for k in ("course_name", "semester") if paper.get(k)))

    s["kind"] = match_exam(paper.get("exam_title")) or ""
    if s["kind"] and named["kind"] and named["kind"] != s["kind"]:
        s["notes"].append(f"the file name says {named['kind']}, the paper {s['kind']}")
        doubts += 1
    if not s["kind"] and named["kind"]:
        s["kind"] = named["kind"]
        s["notes"].append("exam from the file name")

    date = parse_date(paper.get("date"))
    session = parse_session(paper.get("year")) or parse_session(paper.get("date"))
    # Two years in a row printed apart, "2023 2024": most often the session, so a note to check. Not when a
    # month is printed ("Nov 2022 - Feb 2023"): the date gives the session.
    if not session and not (date and len(date) == 7):
        for f in ("year", "date"):
            if two := session_from_years(paper.get(f)):
                session = two
                if f == "date" and date and len(date) == 4:  # "2023": only the first of the two years
                    date = None
                s["notes"].append(f'"{paper[f]}" is printed: taken as the session {two}')
                doubts += 1
                break
    where = "printed"
    if not date and not session and (named["session"] or named["date"]):
        date, session, where = named["date"], named["session"], "in the file name"
        if named["two_years"]:
            s["notes"].append(f"the file name has {' and '.join(named['years'])}: taken as the session {session}")
            doubts += 1
        else:
            s["notes"].append("year from the file name")
    if not session and date and len(date) == 7:
        session = session_of(date)
    elif session and date and date_problem(date, session):  # Write's own rule: a year alone must be one of the session's too
        s["notes"].append(f"the date {date} is not in the printed session {session}")
        doubts += 1
    if not session and date:
        session = session_from_year(int(date), sem, s["kind"])
        s["notes"].append(f"only the year {date} is {where}: " + (f"session {session} worked out from the semester" if session else "pick the session"))
        doubts += 1
    s["session"], s["date"] = session or "", date or ""

    name = paper.get("subject_name")
    if course and sem and name:
        subs = subjects_for(course, sem)
        s["subject"] = (match_subject({"subjects": subs}, name) if subs else None) or ""
        if not s["subject"]:  # another spelling of one subject's name: "Maths-II (IT-201)" for "Mathematics II"
            alike = [x["id"] for x in subs if judge.name_key(name) in {judge.name_key(n) for n in [x["name"], *x.get("aliases", [])]}]
            s["subject"] = alike[0] if len(alike) == 1 else ""
        if not s["subject"]:
            s["new_subject"] = name
            s["notes"].append(f'"{name}" is not a subject of this semester yet: accepting adds it')

    held = []
    if not date and not session:
        unread = paper.get("date") or paper.get("year")  # printed, but no year could be read from it
        if unread:
            s["notes"].append(f'"{unread}" is printed, but no year could be read from it: set Session')
        elif named["years"]:  # the file name has years, but not one year or one session (2022 and 2024)
            s["notes"].append(f"the file name has {' and '.join(named['years'])}: pick the session")
        if s["kind"] and name and not unread and not named["years"]:
            # No date or year on the paper or in its file name, the rest of its header read: it goes in as
            # "No year printed" (export: <kind>-undated). A year is never worked out, but another paper of
            # the same sitting may print it, so this always wants a look.
            s["session"] = UNDATED
            s["notes"].append("no year on the paper or in the file name: No year printed"
                              " (if another paper of the same sitting prints the year, set Session instead)")
            doubts += 1
        else:  # a year it could not read, or its test or subject not read either (the year may be in what was not)
            held.append("no year")
    if not s["kind"]:
        held.append("no test number")
    if not name:
        held.append("no subject")
    s.update(status="held" if held else "use", reason=", ".join(held), doubts=doubts)
    s["sure"] = (not held and not doubts and not s["error"] and not s["new_subject"]
                 and all(s[k] for k in ("course", "semester", "subject", "kind", "session")))
    return s


def suggestions(desk: Desk, keys: list[str], courses: list[dict], subjects_for: Callable[[str, int], list[dict]],
                dupes: dict[str, dict], worked: bool = True) -> dict[str, dict]:
    """Suggested decisions for every page with a reading or a picture match, in desk order:
    {key: {"model", "rotation", "split", "parts": [...], "error", "duplicate"}}. A paper that does not
    print its course takes the course (and semester) of the page before it, decided or suggested.
    worked: also put in what judge.py worked out (a subject not printed, two names of one subject,
    a paper photographed twice); False gives the suggestions as the pages alone make them."""
    decided: dict[str, list] = {}
    for p in pieces(desk, keys):
        decided.setdefault(p.key, []).append(p)
    out, ctx = {}, {}
    for key in keys:
        pg = desk.page(key)
        reading, dup = desk.reads.get(key), dupes.get(key)
        if reading or dup:
            if reading:
                parts = []
                for r in reading.get("parts") or []:  # the lower half of a page follows the upper one
                    parts.append(part_suggestion(r, ctx, courses, subjects_for, key[:key.rindex("#")]))
                    ctx = _follow(ctx, parts[-1])
                parts = parts or [_blank(pg.rotation)]
                sug = {"model": reading.get("model", ""), "rotation": reading.get("rotation", pg.rotation),
                       "split": reading.get("split", pg.split), "parts": parts, "error": reading.get("error", "")}
            else:
                sug = {"model": "", "rotation": pg.rotation, "split": pg.split, "parts": [_blank(p.rotation) for p in pg.parts], "error": ""}
            if dup:  # judge.name_copies gives it its reason: a second photo of the page before it, or another copy
                sug["duplicate"] = dup
                other = desk.page(dup["of"]).parts
                # the maintainer skipped the other photo, or a part of it, for a reason of their own (blurred), not as
                # a copy: they choose
                own = [p for p in other if p.status == "skip" and p.reason.strip().lower() not in SKIP_REASONS]
                for s in sug["parts"]:
                    s.update(status="skip", reason="duplicate", continues=False, sure=not own,
                             copy={"of": [dup["of"], -1], "note": f"looks the same as {dup['label']}", "otherwise": "", "check": ""})
                    if own:
                        s["notes"].append(f"you skipped {'part of ' if len(own) < len(other) else ''}{dup['label']} "
                                          f"({own[0].reason.strip() or 'no reason given'}): use this copy instead if it is the one to keep")
            out[key] = sug
        if any(p.decision.status != "todo" for p in decided.get(key, [])):  # what the maintainer decided wins
            for p in decided[key]:
                ctx = _follow(ctx, {"status": p.decision.status, "continues": False, "course": p.decision.course, "semester": p.decision.semester})
    if worked:
        judge.apply(desk, keys, out, subjects_for)
    judge.name_copies(desk, keys, out)
    return out


def _follow(ctx: dict, s: dict) -> dict:
    """The course and semester a later paper without them takes: from the last used or held one."""
    if s["status"] in ("use", "held") and not s["continues"] and s["course"]:
        return {"course": s["course"], "semester": s["semester"]}
    return ctx
