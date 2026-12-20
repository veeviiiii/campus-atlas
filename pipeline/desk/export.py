"""Turn the desk's decisions into the pipeline's inputs.

One PDF per course-semester, session and exam, named <course>-sem<N>_<session>_<exam>.pdf, in
data/raw/<school>/<course>/sem<N>/, merged into that folder's manifest.yaml (made from intake's
template if missing). Then `intake check` on every manifest it touched.

An exam with no date given (no paper of it prints one) goes in by its session with date null, with
the other papers of that test and year; only a date that is given is checked.

A paper with no year printed (session "undated") goes in exam <kind>-undated, with no date. A second
such paper of the same subject and exam is another sitting, so it goes in <kind>-undated-2 (PDF
..._undated-2_<exam>.pdf), and so on; the desk's numbers start after any the manifest already has.
A paper with a class section is no different: nothing printed shows two no-year papers are one sitting.

A paper with a class section (it prints "(Section-B)") gets `class_section: B` on its first page. Two of
the desk's papers of one subject in one exam that the pipeline would refuse (manifest.same_sitting_twice:
no section on both, the same section, or a section on one only) stop the Write before anything is written.

The merge edits the manifest as text, so every comment and line already in it stays as it is. The
desk only changes what it added itself, recorded in desk-decisions.json under `written`: its exams,
subjects and files, and its "Held back" lines in the header comment. Writing again replaces those in
place; an existing exam id is never renamed or moved, and the desk's own exams keep the ids it gave
them while their session and kind are still wanted, whatever another desk (folder) wrote since. An exam
or subject the desk added that a file it did not write uses now is left as it is while that file uses it
(never moved, re-dated or removed); the desk takes it back once none does. Each desk's "Held back" note
carries an id the desk keeps, so two desks with one name keep their notes apart. A PDF name already used by a file the desk did not
write gets _2, _3 (the desk never adds pages to a PDF it did not make).

Each file entry the desk writes carries that id too (`# made by the intake desk from "papers" (note 1a2b3c4d)`).
Under a name in this desk's record, an entry with another desk's id is that desk's: a name of its own freed by
hand that another folder then took, or a PDF with the same bytes as its own (the same photo filed twice). One
with its own id is its own, and so is its PDF, which is drawn again if it was replaced by hand. An entry with no
id (written by hand, or by a desk older than ids), and every entry of a record with no id (left by a desk older
than ids, or restored from an older backup), goes by the record and the PDF it wrote, and the next Write gives
it the id. An entry under a name the record does not have is another's, whatever its id (renamed by hand, say).

The pipeline reads the manifests and PDFs on disk, never the decisions. So the desk shows Write as done
only while those are what a Write would leave now (freshness): a change made since, on the desk or
not, needs another Write first. A Write that stops midway leaves both what the desk wrote before and
what it was writing counted as its own, so the next Write replaces them in place. What it had only
planned (a PDF name, exam or subject not on disk yet, a PDF it was removing, or an exam or subject it had
removed from the manifest) is its own once the manifest shows its paper there, and another desk's once
that desk's paper is there instead.
"""

import contextlib
import hashlib
import io
import itertools
import json
import os
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import yaml

from pipeline import intake
from pipeline.desk.decisions import SECOND_PHOTO, SESSION, UNDATED, Desk, Piece, different_sections, exam_key, pieces, save
from pipeline.desk.geometry import render_part
from pipeline.desk.sources import Source, load_page, page_key, stamp
from pipeline.manifest import EXAM_KINDS, date_problem, exam_kind, is_undated, same_sitting_twice, session_of, undated_id, undated_number
from pipeline.manifest import papers as manifest_papers

KIND_NAMES = {"mst1": "MST-1", "mst2": "MST-2", "mst3": "MST-3", "end": "End Sem"}
OLDER_DESK = "written by an older desk: write once more, so the desk can tell from now on"
NO_ID = "its entries in the manifest have no id of this desk (an older desk wrote them, or a hand edit took it away): write once more"
SUBJECT_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


# ---------------------------------------------------------------- names and exam ids

def pdf_base(course: str, semester: int, session: str, kind: str) -> str:
    return f"{course}-sem{semester}_{session}_{kind}"


def is_slot(session: str) -> bool:
    """A group of papers with no year printed: "undated", "undated-2", ..."""
    return session == UNDATED or session.startswith(UNDATED + "-")


def slot_number(session: str) -> int:
    return 1 if session == UNDATED else int(session.rsplit("-", 1)[1])


def session_label(session: str) -> str:
    """"2024-25", or "no year printed" / "no year printed (2)"."""
    if not session or not is_slot(session):
        return session
    n = slot_number(session)
    return "no year printed" + (f" ({n})" if n > 1 else "")


def file_name(folder: Path, base: str, foreign: set[str], owned: set[str], assigned: set[str]) -> str:
    """<base>.pdf, or <base>_2.pdf, _3... when a file the desk did not write already has the name. A name
    the desk gave this exam's PDF before stays, even once a lower one is free (another desk's PDF gone)."""
    mine = re.compile(re.escape(base) + r"(?:_([2-9]|[1-9]\d+))?\.pdf")
    kept = sorted((x for x in owned if mine.fullmatch(x) and x not in assigned and x not in foreign), key=lambda x: int(mine.fullmatch(x)[1] or 1))
    if kept:
        return kept[0]
    for n in itertools.count(1):
        name = f"{base}.pdf" if n == 1 else f"{base}_{n}.pdf"
        if name in assigned or name in foreign:
            continue
        if name in owned or not (folder / name).exists():
            return name
    raise AssertionError("unreachable")


def _session(e: dict) -> str | None:
    if e.get("session"):
        return str(e["session"])
    try:
        return session_of(str(e.get("date", "")))
    except ValueError:
        return None


def assign_exam_ids(existing: list[dict], wanted: list[tuple[str, str]], own: list[dict] = ()) -> dict[tuple[str, str], str]:
    """(session, kind) -> exam id. An exam already in the manifest keeps its id. Otherwise the manifest's
    first year uses the bare kind (mst1, end) and every other year adds its session (end-2024-25). In a
    manifest with no exams yet, the newest session the desk adds counts as the first year. A paper set in
    another semester (set_in_semester) is never reused: it is that semester's sitting, not this one's.
    A no-year exam never goes into one the desk did not write; a new one comes after every no-year exam
    of its kind already there.
    own: the desk's own exams in the manifest (the ones it wrote last time; one that a paper the desk did
    not write uses now is in `existing` too). Each keeps its id while its session and kind are still
    wanted (a no-year one: while that many are). So another desk writing the same manifest, or this desk
    adding a newer year, never moves one of its ids (an id the site has shown stays)."""
    own_ids = {str(e.get("id")) for e in own}
    taken = {str(e.get("id")) for e in existing} - own_ids  # the exams that are not the desk's
    own = [e for e in own if e.get("set_in_semester") is None]
    want = set(wanted)
    existing = [e for e in existing if e.get("set_in_semester") is None]
    existing += [e for e in own if not is_undated(str(e.get("id"))) and (_session(e), exam_kind(str(e.get("id")))) in want
                 and str(e.get("id")) not in {str(x.get("id")) for x in existing}]
    plain = {_session(e) for e in existing if e.get("id") in EXAM_KINDS}
    base = max(plain - {None}) if plain - {None} else max((s for s, _ in wanted if not is_slot(s)), default=None)
    ids = {str(e.get("id")) for e in existing}
    out = {}
    for s, k in wanted:
        if is_slot(s):
            mine = sorted((str(e.get("id")) for e in own if is_undated(str(e.get("id"))) and exam_kind(str(e.get("id"))) == k), key=undated_number)
            n = slot_number(s)
            after = max((undated_number(x) for x in taken | set(mine) if is_undated(x) and exam_kind(x) == k), default=0)
            out[(s, k)] = mine[n - 1] if n <= len(mine) else undated_id(k, after + n - len(mine))
            continue
        hit = next((str(e["id"]) for e in existing if _session(e) == s and exam_kind(str(e.get("id"))) == k), None)
        out[(s, k)] = hit or (k if s == base and k not in ids else f"{k}-{s}")
    return out


# ---------------------------------------------------------------- manifest text

def scalar(s: str) -> str:
    """s as a YAML value: plain when that reads back as the same text, else double-quoted."""
    try:
        if s and "#" not in s and yaml.safe_load(f"k: {s}") == {"k": s} and yaml.safe_load(f"[{s}]") == [s]:
            return s
    except yaml.YAMLError:
        pass
    return json.dumps(s, ensure_ascii=False)


def exam_lines(e: dict, ind: int) -> list[str]:
    if e["session"] is None:
        return [" " * ind + f'- {{id: {e["id"]}, name: {e["name"]}, date: null, session: null}}   # no year printed']
    if e["date"] is None:
        return [" " * ind + f'- {{id: {e["id"]}, name: {e["name"]}, date: null, session: "{e["session"]}"}}   # no date printed']
    return [" " * ind + f'- {{id: {e["id"]}, name: {e["name"]}, date: "{e["date"]}", session: "{e["session"]}"}}']


def subject_lines(s: dict, ind: int) -> list[str]:
    pad = " " * (ind + 2)
    return [" " * ind + f"- id: {s['id']}", pad + f"name: {scalar(s['name'])}", pad + f"aliases: [{', '.join(scalar(a) for a in s['aliases'])}]"]


def file_lines(f: dict, ind: int) -> list[str]:
    pad = " " * (ind + 2)
    out = [" " * ind + f"- file: {f['file']}" + (f"   # {f['comment']}" if f.get("comment") else ""), pad + f"exam: {f['exam']}", pad + "pages:"]
    for p in f["pages"]:
        # class_section on a paper's first page only: its continuing pages take it.
        # rotation 0: the desk has already turned the page the way the maintainer set, so the pipeline does not ask
        section = f", class_section: {p['class_section']}" if p.get("class_section") and not p["continues"] else ""
        line = pad + f"  - {{page: {p['page']}, subject: {p['subject']}" + (", continues_previous: true" if p["continues"] else "") + section + ", rotation: 0}"
        out.append(line + (f"   # {p['comment']}" if p.get("comment") else ""))
    return out


def _section(lines: list[str], key: str) -> tuple[int, int]:
    """(line of `key:`, line after the section's last non-blank line). ValueError if there is none."""
    for start, line in enumerate(lines):
        if re.match(rf"{key}:\s*(\[\]\s*)?(#.*)?$", line):
            if re.match(rf"{key}:\s*\[\]", line):
                lines[start] = f"{key}:"  # `subjects: []` -> a block list the desk can add to
            end = next((i for i in range(start + 1, len(lines)) if lines[i] and not lines[i][0].isspace()), len(lines))
            while end > start + 1 and not lines[end - 1].strip():
                end -= 1
            return start, end
    raise ValueError(f"the manifest has no `{key}:` section")


def _indent(lines: list[str], start: int, end: int) -> int:
    """Indent of the section's list items (2 in every manifest so far)."""
    for line in lines[start + 1:end]:
        m = re.match(r"(\s*)-\s", line)
        if m:
            return len(m.group(1))
    return 2


def _item(lines: list[str], start: int, end: int, field_: str, value: str) -> tuple[int, int] | None:
    """Lines [i, j) of the list item `- field: value ...` or `- {field: value, ...}` in the section."""
    pat = re.compile(rf"(\s*)-\s*(\{{\s*)?{field_}:\s*[\"']?{re.escape(value)}[\"']?\s*([,}}#]|$)")
    for i in range(start + 1, end):
        m = pat.match(lines[i])
        if m:
            ind, j = len(m.group(1)), i + 1
            if not m.group(2):  # block style: the item goes on while lines are indented deeper
                while j < end and lines[j].strip() and len(lines[j]) - len(lines[j].lstrip()) > ind:
                    j += 1
            return i, j
    return None


def _sync(lines: list[str], key: str, field_: str, items: list[tuple[str, Callable[[int], list[str]]]], before: list[str], gap: bool = False) -> None:
    """Put the desk's items into section `key`: replace its earlier version in place, append new ones
    at the end, remove the ones it wrote before and no longer wants. items: (name, lines(indent))."""
    want = {name for name, _ in items}
    for name in before:
        if name in want:
            continue
        span = _item(lines, *_section(lines, key), field_, name)
        if span:
            i, j = span
            if gap and i > 0 and not lines[i - 1].strip():
                i -= 1  # and the blank line before it
            del lines[i:j]
    for name, make in items:
        start, end = _section(lines, key)
        new = make(_indent(lines, start, end))
        span = _item(lines, start, end, field_, name)
        if span:
            lines[span[0]:span[1]] = new
        else:
            lines[end:end] = ([""] if gap and end > start + 1 else []) + new


def drop_placeholders(lines: list[str]) -> None:
    """Remove the template's TODO exams and TODO subject when nothing uses them."""
    m = yaml.safe_load("\n".join(lines)) or {}
    used_exams = {f.get("exam") for f in m.get("files") or []}
    used_subjects = {p.get("subject") for f in m.get("files") or [] for p in f.get("pages") or []}
    for key, things, used in (("exams", m.get("exams"), used_exams), ("subjects", m.get("subjects"), used_subjects)):
        for t in things or []:
            if "TODO" in " ".join(str(v) for v in t.values()) and t.get("id") not in used:
                span = _item(lines, *_section(lines, key), "id", str(t.get("id")))
                if span:
                    del lines[span[0]:span[1]]


def held_marker(desk_name: str, note: str = "") -> str:
    """The first line of a desk's "Held back" note. note: the id the desk keeps for it (`written`), which
    tells it from the note of another folder with the same name; a note from before notes had one has none."""
    known = f"; note {note}" if note else ""
    return f'# Held back by the intake desk from "{desk_name}" (not listed below until the missing detail is known{known}):'


def made_by(desk_name: str, note: str) -> str:
    """The comment on the first line of each file entry the desk writes. note: the same id as its "Held back"
    note (held_marker), which tells its entries from those of every other folder, one with the same name too."""
    return f'made by the intake desk from "{desk_name}" (note {note})'


# Read wherever it is on the line and whatever its case or quotes, so a note added by hand does not hide it.
MADE_BY = re.compile(r"#\s*made by the intake desk from .*?\(note ([0-9a-f]{8})\)", re.I)


def writers(lines: list[str], files: set[str]) -> dict[str, str]:
    """file -> the id in the comment of its entry (made_by), "" for an entry with none (written by hand, or by
    a desk older than ids): read from the line the merge replaces (_item)."""
    out = {}
    section = _section(lines, "files") if files else (0, 0)
    for name in files:
        span = _item(lines, *section, "file", name)
        hit = MADE_BY.search(lines[span[0]]) if span else None
        out[name] = hit[1].lower() if hit else ""
    return out


def held_lines(held: list[str]) -> list[str]:
    """The held-back parts as the manifest's comment shows them: one line each, whatever the note."""
    return [" ".join(h.splitlines()) for h in held]


def held_mine(before: dict) -> list:
    """While this desk's "Held back" note may still be one with no id (held_marker), the lines it may have
    in the manifest now (`written`, held_lines): what its last Write left or, after a Write that stopped,
    any it may have left. None stands for a record from a desk older than this one, whose note is the
    first with its name. None at all once a whole Write has given the note its id."""
    if "held_any" in before:
        return list(before["held_any"])
    if before.get("note"):
        return []
    if "held" in before:
        return [before["held"]]
    return [None]


def set_held(lines: list[str], desk_name: str, held: list[str], mine: list = (None,), note: str = "") -> None:
    """This desk's "Held back" lines in the header comment: replaced where they are, added at the end of
    the header comment when there are none yet, removed when nothing is held back. Writing again with the
    same pages so gives the same text, whatever other desks added since. The desk knows its note by its id
    (note, held_marker), which tells it from another desk's note of the same name (two folders both called
    "papers", say), and a note from before notes had an id by the lines it may have now (mine, held_mine).
    Such a note no longer as the desk wrote it (edited by hand) is left as it is: it could be the other
    desk's, so the desk adds its own again."""
    marker, legacy = held_marker(desk_name, note), held_marker(desk_name)
    block = [marker] + [f"#   - {x}" for x in held_lines(held)]
    blocks = {marker: [], legacy: []}
    for i, line in enumerate(lines):
        if line in blocks:
            j = i + 1
            while j < len(lines) and lines[j].startswith("#   - "):
                j += 1
            blocks[line].append((i, j))
    ours = blocks[marker][0] if note and blocks[marker] else None
    for lines_were in sorted(mine, key=lambda c: c is None):  # its own lines first, then an older desk's rule
        if ours:
            break
        if lines_were is None:
            ours = blocks[legacy][0] if blocks[legacy] else None
        else:
            ours = next((b for b in blocks[legacy] if lines[b[0] + 1:b[1]] == [f"#   - {x}" for x in lines_were]), None)
    if ours:
        i, j = ours
        if held:
            lines[i:j] = block
        else:
            if i > 0 and lines[i - 1] == "#":
                i -= 1
            elif i == 0 and j < len(lines) and lines[j].strip() in ("", "#"):
                j += 1  # added to a manifest with no header comment: the blank line after it (or the next desk's "#")
            del lines[i:j]
    elif held:
        k = 0
        while k < len(lines) and lines[k].startswith("#"):
            k += 1
        lines[k:k] = (["#"] if k else []) + block + ([] if k else [""])


def merge(text: str, *, exams: list[dict], subjects: list[dict], files: list[dict], held: list[str], before: dict, desk_name: str, note: str = "") -> str:
    """The manifest with the desk's entries in it. exams / subjects / files: only the ones the desk owns
    (never one the manifest already had); before: what the desk wrote last time ({files, exams, subjects, held});
    note: the id of its "Held back" note (held_marker)."""
    lines = text.splitlines()
    drop_placeholders(lines)
    _sync(lines, "exams", "id", [(e["id"], lambda ind, e=e: exam_lines(e, ind)) for e in exams], before.get("exams", []))
    _sync(lines, "subjects", "id", [(s["id"], lambda ind, s=s: subject_lines(s, ind)) for s in subjects], before.get("subjects", []))
    _sync(lines, "files", "file", [(f["file"], lambda ind, f=f: file_lines(f, ind)) for f in files], before.get("files", []), gap=True)
    set_held(lines, desk_name, held, held_mine(before), note)
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- the plan

@dataclass
class Target:
    """Everything the desk writes for one course-semester."""

    course: dict  # catalog entry
    semester: int
    path: Path  # manifest.yaml
    text: str  # current manifest, or the template for a new one
    exists: bool
    before: dict  # what the desk wrote last time
    groups: dict = field(default_factory=dict)  # (session, kind) -> [Piece]
    held: list[str] = field(default_factory=list)
    files: list[dict] = field(default_factory=list)
    exams: list[dict] = field(default_factory=list)  # owned by the desk: added or updated
    kept_exams: list[dict] = field(default_factory=list)  # already in the manifest, used as they are
    subjects: list[dict] = field(default_factory=list)
    remove: list[str] = field(default_factory=list)
    handed: dict = field(default_factory=lambda: {"exams": [], "subjects": []})  # the desk's, used by a paper it did not write: left as they are
    sure: dict = field(default_factory=dict)  # files / exams / subjects -> the desk's for certain (not only planned by a Write that stopped)
    note: str = ""  # the desk's id in this manifest (its "Held back" note and file entries), the same from its first Write on
    unmarked: list[str] = field(default_factory=list)  # the desk's files listed with no id (written by a desk older than ids)

    @property
    def rel(self) -> str:
        return self.path.relative_to(intake.ROOT).as_posix()


@dataclass
class Plan:
    targets: list[Target] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)  # {piece, message}; nothing is written while there are any
    warnings: list[dict] = field(default_factory=list)
    undecided: int = 0
    held_nowhere: list[str] = field(default_factory=list)  # held back with no course or semester

    def problem(self, kind: str, message: str, piece: Piece | None = None) -> None:
        getattr(self, kind).append({"piece": piece.id if piece else None, "message": message})


def subject_names(t: Target, desk: Desk) -> dict[str, str]:
    m = yaml.safe_load(t.text) or {}
    names = {str(s.get("id")): str(s.get("name")) for s in m.get("subjects") or []}
    names.update({s["id"]: s["name"] for s in desk.subjects.get(f"{t.course['id']}/{t.semester}", [])})
    return names


def describe(d, names: dict[str, str]) -> str:
    """What is known about a held-back part: "Software Engineering, MST-2 2024-25"."""
    exam = " ".join(x for x in (KIND_NAMES.get(d.kind, ""), session_label(d.session)) if x)
    return ", ".join(x for x in (names.get(d.subject, d.subject), exam) if x)


def make_plan(folder: Path, desk: Desk, sources: list[Source], only: str = "") -> Plan:
    plan = Plan()
    targets: dict[tuple[str, int], Target] = {}

    def target(course_id: str, sem: int) -> Target:
        if (course_id, sem) not in targets:
            c = intake.find_course(course_id, sem)
            path = intake.manifest_path(c, sem)
            exists = path.exists()
            rel = path.relative_to(intake.ROOT).as_posix()
            text = path.read_text(encoding="utf-8") if exists else intake.template(c, sem).replace(
                "# Made by `python -m pipeline.intake new`.", "# Made by the intake desk (python -m pipeline.desk).")
            before = desk.written.get(rel, {"files": [], "exams": [], "subjects": [], "held": []})
            targets[(course_id, sem)] = Target(c, sem, path, text, exists, before)
        return targets[(course_id, sem)]

    keys = [page_key(s.id, n) for s in sources for n in range(1, s.pages + 1)]
    slots: dict[str, str] = {}  # piece id -> "undated", "undated-2", ... for papers with no year
    seen: dict[tuple, int] = {}  # (course, semester, exam, subject) -> no-year papers so far
    for p in pieces(desk, keys):
        d = p.decision
        if p.decision.continues and p.follows is None:
            plan.problem("errors", "continues the previous page, but there is no page of a paper before it", p)
            continue
        f = p.follows
        if d.status == "skip" and d.continues and f is not None and not f.decision.continues:
            # the next page of a skipped copy (decisions.pieces); said once per copy, at its first continuing page
            plan.problem("warnings", f"is skipped, and so is any page that continues it: it continues {f.label}, which is skipped "
                         f"({f.decision.reason.strip() or 'no reason given'}). If {f.label} is only another photo of a page of the "
                         f'paper before it (not the first page of another copy), give it the reason "{SECOND_PHOTO}": then this page '
                         "goes on with that paper. If this page starts a paper of its own, untick Continues here", p)
        if d.status == "todo":
            plan.undecided += 1
            continue
        if d.status == "skip":
            continue
        try:
            t = target(d.course, d.semester) if d.course and d.semester else None
        except ValueError as e:
            plan.problem("errors", str(e), p)
            continue
        if d.status == "held":
            reason = d.reason or "held back"
            line = f"{p.label}: {reason}" + "".join(f". {x}" for x in (describe(d, subject_names(t, desk)) if t else "", d.note) if x)
            (t.held if t else plan.held_nowhere).append(line)
            continue
        missing = [name for name, v in (("course", d.course), ("semester", d.semester), ("subject", d.subject), ("exam", d.kind), ("session", d.session)) if not v]
        if missing:
            plan.problem("errors", f"needs {', '.join(missing)} (or mark it skip / held back)", p)
        elif d.session != UNDATED and (not SESSION.fullmatch(d.session) or int(d.session[5:]) != (int(d.session[:4]) + 1) % 100):
            plan.problem("errors", f"session {d.session!r} should look like 2024-25", p)
        else:
            session = d.session
            if session == UNDATED:  # a second no-year paper of the same subject and exam is another sitting
                if d.continues and p.follows is not None and p.follows.id in slots:
                    session = slots[p.follows.id]
                else:
                    k = (d.course, d.semester, d.kind, d.subject)
                    seen[k] = seen.get(k, 0) + 1
                    session = UNDATED if seen[k] == 1 else f"{UNDATED}-{seen[k]}"
                slots[p.id] = session
            t.groups.setdefault((session, d.kind), []).append(p)

    for rel in desk.written:  # a semester the desk wrote to before, maybe with nothing now
        path = intake.ROOT / rel
        if path.exists():
            m = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            course = m.get("course") or {}
            try:
                target(course.get("id"), int(course.get("semester")))
            except (ValueError, TypeError):
                plan.problem("warnings", f"{rel}: could not read its course and semester, so the desk left it alone")

    for t in targets.values():
        _fill(t, desk, plan, only or folder.name)
    plan.targets = sorted(targets.values(), key=lambda t: (t.course["id"], t.semester))
    if plan.undecided:
        plan.problem("warnings", f"{plan.undecided} page(s) not decided yet (use, skip or held back): they are not written anywhere")
    for line in plan.held_nowhere:
        plan.problem("warnings", f"{line}: held back with no course and semester, so it is in desk-decisions.json only")
    return plan


def _fill(t: Target, desk: Desk, plan: Plan, desk_name: str) -> None:
    """Exams, subjects, files and removals for one course-semester."""
    lines = t.text.splitlines()
    drop_placeholders(lines)
    m = yaml.safe_load("\n".join(lines)) or {}
    folder = t.path.parent
    t.note = t.before.get("note") or secrets.token_hex(4)
    # What a Write that stopped had only planned (`claimed`: a PDF name, exam or subject it may not have
    # written, or a PDF it was removing) is this desk's once the manifest shows its own paper there, and
    # another desk's once that desk's paper is there instead: a PDF that is not the one this desk wrote,
    # listed under the name, or an exam or subject that another desk's paper uses and none of this desk's.
    claimed = {n: set(t.before.get(k) or []) for n, k in (("files", "claimed"), ("exams", "claimed_exams"), ("subjects", "claimed_subjects"))}
    marks, listed = t.before.get("pdfs") or {}, {str(f.get("file")) for f in m.get("files") or []}
    # A file entry the desk writes carries its id (made_by). Under a name in the record, one with another desk's
    # id is that desk's: a name of its own freed by hand that another folder took, or a PDF with the same bytes
    # as its own. One with this desk's id is its own, its PDF too, even replaced by hand (drawn again). An entry
    # with no id (written by hand, or by a desk older than ids) goes by the record, and a name the record only
    # claims by the PDF the desk wrote. So does every entry of a record with no id (left by a desk older than
    # ids, or restored from an older backup): it cannot tell its own id from another's, and its next Write
    # gives its entries the new one.
    known = t.before.get("note") or ""
    writer = writers(lines, listed)
    lost = {x for x in t.before["files"] if known and writer.get(x) and writer[x] != known}
    lost |= {x for x in claimed["files"] if x in listed and not writer[x] and not ((folder / x).is_file() and same_pdf(folder / x, marks.get(x)))}
    files = [x for x in t.before["files"] if x not in lost]
    t.unmarked = [x for x in files if x in listed and (not known or writer[x] != known)]
    foreign_files = [f for f in m.get("files") or [] if f.get("file") not in files]
    own_files = [f for f in m.get("files") or [] if f.get("file") in files]
    shared_exams, my_exams = ({str(f.get("exam")) for f in fs} for fs in (foreign_files, own_files))
    shared_subjects, my_subjects = ({str(p.get("subject")) for f in fs for p in f.get("pages") or []} for fs in (foreign_files, own_files))
    before = {"exams": [x for x in t.before["exams"] if not (x in claimed["exams"] and x in shared_exams and x not in my_exams)],
              "subjects": [x for x in t.before["subjects"] if not (x in claimed["subjects"] and x in shared_subjects and x not in my_subjects)]}
    t.sure = {"files": {x for x in files if x not in claimed["files"] or x in listed},
              "exams": {x for x in before["exams"] if x not in claimed["exams"] or x in my_exams},
              "subjects": {x for x in before["subjects"] if x not in claimed["subjects"] or x in my_subjects}}
    # An exam or subject the desk added that a file it did not write uses now (another folder's paper filed
    # under it) is left as it is while that file uses it: moved, re-dated or removed, that paper would lose
    # it. The desk keeps it in its record (handed) and takes it back once no such file uses it.
    t.handed = {"exams": [x for x in before["exams"] if x in shared_exams], "subjects": [x for x in before["subjects"] if x in shared_subjects]}
    own_ids = set(before["exams"])
    t.before = {**t.before, "files": files, "exams": [x for x in before["exams"] if x not in shared_exams],
                "subjects": [x for x in before["subjects"] if x not in shared_subjects]}
    existing = [e for e in m.get("exams") or [] if str(e.get("id")) not in t.before["exams"]]
    # A no-year exam of its own that only another desk's papers use now is never reused for its papers: two
    # no-year papers of different folders are never one sitting. (Its own paper and exam deleted by hand, the
    # other folder made the same id again.) It stays handed, so the desk takes it back once none uses it.
    own = [e for e in m.get("exams") or [] if str(e.get("id")) in own_ids
           and not (is_undated(str(e.get("id"))) and str(e.get("id")) in shared_exams and str(e.get("id")) not in my_exams)]
    existing_ids = {str(e.get("id")) for e in existing}
    order = sorted((sk for sk in t.groups if not is_slot(sk[0])), key=lambda sk: (sk[0], -EXAM_KINDS.index(sk[1])), reverse=True)  # newest session first, MST-1 first
    order += sorted((sk for sk in t.groups if is_slot(sk[0])), key=lambda sk: (EXAM_KINDS.index(sk[1]), slot_number(sk[0])))  # then no year
    ids = assign_exam_ids(existing, order, own)

    for s, k in order:
        eid, first = ids[(s, k)], t.groups[(s, k)][0]
        if is_slot(s):
            if eid in existing_ids:  # its own no-year exam, which a paper it did not write uses too: kept as it is
                e = next(e for e in existing if str(e.get("id")) == eid)
                t.kept_exams.append({"id": eid, "name": e.get("name"), "date": None, "session": None})
            else:
                t.exams.append({"id": eid, "name": KIND_NAMES[k], "date": None, "session": None})
            continue
        date = desk.exam_dates.get(exam_key(t.course["id"], t.semester, s, k), "")
        if eid in existing_ids:
            e = next(e for e in existing if str(e.get("id")) == eid)
            kept = None if e.get("date") is None else str(e.get("date"))
            t.kept_exams.append({"id": eid, "name": e.get("name"), "date": kept, "session": s})
            if date and date != kept:
                plan.problem("warnings", f"{t.rel}: exam {eid} is already in the manifest with "
                             + (f"date {kept}" if kept else "no date") + f"; kept it (the desk says {date})", first)
        elif not date:  # no paper of it prints a date: it goes in by its exam and session
            t.exams.append({"id": eid, "name": KIND_NAMES[k], "date": None, "session": s})
        elif why := date_problem(date, s):  # the manifest check's own rule: a date that is given falls in its session
            plan.problem("errors", f"{KIND_NAMES[k]} {s}: {why}", first)
        else:
            t.exams.append({"id": eid, "name": KIND_NAMES[k], "date": date, "session": s})

    # Subjects: the manifest's, plus the ones added in the desk that a used page needs.
    known = {str(x.get("id")) for x in m.get("subjects") or [] if str(x.get("id")) not in t.before["subjects"]}
    mine = {x["id"]: x for x in desk.subjects.get(f"{t.course['id']}/{t.semester}", [])}
    for sid in sorted({p.decision.subject for ps in t.groups.values() for p in ps} - known):
        first = next(p for ps in t.groups.values() for p in ps if p.decision.subject == sid)
        if sid not in mine:
            plan.problem("errors", f"subject {sid!r} is not in {t.rel}; pick one or add it", first)
        elif not SUBJECT_ID.fullmatch(sid):
            plan.problem("errors", f"subject id {sid!r}: lowercase letters, digits and hyphens only (e.g. data-structures)", first)
        else:
            t.subjects.append(mine[sid])
    for sid in t.handed["subjects"]:  # used by a paper this folder did not write too: left as the manifest has it
        x = next((x for x in m.get("subjects") or [] if str(x.get("id")) == sid), {})
        if sid in mine and [str(x.get("name")), [str(a) for a in x.get("aliases") or []]] != [mine[sid]["name"], list(mine[sid]["aliases"])]:
            plan.problem("warnings", f"{t.rel}: subject {sid} is also used by a paper this folder did not write; kept it as the manifest has it, {x.get('name')} (the desk says {mine[sid]['name']})")

    # Files: one per exam; warn when the manifest already has this subject in this exam (in the same class
    # section, or one of the two has none: a Section A paper there and the desk's Section B is a pair).
    have: dict[tuple, str] = {}  # (subject, exam, class section) -> "<file> p<N>"; a continuing page takes the section of the page before
    for f in foreign_files:
        section = ""
        for p in f.get("pages") or []:
            if not p.get("continues_previous"):
                section = str(p.get("class_section") or "")
            have[(p.get("subject"), f.get("exam"), section)] = f"{f.get('file')} p{p.get('page')}"
    assigned: set[str] = set()
    for s, k in order:
        name = file_name(folder, pdf_base(t.course["id"], t.semester, s, k), {str(f.get("file")) for f in foreign_files}, set(t.before["files"]), assigned)
        assigned.add(name)
        pages = []
        for i, p in enumerate(t.groups[(s, k)], start=1):
            d, eid = p.decision, ids[(s, k)]
            hit = next((x for x in have if x[:2] == (d.subject, eid) and not different_sections(d.class_section, x[2])), None)
            if hit and not d.continues:
                why = ("is this a duplicate?" if hit[2] == d.class_section else "set this paper's Section, or is this a duplicate?" if hit[2]
                       else "that paper has no class_section; give it one in the manifest, or is this a duplicate?")
                plan.problem("warnings", f"{t.rel} already has {d.subject}" + (f" Section {hit[2]}" if hit[2] else "") + f" in {eid} ({have[hit]}): {why}", p)
            page = desk.page(p.key)
            comment = "; ".join(x for x in (p.label, "blacked out" if page.boxes else "", d.note.replace("\n", " ")) if x)
            pages.append({"page": i, "subject": d.subject, "continues": d.continues, "class_section": d.class_section, "comment": comment, "piece": p})
        t.files.append({"file": name, "exam": ids[(s, k)], "session": s, "kind": k, "pages": pages, "comment": made_by(desk_name, t.note)})
    t.remove = [f for f in t.before["files"] if f not in assigned]
    sitting_clashes(t, plan)


def sitting_clashes(t: Target, plan: Plan) -> None:
    """Two of the desk's papers of one subject in one exam that the pipeline would refuse, as errors, so nothing
    is written: the rule intake check applies (manifest.same_sitting_twice), run on the desk's files as they
    would be written, with each page named by the part it comes from. A clash with a paper the desk did not
    write is only a warning (above), as before: intake check reports it after the Write."""
    if not t.files:
        return
    where = {f"{f['file']}#p{p['page']}": p["piece"] for f in t.files for p in f["pages"]}  # page ref -> its part
    try:
        m = yaml.safe_load("\n".join(["files:", *(line for f in t.files for line in file_lines(f, 2))]))
        clashes = same_sitting_twice(m)
        first = {pg.ref: where[paper.pages[0].ref] for paper in manifest_papers(m) for pg in paper.pages}  # page ref -> its paper's first part
    except (ValueError, yaml.YAMLError) as e:  # never expected: decisions.py checks every value first
        plan.problem("errors", f"{t.rel}: the desk's pages would not make a manifest the pipeline reads ({e})")
        return
    refs = re.compile("|".join(re.escape(r) for r in sorted(where, key=len, reverse=True)))
    for message in clashes:
        found = refs.findall(message)  # the paper that clashes is named last
        plan.problem("errors", refs.sub(lambda x: where[x[0]].label, message) + ". On the desk: tick Continues, set each paper's Section, or Skip one",
                     first[found[-1]] if found else None)


def summary(plan: Plan) -> dict:
    """The plan as JSON for the desk page."""
    out = []
    for t in plan.targets:
        out.append({
            "manifest": t.rel, "exists": t.exists, "course": t.course["id"], "course_name": t.course["name"], "semester": t.semester,
            "files": [{"file": f["file"], "exam": f["exam"], "exam_name": f"{KIND_NAMES[f['kind']]} {session_label(f['session'])}", "exists": (t.path.parent / f["file"]).exists(),
                       "pages": [{"page": p["page"], "piece": p["piece"].id, "label": p["piece"].label, "subject": p["subject"], "continues": p["continues"],
                                  "class_section": p["class_section"]} for p in f["pages"]]}
                      for f in t.files],
            "exams": [{**e, "state": "add" if e["id"] not in t.before["exams"] else "update"} for e in t.exams] + [{**e, "state": "kept"} for e in t.kept_exams],
            "subjects": t.subjects, "remove": t.remove, "held": t.held,
        })
    return {"targets": out, "errors": plan.errors, "warnings": plan.warnings, "undecided": plan.undecided}


# ---------------------------------------------------------------- writing

def _write_text(path: Path, text: str) -> None:
    """Write a manifest, keeping the line endings it had."""
    if path.exists() and b"\r\n" in path.read_bytes():
        text = text.replace("\n", "\r\n")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)


def check(path: Path) -> tuple[bool, str]:
    """intake check, with what it printed (paths relative to the repo, as on the command line)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        ok = intake.check(path)
    return ok, out.getvalue().replace(intake.ROOT.as_posix() + "/", "")


def write(folder: Path, desk: Desk, sources: list[Source], log=lambda msg: None, only: str = "") -> tuple[Plan, list[dict]]:
    """Write every PDF and manifest of the plan, save the desk, run intake check. Nothing is written
    when the plan has errors. Returns the plan and, per manifest, {manifest, ok, check}.
    `only`: one file of the folder is open on its own (its own decisions file and name)."""
    plan = make_plan(folder, desk, sources, only)
    if plan.errors:
        return plan, []
    desk_name = only or folder.name
    results = []
    for t in plan.targets:
        t.path.parent.mkdir(parents=True, exist_ok=True)
        new = {"files": [f["file"] for f in t.files], "exams": [e["id"] for e in t.exams] + t.handed["exams"],
               "subjects": [s["id"] for s in t.subjects] + t.handed["subjects"]}
        # Until this manifest is written whole, what the desk wrote before and what it writes now both count as
        # its own, and the record says the Write has not ended: a Write that stops anywhere (a PDF open in a
        # viewer, desk-decisions.json that cannot be saved) is never taken for done, and the next one replaces
        # both in place, never adding a paper a second time. What is not certainly its own yet (a new PDF name,
        # exam or subject, or a PDF it removes) is only `claimed` (see _fill), each PDF known by its mark. An exam
        # or subject it removes is claimed once the manifest no longer has it (below): until then another
        # folder's paper may join it, as a dated exam or a subject is shared, and it stays this desk's. A no-year
        # exam, which no other folder joins, is claimed from the start. Its note is known by its id, and one
        # written before notes had an id by the lines it may have (held_any).
        record = {n: list(dict.fromkeys(t.before[n] + new[n])) for n in new}
        notes = held_mine(t.before)
        gone = {x: pdf_mark(t.path.parent / x) for x in t.remove if (t.path.parent / x).is_file()}
        record.update(claimed=[x for x in record["files"] if x not in t.sure["files"] or x in t.remove],
                      claimed_exams=[x for x in record["exams"] if x not in t.sure["exams"] or (x not in new["exams"] and is_undated(x))],
                      claimed_subjects=[x for x in record["subjects"] if x not in t.sure["subjects"]],
                      pdfs={**(t.before.get("pdfs") or {}), **gone}, note=t.note, unfinished=True)
        if notes:
            record["held_any"] = [c for i, c in enumerate(notes) if c not in notes[:i]]
        if "held" in t.before:
            record["held"] = t.before["held"]  # what the last whole Write left
        desk.written[t.rel] = record
        save(folder, desk, only)
        made = {}  # file -> pdf_mark
        for f in t.files:
            log(f"{t.rel}: writing {f['file']} ({len(f['pages'])} pages)")
            images, cache = [], {}
            for p in f["pages"]:
                piece: Piece = p["piece"]
                if piece.key not in cache:
                    src, n = piece.key.rsplit("#", 1)
                    cache = {piece.key: load_page(folder, src, int(n))}  # full size; keep one page at a time
                pg = desk.page(piece.key)
                images.append(render_part(cache[piece.key], pg.boxes, pg.rotation, pg.split, pg.at, piece.part, pg.parts[piece.part].rotation))
            out = t.path.parent / f["file"]
            tmp = out.with_name(out.stem + ".tmp.pdf")
            try:
                intake.save_pdf(images, tmp)
                os.replace(tmp, out)  # fails on Windows while the PDF is open in a viewer
            finally:
                tmp.unlink(missing_ok=True)
            made[f["file"]] = pdf_mark(out)
        record["pdfs"].update(made)
        save(folder, desk, only)  # every new PDF known before the manifest lists it
        text = manifest_text(t, desk_name)
        yaml.safe_load(text)  # never leave a manifest the pipeline cannot read
        _write_text(t.path, text)
        # The manifest no longer has what this Write removes (another folder may make the same id again), and
        # its note, if it holds pages back, is the one with its id.
        record.update(claimed_exams=[x for x in record["exams"] if x not in t.sure["exams"] or x not in new["exams"]],
                      claimed_subjects=[x for x in record["subjects"] if x not in t.sure["subjects"] or x not in new["subjects"]])
        record.pop("held_any", None)
        save(folder, desk, only)
        for name in t.remove:  # only once the manifest no longer lists it
            log(f"{t.rel}: removing {name} (no page goes there any more)")
            (t.path.parent / name).unlink(missing_ok=True)
        desk.written[t.rel] = {**new, "held": held_lines(t.held), "pictures": pictures(folder, desk, t), "pdfs": made, "note": t.note}
        save(folder, desk, only)  # after each manifest, so a crash midway still knows what the desk wrote
    for t in plan.targets:
        ok, printed = check(t.path)
        results.append({"manifest": t.rel, "ok": ok, "check": printed})
    return plan, results


def manifest_text(t: Target, desk_name: str) -> str:
    """The manifest as Write leaves it, made from the manifest as it is now."""
    files = [{**f, "pages": [{k: v for k, v in p.items() if k != "piece"} for p in f["pages"]]} for f in t.files]
    return merge(t.text, exams=t.exams, subjects=t.subjects, files=files, held=t.held, before=t.before, desk_name=desk_name, note=t.note)


def pictures(folder: Path, desk: Desk, t: Target) -> str:
    """A fingerprint of what Write draws into the PDFs of one manifest: each page's source file (by size
    and time), turn, split and black-out boxes, PDF by PDF. The manifest does not show these, so Write
    keeps the fingerprint in `written`, to tell later whether the PDFs are older than the decisions."""
    rows = []
    for f in t.files:
        for p in f["pages"]:
            piece: Piece = p["piece"]
            src, n = piece.key.rsplit("#", 1)
            pg = desk.page(piece.key)
            try:
                when = stamp(folder / src)
            except OSError:  # the source is gone: it can never match what was drawn from it
                when = "gone"
            rows.append([f["file"], src, int(n), when, pg.rotation, pg.split, pg.at if pg.split else None, pg.boxes,
                         piece.part, pg.parts[piece.part].rotation])
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]


def pdf_mark(path: Path) -> list[str]:
    """How to know a PDF the desk wrote again: its size and time, and a hash of its bytes (a copy with
    another time, restored from a backup say, is still the same PDF)."""
    return [stamp(path), hashlib.sha256(path.read_bytes()).hexdigest()]


def same_pdf(path: Path, mark: list[str] | None) -> bool:
    if not mark:
        return False
    return stamp(path) == mark[0] or hashlib.sha256(path.read_bytes()).hexdigest() == mark[1]


def freshness(folder: Path, desk: Desk, sources: list[Source], only: str = "") -> dict:
    """Whether the manifests and PDFs on disk are what a Write would leave now: {"fresh": every one is and
    the plan can be written, "stale": {manifest: why not}, "blocked": why the plan cannot be written, or ""}.
    The pipeline reads them as they are on disk, so after a change (made on the desk or not) they stay out
    of date until the next Write: a change in the decisions, a manifest or PDF changed or replaced by hand,
    or a Write that stopped midway."""
    plan = make_plan(folder, desk, sources, only)
    desk_name = only or folder.name
    stale = {}
    for t in plan.targets:
        done = desk.written.get(t.rel)
        if not t.exists or done is None:
            stale[t.rel] = "not written yet"
        elif done.get("unfinished"):
            stale[t.rel] = "a Write of it stopped before the end: write again"
        elif t.unmarked:  # entries with no id of this desk (made_by): the manifest is not what a Write would leave either
            stale[t.rel] = NO_ID
        elif manifest_text(t, desk_name) != t.text:
            stale[t.rel] = "the manifest is not what the pages say now"
        elif missing := [f["file"] for f in t.files if not (t.path.parent / f["file"]).is_file()]:
            stale[t.rel] = f"{missing[0]} is missing"
        elif "pictures" not in done or "pdfs" not in done:
            stale[t.rel] = OLDER_DESK
        elif other := [f["file"] for f in t.files if not same_pdf(t.path.parent / f["file"], done["pdfs"].get(f["file"]))]:
            stale[t.rel] = f"{other[0]} is not the PDF the desk wrote last (changed or replaced since)"
        elif done["pictures"] != pictures(folder, desk, t):
            stale[t.rel] = "a page's turn, split or black-out changed since (or its source file did)"
    n = len(plan.errors)
    blocked = f"Your decisions have {n} problem{'s' if n > 1 else ''} to fix before they can be written (Write… lists {'them' if n > 1 else 'it'})." if n else ""
    return {"fresh": bool(plan.targets) and not plan.errors and not stale, "stale": stale, "blocked": blocked}
