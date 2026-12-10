"""What the maintainer decided for every page, saved as desk-decisions.json next to the sources
("<file>.desk-decisions.json" when one file is open on its own).

The desk page sends the whole state after every change; the server checks it here and writes it
atomically, so closing the page loses nothing and opening the folder again restores the work.
`written` is the server's own record of what the desk put into which manifest (so writing again
replaces its own entries and never touches anything else, and the desk can tell when the manifests
and PDFs on disk are older than the decisions: export.freshness); the page never changes it. `reads` is
what the model read on each page ("Read pages"): raw material for suggestions, never a decision.
`judged` is what the model answered about subjects (judge.py): the same, raw material only.
"""

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from pipeline.desk.geometry import SPLITS, TURNS
from pipeline.manifest import EXAM_KINDS, class_section_problem

FILE = "desk-decisions.json"
VERSION = 1
STATUSES = ("todo", "use", "skip", "held")
SKIP_REASONS = ("duplicate", "second photo", "answer sheet", "not a question paper")
SECOND_PHOTO = "second photo"  # another photo of a page of the paper before it: that paper goes on after it
PASSED_OVER = (SECOND_PHOTO, "answer sheet", "not a question paper")  # skip reasons a continuing page reaches past
HELD_REASONS = ("no year", "no test number", "no subject")
SESSION = re.compile(r"\d{4}-\d{2}")
UNDATED = "undated"  # the session of a paper that prints no year anywhere


@dataclass
class Part:
    """One output page: a whole source page, or one half of a split one."""

    status: str = "todo"  # todo | use | skip | held
    reason: str = ""  # why skipped / held back (one of the reasons above, or the maintainer's words)
    note: str = ""  # free text; goes into the manifest as a comment
    continues: bool = False  # the next page of the paper before it: takes its course, subject and exam
    course: str = ""
    semester: int | None = None
    subject: str = ""
    kind: str = ""  # mst1 | mst2 | mst3 | end
    session: str = ""  # "2024-25", or "undated" when the paper prints no year
    rotation: int = 0  # turn of this part after the split, clockwise
    class_section: str = ""  # "B" when the paper prints "(Section-B)": one class section's paper of its sitting; "" for most


@dataclass
class Page:
    rotation: int = 0  # clockwise turn of the whole page
    split: str = ""  # "" | "h" (top / bottom) | "v" (left / right)
    at: float = 0.5  # where the split is, as a fraction of the upright page
    boxes: list[list[float]] = field(default_factory=list)  # black-out boxes, fractions of the source page
    parts: list[Part] = field(default_factory=lambda: [Part()])


@dataclass
class Desk:
    version: int = VERSION
    pages: dict[str, Page] = field(default_factory=dict)  # "<source>#<page>" -> Page
    subjects: dict[str, list[dict]] = field(default_factory=dict)  # "<course>/<sem>" -> new subjects [{id, name, aliases}]
    exam_dates: dict[str, str] = field(default_factory=dict)  # exam_key() -> "2024-12" or "2024"; none: no date printed
    written: dict[str, dict] = field(default_factory=dict)  # manifest path in the repo -> {files, exams, subjects, held, pictures, pdfs, note} (+ claimed..., held_any, unfinished)
    reads: dict[str, dict] = field(default_factory=dict)  # "<source>#<page>" -> the model's reading (reader.py)
    judged: dict[str, dict] = field(default_factory=dict)  # {"names": {"<course>/<sem>": {name key: answer}}, "subjects": {"<key>:<part>": answer}}

    def page(self, key: str) -> Page:
        return self.pages.get(key) or Page()


def exam_key(course: str, semester: int | None, session: str, kind: str) -> str:
    return f"{course}/{semester}/{session}/{kind}"


def different_sections(a: str | None, b: str | None) -> bool:
    """Two papers of one subject in one sitting that can both be kept: each has its class section and they
    differ (Section A and Section B). Any other two would clash (manifest.same_sitting_twice) or be one paper."""
    return bool(a and b and a != b)


def _turn(v, what: str) -> int:
    if v not in TURNS:
        raise ValueError(f"{what}: a turn is 0, 90, 180 or 270, not {v!r}")
    return v


def _part(d: dict, where: str) -> Part:
    p = Part(**{k: d[k] for k in Part.__dataclass_fields__ if k in d})
    if p.status not in STATUSES:
        raise ValueError(f"{where}: status {p.status!r} is not one of {STATUSES}")
    if p.kind and p.kind not in EXAM_KINDS:
        raise ValueError(f"{where}: exam {p.kind!r} is not one of {EXAM_KINDS}")
    if p.semester is not None and (not isinstance(p.semester, int) or p.semester < 1):
        raise ValueError(f"{where}: semester {p.semester!r}")
    p.rotation = _turn(p.rotation, where)
    if p.class_section is None:
        p.class_section = ""
    for k in ("reason", "note", "course", "subject", "kind", "session", "class_section"):
        if not isinstance(getattr(p, k), str):
            raise ValueError(f"{where}: {k} must be text")
    if p.class_section and (why := class_section_problem(p.class_section)):
        raise ValueError(f"{where}: {why}")
    p.continues = bool(p.continues)
    return p


def _page(d: dict, where: str) -> Page:
    pg = Page(rotation=_turn(d.get("rotation", 0), where), split=d.get("split", ""), at=float(d.get("at", 0.5)))
    if pg.split not in SPLITS:
        raise ValueError(f"{where}: split {pg.split!r} is not one of {SPLITS}")
    if not 0.05 <= pg.at <= 0.95:
        raise ValueError(f"{where}: the split must be inside the page")
    for b in d.get("boxes", []):
        b = [float(x) for x in b]
        if len(b) != 4 or not (0 <= b[0] < b[2] <= 1 and 0 <= b[1] < b[3] <= 1):
            raise ValueError(f"{where}: black-out box {b} is not inside the page")
        pg.boxes.append(b)
    parts = [_part(p, where) for p in d.get("parts") or [{}]]
    want = 2 if pg.split else 1
    pg.parts = (parts + [Part() for _ in range(want)])[:want]  # a split page always has two parts
    return pg


def _written(v: dict) -> dict:
    """What the desk wrote into one manifest: its files, exams and subjects; `held`, the lines of its
    "Held back" note there (export.set_held) and `note`, its id there (export.held_marker); `pictures`, a
    fingerprint of what it drew into those PDFs (export.pictures); `pdfs`, how to know each PDF again
    (export.pdf_mark). While a Write of that manifest has not ended (export.write): `unfinished`;
    `claimed`, `claimed_exams`, `claimed_subjects` (PDF names, exam and subject ids it may not have
    written, or ones it was removing); `held_any` (every text its note may have on disk while it may still
    be one with no id). A desk older than export.freshness noted none of these."""
    out = {n: list(v.get(n, [])) for n in ("files", "exams", "subjects")}
    if isinstance(v.get("held"), list):
        out["held"] = [str(x) for x in v["held"]]
    if v.get("pictures"):
        out["pictures"] = str(v["pictures"])
    if isinstance(v.get("pdfs"), dict):
        out["pdfs"] = {str(name): [str(x) for x in mark] for name, mark in v["pdfs"].items()}
    for n in ("claimed", "claimed_exams", "claimed_subjects"):
        if isinstance(v.get(n), list):
            out[n] = [str(x) for x in v[n]]
    if isinstance(v.get("held_any"), list):
        out["held_any"] = [None if c is None else [str(x) for x in c] for c in v["held_any"]]
    if v.get("note"):
        out["note"] = str(v["note"])
    if v.get("unfinished"):
        out["unfinished"] = True
    return out


def from_dict(d: dict) -> Desk:
    """Check a state sent by the page (or read from disk); ValueError says what is wrong."""
    if d.get("version", VERSION) != VERSION:
        raise ValueError(f"desk-decisions.json version {d.get('version')} (this desk reads version {VERSION})")
    desk = Desk(pages={str(k): _page(v, str(k)) for k, v in (d.get("pages") or {}).items()})
    for key, subs in (d.get("subjects") or {}).items():
        desk.subjects[str(key)] = [{"id": str(s["id"]), "name": str(s["name"]), "aliases": [str(a) for a in s.get("aliases", [])]} for s in subs]
    desk.exam_dates = {str(k): str(v) for k, v in (d.get("exam_dates") or {}).items()}
    desk.written = {str(k): _written(v) for k, v in (d.get("written") or {}).items()}
    desk.reads = {str(k): dict(v) for k, v in (d.get("reads") or {}).items() if isinstance(v, dict)}
    desk.judged = {str(k): dict(v) for k, v in (d.get("judged") or {}).items() if isinstance(v, dict)}
    return desk


def to_dict(desk: Desk) -> dict:
    return asdict(desk)


def state_file(folder: Path, only: str = "") -> Path:
    """desk-decisions.json in the folder, or "<file>.desk-decisions.json" when only that file is open."""
    return folder / (f"{only}.{FILE}" if only else FILE)


def load(folder: Path, only: str = "") -> Desk:
    path = state_file(folder, only)
    return from_dict(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else Desk()


def save(folder: Path, desk: Desk, only: str = "") -> Path:
    """Write the decisions; a crash mid-write leaves the previous file whole."""
    path = state_file(folder, only)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(to_dict(desk), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


@dataclass
class Piece:
    """One part in desk order, with `continues` resolved: a continuing part takes its status, course,
    semester, subject, exam and class section from the part it follows (see pieces())."""

    key: str  # "<source>#<page>"
    part: int
    halves: int  # 1, or 2 for a split page
    split: str
    decision: Part
    follows: "Piece | None" = None  # the part it continues

    @property
    def label(self) -> str:
        src, page = self.key.rsplit("#", 1)
        side = {("h", 0): "top half", ("h", 1): "bottom half", ("v", 0): "left half", ("v", 1): "right half"}
        return f'"{src}" page {page}' + (f" ({side[(self.split, self.part)]})" if self.halves == 2 else "")

    @property
    def id(self) -> str:
        return f"{self.key}:{self.part}"


INHERITED = ("status", "reason", "course", "semester", "subject", "kind", "session", "class_section")


def passed_over(d: Part) -> bool:
    """A part that a later continuing part reaches past, to the paper before it: a page skipped as a
    second photo (another photo of a page of the paper before it), or as no paper's page (an answer sheet, not a question paper).
    Its reason says so, never its course or exam, so editing the paper's first page cannot change it."""
    return d.status == "skip" and not d.continues and d.reason.strip().lower() in PASSED_OVER


def pieces(desk: Desk, page_keys: list[str]) -> list[Piece]:
    """Every part of every page, in desk order (source, page, top before bottom). A continuing part
    follows the nearest part before it that passed_over() does not pass: so the next page of a paper
    that is skipped (a copy) is skipped with it, and the next page of a paper not decided yet is not
    decided either, never joined to an earlier paper."""
    out: list[Piece] = []
    last: Piece | None = None
    for key in page_keys:
        pg = desk.page(key)
        for i, part in enumerate(pg.parts):
            piece = Piece(key, i, len(pg.parts), pg.split, part)
            if part.continues and last is not None:
                piece.decision = Part(**{**asdict(part), **{k: getattr(last.decision, k) for k in INHERITED}})
                piece.follows = last
            out.append(piece)
            if not passed_over(piece.decision):
                last = piece
    return out
