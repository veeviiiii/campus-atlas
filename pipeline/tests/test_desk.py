import io
import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import pymupdf
import yaml
from PIL import Image

from pipeline import intake
from pipeline.desk import decisions, export, geometry
from pipeline.desk.decisions import Desk, Page, Part
from pipeline.desk.sources import list_sources

RED = (255, 0, 0)
OLDER_DESK = "written by an older desk: write once more, so the desk can tell from now on"
NO_ID = "its entries in the manifest have no id of this desk (an older desk wrote them, or a hand edit took it away): write once more"
OTHER_PDF = "{} is not the PDF the desk wrote last (changed or replaced since)"
STOPPED = "a Write of it stopped before the end: write again"
FRESH = {"fresh": True, "stale": {}, "blocked": ""}
CATALOG = {"courses": [{"id": "bca", "name": "BCA", "school": "Test School", "college": "test-college", "field": "computer-applications", "years": 3}]}


def reds(img: Image.Image) -> int:
    """Pixels that are clearly red (the 'name' the black-out must hide)."""
    data = img.convert("RGB").tobytes()
    return sum(1 for i in range(0, len(data), 3) if data[i] > 200 and data[i + 1] < 80 and data[i + 2] < 80)


def source_image(w: int = 120, h: int = 80, name: tuple[int, int, int, int] = (10, 50, 40, 60)) -> Image.Image:
    """A white page with a red 'name' and a distinct mark in each corner, so turns are visible."""
    img = Image.new("RGB", (w, h), "white")
    img.paste(RED, name)
    img.paste((0, 0, 255), (0, 0, 4, 4))
    return img


class Geometry(unittest.TestCase):
    def test_box_to_upright_and_back(self):
        box = (0.1, 0.2, 0.35, 0.3)
        for rot in geometry.TURNS:
            back = geometry.to_source(geometry.to_upright(box, rot), rot)
            for a, b in zip(back, box):
                self.assertAlmostEqual(a, b)

    def test_turn_box_matches_turning_the_pixels(self):
        img = source_image()
        box = (10 / 120, 50 / 80, 40 / 120, 60 / 80)  # exactly the red patch
        for rot in geometry.TURNS:
            turned = geometry.turn(img, rot)
            x0, y0, x1, y1 = geometry.box_pixels(geometry.to_upright(box, rot), turned.size)
            inside = turned.crop((x0, y0, x1, y1))
            self.assertEqual(reds(inside), (x1 - x0) * (y1 - y0), f"turn {rot}")
            self.assertEqual(reds(turned), 30 * 10)

    def test_a_box_drawn_on_the_turned_page_hides_the_name_after_any_turn_and_split(self):
        img = source_image()
        name_on_source = (10 / 120, 50 / 80, 40 / 120, 60 / 80)
        for drawn_at in geometry.TURNS:
            # The maintainer draws the box around the name as it shows on the turned page.
            seen = geometry.to_upright(name_on_source, drawn_at)
            stored = geometry.to_source(seen, drawn_at)
            for rot in geometry.TURNS:  # and turns the page again afterwards
                for split in geometry.SPLITS:
                    for part in (0, 1) if split else (0,):
                        for part_rot in (0, 90):
                            out = geometry.render_part(img, [stored], rot, split, 0.4, part, part_rot)
                            self.assertEqual(reds(out), 0, f"drawn at {drawn_at}, turned {rot}, split {split!r} part {part}")

    def test_the_parts_add_up_to_the_page(self):
        img = source_image()
        boxes = [(0.05, 0.6, 0.4, 0.8)]
        for rot in geometry.TURNS:
            whole = geometry.render_part(img, boxes, rot, "", 0.5, 0)
            self.assertEqual(whole.tobytes(), geometry.turn(geometry.burn(img, boxes), rot).tobytes())
            for split, at in (("h", 0.37), ("v", 0.61)):
                a, b = (geometry.render_part(img, boxes, rot, split, at, i) for i in (0, 1))
                joined = Image.new("RGB", whole.size)
                joined.paste(a, (0, 0))
                joined.paste(b, (0, a.height) if split == "h" else (a.width, 0))
                self.assertEqual(joined.tobytes(), whole.tobytes(), f"turn {rot}, split {split}")
                self.assertEqual(a.size[0] if split == "h" else a.size[1], whole.size[0] if split == "h" else whole.size[1])

    def test_burn_covers_partial_pixels_and_does_not_change_the_original(self):
        img = Image.new("RGB", (10, 10), "white")
        out = geometry.burn(img, [(0.11, 0.11, 0.29, 0.29)])  # 1.1 px to 2.9 px: pixels 1 and 2
        black = {(x, y) for y in range(10) for x in range(10) if out.getpixel((x, y)) == (0, 0, 0)}
        self.assertEqual(black, {(x, y) for x in (1, 2) for y in (1, 2)})
        self.assertEqual(img.getpixel((1, 1)), (255, 255, 255))


class Decisions(unittest.TestCase):
    def test_round_trip(self):
        desk = Desk(
            pages={
                "a.pdf#1": Page(rotation=90, split="h", at=0.42, boxes=[[0.1, 0.2, 0.3, 0.4]], parts=[
                    Part(status="use", course="bca", semester=1, subject="maths", kind="mst1", session="2024-25", note="top"),
                    Part(status="held", reason="no year", rotation=180),
                ]),
                "photos/b.jpg#1": Page(parts=[Part(status="skip", reason="duplicate")]),
            },
            subjects={"bca/1": [{"id": "maths", "name": "Mathematics", "aliases": ["Maths"]}]},
            exam_dates={"bca/1/2024-25/mst1": "2024-09"},
            written={"data/raw/x/manifest.yaml": {"files": ["f.pdf"], "exams": ["mst1"], "subjects": ["maths"]}},
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = decisions.save(Path(tmp), desk)
            self.assertEqual(path.name, "desk-decisions.json")
            self.assertEqual(decisions.load(Path(tmp)), desk)
            self.assertEqual(decisions.from_dict(json.loads(path.read_text(encoding="utf-8"))), desk)
            self.assertFalse(any(p.name.endswith(".tmp") for p in Path(tmp).iterdir()))

    def test_missing_file_and_missing_keys_mean_nothing_decided(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(decisions.load(Path(tmp)), Desk())
        desk = decisions.from_dict({"pages": {"a.pdf#1": {"split": "v"}}})
        self.assertEqual(len(desk.pages["a.pdf#1"].parts), 2)  # a split page always has two parts
        self.assertEqual(desk.page("a.pdf#9"), Page())

    def test_bad_values_are_refused(self):
        for bad in ({"rotation": 45}, {"split": "x"}, {"at": 1.0}, {"boxes": [[0.5, 0.5, 0.2, 0.9]]}, {"boxes": [[0, 0, 1, 1.5]]},
                    {"parts": [{"status": "maybe"}]}, {"parts": [{"kind": "mst9"}]}, {"parts": [{"rotation": 30}]}):
            with self.assertRaises(ValueError, msg=bad):
                decisions.from_dict({"pages": {"a.pdf#1": bad}})
        with self.assertRaises(ValueError):
            decisions.from_dict({"version": 99})

    def test_continuing_pages_take_the_paper_before_them(self):
        desk = decisions.from_dict({"pages": {
            "a.pdf#1": {"parts": [{"continues": True}]},  # nothing before it
            "a.pdf#2": {"parts": [{"status": "use", "course": "bca", "semester": 1, "subject": "maths", "kind": "end", "session": "2024-25"}]},
            "a.pdf#3": {"parts": [{"status": "skip", "reason": "answer sheet"}]},
            "a.pdf#4": {"parts": [{"continues": True, "note": "page 2"}]},
        }})
        ps = decisions.pieces(desk, [f"a.pdf#{n}" for n in range(1, 5)])
        self.assertIsNone(ps[0].follows)
        self.assertIs(ps[3].follows, ps[1])  # the skipped answer sheet in between does not count
        self.assertEqual((ps[3].decision.status, ps[3].decision.subject, ps[3].decision.note), ("use", "maths", "page 2"))
        self.assertEqual(ps[3].label, '"a.pdf" page 4')

    def test_the_next_page_of_a_skipped_or_undecided_paper_goes_with_it(self):
        """A copy's second page is skipped with its first page; it never joins the paper before the copy."""
        maths = {"course": "bca", "semester": 1, "subject": "maths", "kind": "end", "session": "2024-25"}
        desk = decisions.from_dict({"pages": {
            "a.pdf#1": {"parts": [{"status": "use", **maths}]},
            "a.pdf#2": {"parts": [{"status": "skip", "reason": "duplicate", **maths, "subject": "c-lang"}]},  # a copy of another paper
            "a.pdf#3": {"parts": [{"continues": True}]},  # the copy's second page
            "a.pdf#4": {"parts": [{"status": "skip", "reason": "duplicate"}]},  # a copy with nothing filled in
            "a.pdf#5": {"parts": [{"continues": True}]},
            "a.pdf#6": {"parts": [{"continues": True}]},  # and its third page
            "a.pdf#7": {"parts": [{}]},  # a paper not decided yet
            "a.pdf#8": {"parts": [{"continues": True}]},
            "a.pdf#9": {"parts": [{"status": "skip", "reason": "duplicate", **maths}]},  # a copy of page 1's paper is still a copy
            "a.pdf#10": {"parts": [{"continues": True}]},
            "a.pdf#11": {"parts": [{}]},  # a blank page not decided yet, then a blank copy: what continues goes with the copy
            "a.pdf#12": {"parts": [{"status": "skip", "reason": "duplicate"}]},
            "a.pdf#13": {"parts": [{"continues": True}]},
        }})
        ps = decisions.pieces(desk, [f"a.pdf#{n}" for n in range(1, 14)])
        self.assertEqual([(p.decision.status, p.follows.key if p.follows else None) for p in ps], [
            ("use", None), ("skip", None), ("skip", "a.pdf#2"), ("skip", None), ("skip", "a.pdf#4"), ("skip", "a.pdf#5"), ("todo", None), ("todo", "a.pdf#7"),
            ("skip", None), ("skip", "a.pdf#9"), ("todo", None), ("skip", None), ("skip", "a.pdf#12")])
        self.assertEqual((ps[2].decision.subject, ps[2].decision.reason), ("c-lang", "duplicate"))

    def test_a_continuing_page_reaches_past_a_second_photo_and_a_page_of_no_paper(self):
        maths = {"course": "bca", "semester": 1, "subject": "maths", "kind": "end", "session": ""}
        desk = decisions.from_dict({"pages": {
            "a.pdf#1": {"parts": [{"status": "held", "reason": "no year", **maths}]},
            "a.pdf#2": {"parts": [{"status": "skip", "reason": " Not a question paper"}]},  # the reason as typed
            "a.pdf#3": {"parts": [{"status": "skip", "reason": "Second photo"}]},  # page 1 photographed again, nothing filled in
            "a.pdf#4": {"parts": [{"continues": True}]},
            "a.pdf#5": {"parts": [{"status": "skip", "reason": "second photo", **maths, "kind": "mst1"}]},  # page 2 again, set to anything
            "a.pdf#6": {"parts": [{"continues": True}]},
        }})
        keys = [f"a.pdf#{n}" for n in range(1, 7)]
        ps = decisions.pieces(desk, keys)
        self.assertEqual([(p.decision.status, p.follows.key if p.follows else None) for p in ps], [
            ("held", None), ("skip", None), ("skip", None), ("held", "a.pdf#1"), ("skip", None), ("held", "a.pdf#4")])
        # the paper's first page filled in or changed later: its pages stay with it (the reason holds them, not the fields)
        desk.pages["a.pdf#1"].parts[0] = Part(status="use", **{**maths, "session": "2024-25", "kind": "mst2", "class_section": "B"})
        ps = decisions.pieces(desk, keys)
        self.assertEqual([(ps[n].decision.status, ps[n].decision.kind, ps[n].decision.class_section) for n in (3, 5)], [("use", "mst2", "B")] * 2)

    def test_a_class_section_is_kept_checked_and_taken_by_continuing_pages(self):
        desk = decisions.from_dict({"pages": {
            "a.pdf#1": {"parts": [{"status": "use", "course": "bca", "semester": 1, "subject": "maths", "kind": "end", "session": "2024-25", "class_section": "B"}]},
            "a.pdf#2": {"parts": [{"continues": True}]},
            "a.pdf#3": {"parts": [{"status": "use", "class_section": None}]},  # null from the page: no section
            "a.pdf#4": {"parts": [{"status": "skip"}]},  # a decisions file from before class sections
        }})
        self.assertEqual(decisions.from_dict(decisions.to_dict(desk)), desk)
        ps = decisions.pieces(desk, [f"a.pdf#{n}" for n in range(1, 5)])
        self.assertEqual([p.decision.class_section for p in ps], ["B", "B", "", ""])
        self.assertEqual(desk.pages["a.pdf#2"].parts[0].class_section, "")  # taken from its paper, not stored on it
        for bad in ("b", "Section B", "AB", " B", 2):
            with self.assertRaises(ValueError, msg=bad):
                decisions.from_dict({"pages": {"a.pdf#1": {"parts": [{"class_section": bad}]}}})
        self.assertTrue(decisions.different_sections("A", "B"))
        self.assertFalse(any(decisions.different_sections(a, b) for a, b in (("A", "A"), ("A", ""), ("", "B"), ("", ""), (None, "A"))))


class Names(unittest.TestCase):
    def test_file_names(self):
        base = export.pdf_base("bca", 1, "2024-25", "end")
        self.assertEqual(base, "bca-sem1_2024-25_end")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(export.file_name(folder, base, set(), set(), set()), "bca-sem1_2024-25_end.pdf")
            (folder / "bca-sem1_2024-25_end.pdf").write_bytes(b"made by hand")
            self.assertEqual(export.file_name(folder, base, set(), set(), set()), "bca-sem1_2024-25_end_2.pdf")
            self.assertEqual(export.file_name(folder, base, set(), {"bca-sem1_2024-25_end.pdf"}, set()), "bca-sem1_2024-25_end.pdf")  # the desk's own
            self.assertEqual(export.file_name(folder, base, {"bca-sem1_2024-25_end_2.pdf"}, set(), set()), "bca-sem1_2024-25_end_3.pdf")  # listed, PDF elsewhere

    def test_exam_ids(self):
        new = export.assign_exam_ids([], [("2024-25", "mst1"), ("2023-24", "end"), ("2024-25", "end")])
        self.assertEqual(new, {("2024-25", "mst1"): "mst1", ("2023-24", "end"): "end-2023-24", ("2024-25", "end"): "end"})
        existing = [{"id": "mst1", "date": "2025-09", "session": "2025-26"}, {"id": "end-2024-25", "date": "2024-12"}]
        ids = export.assign_exam_ids(existing, [("2025-26", "end"), ("2024-25", "end"), ("2024-25", "mst2"), ("2026-27", "mst1")])
        self.assertEqual(ids, {("2025-26", "end"): "end", ("2024-25", "end"): "end-2024-25", ("2024-25", "mst2"): "mst2-2024-25", ("2026-27", "mst1"): "mst1-2026-27"})

    def test_the_desks_own_exam_ids_stay(self):
        # The other desk's exam its first year came from is gone, or the desk adds a newer year: its ids stay.
        own = [{"id": "end-2023-24", "date": None, "session": "2023-24"}]
        self.assertEqual(export.assign_exam_ids([], [("2023-24", "end")], own), {("2023-24", "end"): "end-2023-24"})
        own = [{"id": "end", "date": "2023-12", "session": "2023-24"}]
        self.assertEqual(export.assign_exam_ids([], [("2025-26", "end"), ("2023-24", "end")], own),
                         {("2025-26", "end"): "end-2025-26", ("2023-24", "end"): "end"})
        # One no longer wanted (its paper is of another year now) holds nothing; one another exam has taken is made again.
        self.assertEqual(export.assign_exam_ids([], [("2024-25", "end")], own), {("2024-25", "end"): "end"})
        taken = [{"id": "end", "date": "2024-12", "session": "2024-25"}]
        self.assertEqual(export.assign_exam_ids(taken, [("2023-24", "end")], own), {("2023-24", "end"): "end-2023-24"})

    def test_a_pdf_keeps_the_name_the_desk_gave_it(self):
        base = "bca-sem1_2024-25_mst1"
        with tempfile.TemporaryDirectory() as tmp:  # the plain name is free again (another desk's PDF gone): _2 stays
            self.assertEqual(export.file_name(Path(tmp), base, set(), {f"{base}_2.pdf", "bca-sem1_2024-25_end.pdf"}, set()), f"{base}_2.pdf")
            self.assertEqual(export.file_name(Path(tmp), base, set(), {f"{base}_2.pdf"}, {f"{base}_2.pdf"}), f"{base}.pdf")

    def test_a_paper_set_in_another_semester_is_never_reused(self):
        # Semester 4 holds a Python MST-2 set in Semester 5 in 2025-26; its own MST-2 of 2025-26 is another sitting.
        existing = [{"id": "mst2", "date": "2025", "session": "2024-25"},
                    {"id": "mst2-2025-26-sem5", "date": "2025-10", "session": "2025-26", "set_in_semester": 5}]
        self.assertEqual(export.assign_exam_ids(existing, [("2025-26", "mst2")]), {("2025-26", "mst2"): "mst2-2025-26"})

    def test_exam_ids_with_no_year(self):
        # No year never decides which year is the first one, and never joins an exam the desk did not write.
        new = export.assign_exam_ids([], [("undated", "end"), ("2024-25", "end"), ("undated-2", "end"), ("undated", "mst1")])
        self.assertEqual(new, {("undated", "end"): "end-undated", ("2024-25", "end"): "end", ("undated-2", "end"): "end-undated-2", ("undated", "mst1"): "mst1-undated"})
        by_hand = [{"id": "end-undated", "date": None, "session": None}]
        self.assertEqual(export.assign_exam_ids(by_hand, [("undated", "end")]), {("undated", "end"): "end-undated-2"})
        # The desk's own keep their ids when another desk adds one after them; a new one comes after every other.
        later = [{"id": "end-undated-2", "date": None, "session": None}]
        own = [{"id": "end-undated", "date": None, "session": None}]
        self.assertEqual(export.assign_exam_ids(later, [("undated", "end"), ("undated-2", "end")], own),
                         {("undated", "end"): "end-undated", ("undated-2", "end"): "end-undated-3"})
        self.assertEqual(export.assign_exam_ids(by_hand, [("undated", "end")], own), {("undated", "end"): "end-undated"})  # a paper by hand in it too
        self.assertEqual(export.assign_exam_ids(by_hand, [("undated", "end")], [{"id": "mst1-undated", "date": None, "session": None}]),
                         {("undated", "end"): "end-undated-2"})
        self.assertEqual(export.session_label("undated-2"), "no year printed (2)")
        self.assertEqual(export.exam_lines({"id": "end-undated", "name": "End Sem", "date": None, "session": None}, 2),
                         ["  - {id: end-undated, name: End Sem, date: null, session: null}   # no year printed"])
        self.assertEqual(export.exam_lines({"id": "mst1-2023-24", "name": "MST-1", "date": None, "session": "2023-24"}, 2),
                         ['  - {id: mst1-2023-24, name: MST-1, date: null, session: "2023-24"}   # no date printed'])
        no_date = [{"id": "mst2-2023-24", "date": None, "session": "2023-24"}]  # its session still says which year it is
        self.assertEqual(export.assign_exam_ids(no_date, [("2023-24", "mst2")]), {("2023-24", "mst2"): "mst2-2023-24"})


SEM5 = """\
# Human ground truth for the Semester 5 papers.
#
# Waiting for the maintainer (not listed here): a Python "MID Test".

schema_version: "1.0"

college:
  id: test-college
  name: Test School, DAVV

course:
  id: bca
  name: BCA
  semester: 1

exams:
  # 2025-26
  - {id: mst1, name: MST-1, date: "2025-09", session: "2025-26"}
  - {id: end-2024-25, name: End Sem, date: "2024-12", session: "2024-25"}

subjects:
  - id: maths
    name: Mathematics
    aliases: []

files:
  - file: bca-sem1_2025-26_mst1.pdf
    exam: mst1
    pages:
      - {page: 1, subject: maths}   # "Mid Semester Test I"

  - file: bca-sem1_2024-25_end.pdf
    exam: end-2024-25
    pages:
      - {page: 1, subject: maths}
"""


class Merge(unittest.TestCase):
    exam = {"id": "mst2-2024-25", "name": "MST-2", "date": "2024-10", "session": "2024-25"}
    subject = {"id": "c-lang", "name": "C: Programming", "aliases": ["C", "yes"]}
    file = {"file": "bca-sem1_2024-25_mst2.pdf", "exam": "mst2-2024-25", "comment": 'made by the intake desk from "x"',
            "pages": [{"page": 1, "subject": "c-lang", "continues": False, "comment": '"a.pdf" page 1 (top half); blacked out'},
                      {"page": 2, "subject": "c-lang", "continues": True, "comment": ""}]}
    nothing = {"files": [], "exams": [], "subjects": []}
    mine = {"files": ["bca-sem1_2024-25_mst2.pdf"], "exams": ["mst2-2024-25"], "subjects": ["c-lang"]}

    def merged(self, text=SEM5, before=None, **kw):
        args = {"exams": [self.exam], "subjects": [self.subject], "files": [self.file], "held": ['"b.pdf" page 3: no year'], **kw}
        return export.merge(text, before=before or self.nothing, desk_name="M.Tech Int AIDS 5 year", **args)

    def test_existing_lines_stay_and_new_ones_go_at_the_end(self):
        out = self.merged()
        lines = out.splitlines()
        it = iter(lines)
        self.assertTrue(all(line in it for line in SEM5.splitlines()), "every original line, in the original order")
        m = yaml.safe_load(out)
        self.assertEqual([e["id"] for e in m["exams"]], ["mst1", "end-2024-25", "mst2-2024-25"])
        self.assertEqual(m["subjects"][-1], {"id": "c-lang", "name": "C: Programming", "aliases": ["C", "yes"]})
        self.assertEqual(m["files"][-1]["pages"], [{"page": 1, "subject": "c-lang", "rotation": 0}, {"page": 2, "subject": "c-lang", "continues_previous": True, "rotation": 0}])
        header = out.split("schema_version")[0]
        self.assertIn('# Held back by the intake desk from "M.Tech Int AIDS 5 year"', header)
        self.assertIn('#   - "b.pdf" page 3: no year', header)

    def test_writing_again_is_the_same_and_replaces_in_place(self):
        once = self.merged()
        self.assertEqual(self.merged(once, before=self.mine), once)
        exam = {**self.exam, "date": "2024-11"}
        file = {**self.file, "pages": self.file["pages"][:1]}
        again = self.merged(once, before=self.mine, exams=[exam], files=[file], held=[])
        m = yaml.safe_load(again)
        self.assertEqual([e["id"] for e in m["exams"]], ["mst1", "end-2024-25", "mst2-2024-25"])
        self.assertEqual(m["exams"][-1]["date"], "2024-11")
        self.assertEqual(len(m["files"][-1]["pages"]), 1)
        self.assertNotIn("Held back", again)

    def test_removing_the_desks_entries_gives_back_the_original(self):
        once = self.merged()
        self.assertEqual(export.merge(once, exams=[], subjects=[], files=[], held=[], before=self.mine, desk_name="M.Tech Int AIDS 5 year"), SEM5)

    def test_held_back_lines_stay_where_they_are(self):
        """Writing again gives the same text, after another desk added its own lines, and in a manifest with no
        header comment; taking them away gives the original back."""
        once = self.merged()
        other = export.merge(once, exams=[], subjects=[], files=[], held=["page 9: no subject"], before=self.nothing, desk_name="Other senior")
        self.assertEqual(self.merged(other, before=self.mine), other)
        bare = SEM5.split("\n\n", 1)[1]
        self.assertFalse(bare.startswith("#"))
        once = self.merged(bare)
        self.assertTrue(once.startswith("# Held back by the intake desk"))
        self.assertEqual(self.merged(once, before=self.mine), once)
        both = export.merge(once, exams=[], subjects=[], files=[], held=["page 9: no subject"], before=self.nothing, desk_name="Other senior")
        self.assertEqual(self.merged(both, before=self.mine), both)
        none = dict(exams=[], subjects=[], files=[], held=[])
        alone = export.merge(both, **none, before=self.mine, desk_name="M.Tech Int AIDS 5 year")
        self.assertEqual(export.merge(alone, **none, before=self.nothing, desk_name="Other senior"), bare)

    def test_two_desks_of_one_name_keep_their_held_back_lines_apart(self):
        """Two folders both called "papers": each knows its note by the lines it wrote last."""
        none, new = dict(exams=[], subjects=[], files=[]), {**self.nothing, "held": []}
        a, b = ['"a.pdf" page 1: no subject'], ['"b.pdf" page 2: no year']
        first = export.merge(SEM5, **none, held=a, before=new, desk_name="papers")
        both = export.merge(first, **none, held=b, before=new, desk_name="papers")
        self.assertEqual(both.count('Held back by the intake desk from "papers"'), 2)
        self.assertEqual(export.merge(both, **none, held=a, before={**self.nothing, "held": a}, desk_name="papers"), both)
        self.assertEqual(export.merge(both, **none, held=b, before={**self.nothing, "held": b}, desk_name="papers"), both)
        self.assertEqual(export.merge(both, **none, held=[], before={**self.nothing, "held": b}, desk_name="papers"), first)
        self.assertNotIn("a.pdf", export.merge(both, **none, held=[], before={**self.nothing, "held": a}, desk_name="papers"))

    def test_another_desks_held_back_lines_are_left_alone(self):
        once = self.merged()
        other = export.merge(once, exams=[], subjects=[], files=[], held=["page 9: no subject"], before=self.nothing, desk_name="Other senior")
        self.assertIn('#   - "b.pdf" page 3: no year', other)
        self.assertIn("#   - page 9: no subject", other)

    def test_template_placeholders_go_when_unused(self):
        c = CATALOG["courses"][0]
        with mock.patch.object(intake, "ROOT", Path("/repo")):
            text = intake.template(c, 1)
        out = export.merge(text, exams=[{**self.exam, "id": "mst2"}], subjects=[self.subject], files=[{**self.file, "exam": "mst2"}], held=[], before=self.nothing, desk_name="x")
        self.assertNotIn("TODO", "\n".join(line.split("#")[0] for line in out.splitlines()))
        m = yaml.safe_load(out)
        self.assertEqual([e["id"] for e in m["exams"]], ["mst2"])
        self.assertEqual([s["id"] for s in m["subjects"]], ["c-lang"])


def page_image(doc, i: int) -> Image.Image:
    pix = doc[i].get_pixmap(dpi=200)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def before_ids(text: str, note: str) -> str:
    """A manifest as a desk older than ids left it: no id in its "Held back" note or on its file entries."""
    return text.replace(f"; note {note}", "").replace(f" (note {note})", "")


def make_pdf(path: Path, pages: int, landscape: bool = False) -> None:
    """Pages with a red 'name' near the top left."""
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page(width=300 if landscape else 200, height=200 if landscape else 300)
        page.draw_rect(pymupdf.Rect(20, 20, 80, 35), color=None, fill=(1, 0, 0))
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)


class Write(unittest.TestCase):
    """A whole write, in a temporary repo (catalog + data/raw) with a folder of sources."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "repo"
        (self.root / "catalog").mkdir(parents=True)
        (self.root / "catalog" / "davv.json").write_text(json.dumps(CATALOG), encoding="utf-8")
        for p in (mock.patch.object(intake, "ROOT", self.root), mock.patch.object(intake, "CATALOG", self.root / "catalog" / "davv.json")):
            p.start()
            self.addCleanup(p.stop)
        self.src = Path(tmp.name) / "Senior folder"
        make_pdf(self.src / "tests.pdf", 3)
        make_pdf(self.src / "end" / "two papers.pdf", 1, landscape=True)
        self.sem1 = self.root / "data" / "raw" / "test-college" / "bca" / "sem1"
        self.sem2 = self.root / "data" / "raw" / "test-college" / "bca" / "sem2"

    def desk(self) -> Desk:
        use = {"status": "use", "course": "bca", "semester": 1, "kind": "mst1", "session": "2024-25"}
        return decisions.from_dict({
            "pages": {
                "tests.pdf#1": {"boxes": [[0.05, 0.03, 0.45, 0.15]], "parts": [{**use, "subject": "maths"}]},
                "tests.pdf#2": {"parts": [{"continues": True}]},
                "tests.pdf#3": {"parts": [{"status": "held", "reason": "no test number", "course": "bca", "semester": 2, "subject": "physics", "note": "20 marks"}]},
                "end/two papers.pdf#1": {"split": "v", "at": 0.5, "parts": [
                    {**use, "kind": "end", "subject": "maths"},
                    {**use, "kind": "end", "subject": "c-lang", "rotation": 90},
                ]},
            },
            "subjects": {"bca/1": [{"id": "c-lang", "name": "C Programming", "aliases": ["C"]}], "bca/2": []},
            "exam_dates": {"bca/1/2024-25/mst1": "2024-09", "bca/1/2024-25/end": "2024-12"},
        })

    def write(self, desk):
        sources, broken = list_sources(self.src)
        self.assertEqual(broken, [])
        return export.write(self.src, desk, sources)

    def test_write_check_and_write_again(self):
        intake.find_course("bca", 1)
        self.sem1.mkdir(parents=True)
        (self.sem1 / "manifest.yaml").write_text(intake.template(CATALOG["courses"][0], 1).replace(
            "subjects:\n  - id: TODO-subject-id\n    name: TODO Subject Name\n    aliases: []",
            "subjects:\n  - id: maths\n    name: Mathematics\n    aliases: [Maths]"), encoding="utf-8")
        desk = self.desk()
        plan, results = self.write(desk)
        self.assertEqual(plan.errors, [])
        self.assertEqual([r["manifest"] for r in results], ["data/raw/test-college/bca/sem1/manifest.yaml", "data/raw/test-college/bca/sem2/manifest.yaml"])
        self.assertTrue(results[0]["ok"], results[0]["check"])
        self.assertTrue(results[0]["check"].startswith("data/raw/test-college/bca/sem1/manifest.yaml: ready"), results[0]["check"])
        self.assertFalse(results[1]["ok"])  # only a held-back page: the new manifest still has its TODOs

        m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
        self.assertEqual({e["id"]: e["date"] for e in m["exams"]}, {"mst1": "2024-09", "end": "2024-12"})
        self.assertEqual([s["id"] for s in m["subjects"]], ["maths", "c-lang"])
        files = {f["file"]: f for f in m["files"]}
        # rotation 0: the desk's PDFs are already upright, so the pipeline does not ask which way they face
        self.assertEqual(files["bca-sem1_2024-25_mst1.pdf"]["pages"], [{"page": 1, "subject": "maths", "rotation": 0}, {"page": 2, "subject": "maths", "continues_previous": True, "rotation": 0}])
        self.assertEqual(files["bca-sem1_2024-25_end.pdf"]["pages"], [{"page": 1, "subject": "maths", "rotation": 0}, {"page": 2, "subject": "c-lang", "rotation": 0}])
        note = desk.written["data/raw/test-college/bca/sem1/manifest.yaml"]["note"]  # each file entry carries the desk's id
        self.assertIn(f'- file: bca-sem1_2024-25_mst1.pdf   # made by the intake desk from "Senior folder" (note {note})\n',
                      (self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
        held = (self.sem2 / "manifest.yaml").read_text(encoding="utf-8")
        self.assertTrue(held.splitlines()[1].startswith("# Made by the intake desk"))
        self.assertIn('"tests.pdf" page 3: no test number. physics. 20 marks', held)

        # The PDFs: 200 dpi pages, the name blacked out, the right half turned.
        with pymupdf.open(self.sem1 / "bca-sem1_2024-25_mst1.pdf") as doc:
            self.assertEqual(doc.page_count, 2)
            first = page_image(doc, 0)
            self.assertEqual(first.width, 556)  # the 200 dpi render of a 200 x 300 pt page, as the pipeline will see it
            self.assertAlmostEqual(first.height, 833, delta=1)
            self.assertLess(reds(first), 50)  # the red name is gone (JPEG edges aside)
            second = page_image(doc, 1)
            self.assertGreater(reds(second), 5000)  # page 2 had no box: its 60 x 15 pt name is still there
        with pymupdf.open(self.sem1 / "bca-sem1_2024-25_end.pdf") as doc:
            self.assertEqual([(round(p.rect.width), round(p.rect.height)) for p in doc], [(150, 200), (200, 150)])

        # Writing again changes nothing; moving the second test page elsewhere rewrites in place.
        before = (self.sem1 / "manifest.yaml").read_text(encoding="utf-8")
        self.assertEqual(self.write(desk)[0].errors, [])
        self.assertEqual((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"), before)
        desk.pages["tests.pdf#2"].parts[0] = Part(status="skip", reason="duplicate")
        desk.pages["end/two papers.pdf#1"].parts[1].status = "skip"
        plan, results = self.write(desk)
        m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
        self.assertEqual([len(f["pages"]) for f in m["files"]], [1, 1])
        self.assertEqual([s["id"] for s in m["subjects"]], ["maths"])  # c-lang is on no page now
        self.assertTrue(results[0]["ok"], results[0]["check"])

        # Every page skipped: the desk takes back its files, exams and subjects.
        for pg in desk.pages.values():
            for part in pg.parts:
                part.status, part.continues = "skip", False
        plan, results = self.write(desk)
        m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
        self.assertEqual((m["files"], m["exams"]), (None, None))
        self.assertEqual(sorted(p.name for p in self.sem1.iterdir()), ["manifest.yaml"])

    def sem1_manifest(self, newline: str = "\n") -> None:
        """Semester 1's manifest, with maths in it (as written on Windows when newline is CRLF)."""
        self.sem1.mkdir(parents=True, exist_ok=True)
        text = intake.template(CATALOG["courses"][0], 1).replace(
            "subjects:\n  - id: TODO-subject-id\n    name: TODO Subject Name\n    aliases: []",
            "subjects:\n  - id: maths\n    name: Mathematics\n    aliases: [Maths]")
        (self.sem1 / "manifest.yaml").write_bytes(text.replace("\n", newline).encode("utf-8"))

    def test_write_is_done_only_while_the_manifests_and_pdfs_are_what_a_write_would_leave(self):
        """The pipeline reads the manifests and PDFs on disk, never the decisions: after any change made
        since the last Write (on the desk or not), the desk must not show Write as done."""
        import os

        self.sem1_manifest("\r\n")
        desk = self.desk()
        sources, _ = list_sources(self.src)
        fresh = lambda: export.freshness(self.src, desk, sources)  # noqa: E731
        sem1, sem2 = "data/raw/test-college/bca/sem1/manifest.yaml", "data/raw/test-college/bca/sem2/manifest.yaml"
        self.assertEqual(fresh(), {"fresh": False, "stale": {sem1: "not written yet", sem2: "not written yet"}, "blocked": ""})
        self.write(desk)
        self.assertEqual(fresh(), {"fresh": True, "stale": {}, "blocked": ""})
        self.assertIn(b"\r\n", (self.sem1 / "manifest.yaml").read_bytes())  # the line endings it had
        self.assertTrue(all(w.get("pictures") for w in desk.written.values()))
        self.assertEqual(decisions.load(self.src).written, desk.written)  # saved with the rest

        # What the manifest says (here a class section), and back: a Write would leave it as it is again.
        desk.pages["end/two papers.pdf#1"].parts[0].class_section = "A"
        self.assertEqual(fresh(), {"fresh": False, "stale": {sem1: "the manifest is not what the pages say now"}, "blocked": ""})
        desk.pages["end/two papers.pdf#1"].parts[0].class_section = ""
        self.assertEqual(fresh(), {"fresh": True, "stale": {}, "blocked": ""})

        # What only the PDFs show: a black-out box, a turn, the split, the source file itself.
        drawn = {sem1: "a page's turn, split or black-out changed since (or its source file did)"}
        desk.pages["tests.pdf#1"].boxes[0][2] = 0.6
        self.assertEqual(fresh(), {"fresh": False, "stale": drawn, "blocked": ""})
        desk.pages["tests.pdf#1"].boxes[0][2] = 0.45
        desk.pages["tests.pdf#1"].rotation = 180  # the whole page turned
        self.assertEqual(fresh(), {"fresh": False, "stale": drawn, "blocked": ""})
        desk.pages["tests.pdf#1"].rotation = 0
        desk.pages["end/two papers.pdf#1"].parts[1].rotation = 180
        self.assertEqual(fresh(), {"fresh": False, "stale": drawn, "blocked": ""})
        desk.pages["end/two papers.pdf#1"].parts[1].rotation = 90
        desk.pages["end/two papers.pdf#1"].at = 0.6
        self.assertEqual(fresh(), {"fresh": False, "stale": drawn, "blocked": ""})
        desk.pages["end/two papers.pdf#1"].at = 0.5
        source = self.src / "tests.pdf"
        st = source.stat()
        os.utime(source, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))  # another file of the same name
        self.assertEqual(fresh(), {"fresh": False, "stale": drawn, "blocked": ""})
        os.utime(source, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(fresh(), {"fresh": True, "stale": {}, "blocked": ""})

        # A PDF gone or replaced, or the manifest edited by hand.
        pdf = self.sem1 / "bca-sem1_2024-25_end.pdf"
        kept = pdf.read_bytes()
        pdf.unlink()
        self.assertEqual(fresh(), {"fresh": False, "stale": {sem1: "bca-sem1_2024-25_end.pdf is missing"}, "blocked": ""})
        pdf.write_bytes(kept)  # the same bytes at another time (a copy from a backup): still the desk's PDF
        self.assertEqual(fresh(), {"fresh": True, "stale": {}, "blocked": ""})
        pdf.write_bytes(kept + b"\n% made again by hand\n")
        self.assertEqual(fresh(), {"fresh": False, "stale": {sem1: OTHER_PDF.format("bca-sem1_2024-25_end.pdf")}, "blocked": ""})
        pdf.write_bytes(kept)
        manifest = self.sem1 / "manifest.yaml"
        text = manifest.read_bytes()
        manifest.write_bytes(text.replace(b"subject: c-lang", b"subject: maths"))
        self.assertEqual(fresh(), {"fresh": False, "stale": {sem1: "the manifest is not what the pages say now"}, "blocked": ""})
        manifest.write_bytes(text.replace(b"\r\n", b"\n"))  # the same lines, other line endings
        self.assertEqual(fresh(), {"fresh": True, "stale": {}, "blocked": ""})

        # Written by a desk from before this check: it cannot know what that one drew, so once more.
        del desk.written[sem2]["pictures"]
        del desk.written[sem1]["pdfs"]
        self.assertEqual(fresh(), {"fresh": False, "stale": {sem1: OLDER_DESK, sem2: OLDER_DESK}, "blocked": ""})
        self.write(desk)
        self.assertEqual(fresh(), {"fresh": True, "stale": {}, "blocked": ""})

        # A page now goes to a semester not written yet; a plan with errors cannot be written at all.
        desk.pages["tests.pdf#3"].parts[0] = Part(status="use", course="bca", semester=3, subject="maths", kind="mst1", session="2024-25")
        self.assertEqual(fresh()["stale"].get("data/raw/test-college/bca/sem3/manifest.yaml"), "not written yet")
        desk.pages["tests.pdf#3"].parts[0] = Part(status="use", course="bca", semester=1, kind="mst1", session="2024-25")  # no subject
        self.assertFalse(fresh()["fresh"])
        self.assertEqual(fresh()["blocked"], "Your decisions have 1 problem to fix before they can be written (Write… lists it).")

    def test_a_written_entry_keeps_its_fingerprint_and_an_older_one_has_none(self):
        written = {"m.yaml": {"files": ["a.pdf"], "exams": ["mst1"], "subjects": [], "held": ["p3: no year"], "pictures": "0123abcd", "pdfs": {"a.pdf": ["12:34", "ab"]}},
                   "stopped.yaml": {"files": ["c.pdf", "d.pdf"], "exams": ["end"], "subjects": [], "held": [], "claimed": ["d.pdf"],
                                    "claimed_exams": ["end"], "claimed_subjects": [],
                                    "pdfs": {"c.pdf": ["1:2", "cd"]}, "held_any": [[], ["p3: no year"], None], "unfinished": True},
                   "old.yaml": {"files": ["b.pdf"], "exams": [], "subjects": []}}
        self.assertEqual(decisions.from_dict({"written": written}).written, written)

    def test_a_write_that_stops_midway_is_never_taken_for_a_finished_one(self):
        """The first PDF is drawn again, the second cannot be (open in a PDF viewer on Windows, say). Once the
        change is undone the decisions match the last whole Write again, but the first PDF holds the change."""
        self.sem1_manifest()
        desk = self.desk()
        sources, _ = list_sources(self.src)
        self.write(desk)
        desk.pages["tests.pdf#1"].rotation = 180
        real, calls = intake.save_pdf, []

        def save_pdf(images, out):
            real(images, out)
            calls.append(out)
            if len(calls) == 2:
                raise PermissionError("the PDF is open in another program")

        with mock.patch.object(intake, "save_pdf", save_pdf), self.assertRaises(PermissionError):
            self.write(desk)
        self.assertEqual(list(self.sem1.glob("*.tmp.pdf")), [])  # nothing half-written is left
        desk.pages["tests.pdf#1"].rotation = 0
        sem1 = "data/raw/test-college/bca/sem1/manifest.yaml"
        self.assertEqual(export.freshness(self.src, desk, sources), {"fresh": False, "stale": {sem1: STOPPED}, "blocked": ""})
        self.assertEqual(decisions.load(self.src).written[sem1].get("unfinished"), True)  # saved before anything was written
        self.write(desk)
        self.assertEqual(export.freshness(self.src, desk, sources), FRESH)

    def test_a_write_that_stops_at_saving_its_record_never_adds_a_paper_twice(self):
        """desk-decisions.json cannot be saved (another program has it open, say) and the desk is started
        again. Before anything is written: nothing changes. Once the manifest is: the next Write replaces
        the paper in place, never adding it a second time."""
        self.sem1_manifest()
        desk = self.desk()
        sources, _ = list_sources(self.src)
        self.write(desk)
        for part in desk.pages["end/two papers.pdf#1"].parts:
            part.session = "2023-24"  # the End Sem was another year
        decisions.save(self.src, desk)  # the page saves every change
        real, calls = decisions.save, []

        def save_failing(at):
            def save(*args):
                calls.append(1)
                if len(calls) == at:
                    raise PermissionError("desk-decisions.json is open in another program")
                return real(*args)
            return save

        manifest, pdfs = self.sem1 / "manifest.yaml", lambda: sorted(p.name for p in self.sem1.glob("*.pdf"))  # noqa: E731
        text, before = manifest.read_bytes(), pdfs()
        with mock.patch.object(export, "save", save_failing(1)), self.assertRaises(PermissionError):
            self.write(desk)
        self.assertEqual((manifest.read_bytes(), pdfs()), (text, before))  # nothing written

        sem1 = "data/raw/test-college/bca/sem1/manifest.yaml"
        # Its PDFs are written, the manifest is not; then the manifest is, and saving right after it fails; then
        # saving its whole record fails; then a black-out box is added and its PDFs are drawn again, their record
        # not saved.
        for i, at in enumerate((2, 3, 4, 2)):
            if i == 3:
                desk.pages["end/two papers.pdf#1"].boxes = [[0.6, 0.1, 0.9, 0.2]]
            calls.clear()
            with mock.patch.object(export, "save", save_failing(at)), self.assertRaises(PermissionError):
                self.write(desk)
            desk = decisions.load(self.src)  # the desk started again
            self.assertEqual(export.freshness(self.src, desk, sources), {"fresh": False, "stale": {sem1: STOPPED}, "blocked": ""}, at)
        plan, results = self.write(desk)
        self.assertNotIn("duplicate", " ".join(w["message"] for w in plan.warnings))
        self.assertTrue(results[0]["ok"], results[0]["check"])
        m = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        self.assertEqual([f["file"] for f in m["files"]], ["bca-sem1_2024-25_mst1.pdf", "bca-sem1_2023-24_end.pdf"])
        self.assertEqual(pdfs(), ["bca-sem1_2023-24_end.pdf", "bca-sem1_2024-25_mst1.pdf"])
        self.assertEqual(export.freshness(self.src, desk, sources), FRESH)

    def test_a_name_a_stopped_write_never_wrote_is_left_to_the_folder_that_did(self):
        """Folder A's Write stops before its new End Sem PDF is written; folder B then files its own End Sem of
        that year under the same name. A's next Write leaves B's paper alone, whether A still has its End
        Sem (it gets _2) or has skipped it."""
        for skip in (False, True):
            with self.subTest(skip=skip):
                self.setUp()
                self.sem1_manifest()
                other = self.src.parent / "Second folder"
                make_pdf(other / "more.pdf", 1)
                paper = {"status": "use", "course": "bca", "semester": 1, "session": "2024-25"}
                a = decisions.from_dict({"pages": {
                    "tests.pdf#1": {"parts": [{**paper, "subject": "maths", "kind": "mst1"}]},
                    "tests.pdf#2": {"parts": [{"status": "skip", "reason": "not a question paper"}]},
                    "tests.pdf#3": {"parts": [{"status": "skip", "reason": "not a question paper"}]},
                    "end/two papers.pdf#1": {"parts": [{"status": "skip", "reason": "not a question paper"}]}},
                    "subjects": {"bca/1": [{"id": "c-lang", "name": "C Programming", "aliases": []}]}})
                b = decisions.from_dict({"pages": {"more.pdf#1": {"parts": [{**paper, "subject": "c-lang", "kind": "end"}]}},
                                         "subjects": {"bca/1": [{"id": "c-lang", "name": "C Programming", "aliases": []}]}})
                sa, sb = list_sources(self.src)[0], list_sources(other)[0]
                export.write(self.src, a, sa)
                a.pages["end/two papers.pdf#1"].parts[0] = Part(**{**paper, "status": "use", "subject": "maths", "kind": "end"})
                real = intake.save_pdf

                def stop_at_end(images, out):
                    if "_end" in Path(out).name:
                        raise PermissionError("the PDF is open in another program")
                    real(images, out)

                with mock.patch.object(intake, "save_pdf", stop_at_end), self.assertRaises(PermissionError):
                    export.write(self.src, a, sa)
                a = decisions.load(self.src)
                export.write(other, b, sb)
                theirs = (self.sem1 / "bca-sem1_2024-25_end.pdf").read_bytes()
                if skip:
                    a.pages["end/two papers.pdf#1"].parts[0] = Part(status="skip", reason="not a question paper")
                plan, results = export.write(self.src, a, sa)
                self.assertTrue(results[0]["ok"], results[0]["check"])
                self.assertEqual((self.sem1 / "bca-sem1_2024-25_end.pdf").read_bytes(), theirs)
                m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
                files = {f["file"]: [p["subject"] for p in f["pages"]] for f in m["files"]}
                self.assertEqual(files["bca-sem1_2024-25_end.pdf"], ["c-lang"])
                self.assertEqual(files.get("bca-sem1_2024-25_end_2.pdf"), None if skip else ["maths"])
                self.assertEqual(export.freshness(self.src, a, sa), FRESH)
                self.assertEqual(export.freshness(other, b, sb), FRESH)

    def stop_after_the_manifest(self, stop: str, removing: str = ""):
        """A Write that stops once the manifest is written: at removing that PDF (open in a viewer: the desk
        goes on running), or at saving desk-decisions.json (the desk is started again) right after the
        manifest ("claim") or at the end ("record")."""
        if stop == "pdf":
            real = Path.unlink

            def unlink(path, *args, **kw):
                if path.name == removing:
                    raise PermissionError(f"{removing} is open in another program")
                return real(path, *args, **kw)

            return mock.patch.object(Path, "unlink", unlink)
        real_save, calls, at = export.save, [], {"claim": 3, "record": 4}[stop]

        def save(*args):
            calls.append(1)
            if len(calls) == at:
                raise PermissionError("desk-decisions.json is open in another program")
            return real_save(*args)

        return mock.patch.object(export, "save", save)

    def test_an_exam_a_stopped_write_removed_is_the_other_folders_once_its_paper_is_there(self):
        """Folder A skips its no-year Physics End Sem (Physics a subject it added), and that Write stops after
        the manifest is written. Folder B then writes its own no-year Physics End Sem, which makes end-undated
        and its Physics. A's page used again gets an exam of its own (it never joins B's sitting), and B's
        Physics stays B's. (When the save right after A's manifest failed, A started again takes Physics for its
        own still, as with its manifest not written: kept as the manifest has it, with a warning.)"""
        paper = {"status": "use", "course": "bca", "semester": 1, "kind": "end", "session": "undated"}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        rel = "data/raw/test-college/bca/sem1/manifest.yaml"
        for stop in ("pdf", "claim", "record"):
            with self.subTest(stop=stop):
                self.setUp()
                self.sem1_manifest()
                other = self.src.parent / "Second folder"
                make_pdf(other / "more.pdf", 1)
                a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "subject": "maths", "kind": "mst1", "session": "2024-25"}]},
                                                   "tests.pdf#2": skip, "tests.pdf#3": skip,
                                                   "end/two papers.pdf#1": {"parts": [{**paper, "subject": "physics"}]}},
                                         "subjects": {"bca/1": [{"id": "physics", "name": "Physics", "aliases": []}]}})
                b = decisions.from_dict({"pages": {"more.pdf#1": {"parts": [{**paper, "subject": "physics"}]}},
                                         "subjects": {"bca/1": [{"id": "physics", "name": "Applied Physics", "aliases": []}]}})
                sa, sb = list_sources(self.src)[0], list_sources(other)[0]
                export.write(self.src, a, sa)
                a.pages["end/two papers.pdf#1"].parts[0] = Part(status="skip", reason="not a question paper")
                with self.stop_after_the_manifest(stop, "bca-sem1_undated_end.pdf"), self.assertRaises(PermissionError):
                    export.write(self.src, a, sa)
                if stop != "pdf":  # the desk started again
                    a = decisions.load(self.src)
                export.write(other, b, sb)
                theirs = b.written[rel]["files"][0]
                pdf = (self.sem1 / theirs).read_bytes()
                a.pages["end/two papers.pdf#1"].parts[0] = Part(**{**paper, "subject": "physics"})
                plan, results = export.write(self.src, a, sa)
                self.assertTrue(results[0]["ok"], results[0]["check"])
                self.assertEqual([w["message"] for w in plan.warnings if "undated" in w["message"] or ("hysics" in w["message"] and stop != "claim")], [])
                m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
                no_year = {f["file"]: f["exam"] for f in m["files"] if "undated" in f["exam"]}
                self.assertEqual(no_year.pop(theirs), "end-undated")
                self.assertEqual(list(no_year.values()), ["end-undated-2"])  # A's
                self.assertEqual([x["name"] for x in m["subjects"] if x["id"] == "physics"], ["Applied Physics"])
                self.assertEqual((self.sem1 / theirs).read_bytes(), pdf)
                self.assertEqual(sorted(p.name for p in self.sem1.glob("*.pdf")), sorted(f["file"] for f in m["files"]))
                self.assertNotIn("end-undated", a.written[rel]["exams"])
                self.assertEqual("physics" in a.written[rel]["subjects"], stop == "claim")
                self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))

    def test_what_a_write_stopped_before_its_manifest_was_removing_stays_the_folders(self):
        """Three folders. Day 1 adds the 2024-25 End Sem (exam end), or subject C (c-lang); day 2's paper joins
        it; both papers turn out to be something else, so day 1 has one more Write to remove it, and that Write
        stops at a PDF, before the manifest. Day 3's paper joins it, then is skipped: day 1 still owns it, so
        its next Write removes it and the manifest passes the check."""
        papers = {"exam": [("2024-25", "maths"), ("2024-25", "c-lang"), ("2023-24", "maths"), ("2023-24", "c-lang"), ("2024-25", "maths")],
                  "subject": [("2024-25", "c-lang"), ("2023-24", "c-lang"), ("2024-25", "maths"), ("2023-24", "maths"), ("2022-23", "c-lang")]}
        for what, (one, two, one_again, two_again, three) in papers.items():
            with self.subTest(what=what):
                self.setUp()
                self.sem1_manifest()
                folders, desks = [], []
                for i in range(3):
                    folders.append(self.src.parent / f"day {i + 1}")
                    make_pdf(folders[i] / "scan.pdf", 1)
                    box = [0.1 + 0.1 * i, 0.5, 0.15 + 0.1 * i, 0.6]  # so no two folders draw the same PDF
                    desks.append(decisions.from_dict({"pages": {"scan.pdf#1": {"boxes": [box], "parts": [{"status": "skip", "reason": "not a question paper"}]}},
                                                      "subjects": {"bca/1": [{"id": "c-lang", "name": "C Programming", "aliases": []}]}}))

                def write(i, paper=None):
                    if paper:
                        desks[i].pages["scan.pdf#1"].parts[0] = Part(status="use", course="bca", semester=1, kind="end", session=paper[0], subject=paper[1])
                    return export.write(folders[i], desks[i], list_sources(folders[i])[0])[1][0]

                write(0, one)
                write(1, two)
                write(0, one_again)
                write(1, two_again)
                with mock.patch.object(intake, "save_pdf", mock.Mock(side_effect=PermissionError("open in another program"))), self.assertRaises(PermissionError):
                    write(0)
                write(2, three)
                write(0)
                desks[2].pages["scan.pdf#1"].parts[0] = Part(status="skip", reason="not a question paper")
                write(2)
                result = write(0)
                self.assertTrue(result["ok"], result["check"])
                m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
                if what == "exam":
                    self.assertNotIn("end", [e["id"] for e in m["exams"]])
                else:
                    self.assertNotIn("c-lang", [x["id"] for x in m["subjects"]])
                for i in range(3):
                    self.assertEqual(export.freshness(folders[i], desks[i], list_sources(folders[i])[0]), FRESH, i)

    def test_a_no_year_exam_a_stopped_write_only_planned_is_the_other_folders(self):
        """Folder A's Write of a new no-year C End Sem (and a C subject of its own) stops before the manifest;
        folder B then writes its own no-year C End Sem, which makes end-undated and its C subject. A's next
        Write gives its paper an exam of its own and leaves B's exam and subject alone."""
        self.sem1_manifest()
        other = self.src.parent / "Second folder"
        make_pdf(other / "more.pdf", 1)
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        use = {"status": "use", "course": "bca", "semester": 1}
        a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**use, "subject": "maths", "kind": "mst1", "session": "2024-25"}]},
                                           "tests.pdf#2": skip, "tests.pdf#3": skip, "end/two papers.pdf#1": skip},
                                 "subjects": {"bca/1": [{"id": "c-lang", "name": "C Programming", "aliases": []}]}})
        b = decisions.from_dict({"pages": {"more.pdf#1": {"parts": [{**use, "subject": "c-lang", "kind": "end", "session": "undated"}]}},
                                 "subjects": {"bca/1": [{"id": "c-lang", "name": "C Language", "aliases": []}]}})
        sa, sb = list_sources(self.src)[0], list_sources(other)[0]
        rel = "data/raw/test-college/bca/sem1/manifest.yaml"
        export.write(self.src, a, sa)
        a.pages["end/two papers.pdf#1"].parts[0] = Part(**{**use, "status": "use", "subject": "c-lang", "kind": "end", "session": "undated"})
        with mock.patch.object(intake, "save_pdf", mock.Mock(side_effect=PermissionError("open in another program"))), self.assertRaises(PermissionError):
            export.write(self.src, a, sa)
        a = decisions.load(self.src)
        export.write(other, b, sb)
        plan, results = export.write(self.src, a, sa)
        self.assertTrue(results[0]["ok"], results[0]["check"])
        self.assertNotIn("c-lang", " ".join(w["message"] for w in plan.warnings))
        m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
        exams = {f["file"]: f["exam"] for f in m["files"]}
        self.assertEqual(exams["bca-sem1_undated_end.pdf"], "end-undated")  # B's
        self.assertEqual(exams["bca-sem1_undated_end_2.pdf"], "end-undated-2")  # A's
        self.assertEqual([s["name"] for s in m["subjects"] if s["id"] == "c-lang"], ["C Language"])
        self.assertNotIn("end-undated", a.written[rel]["exams"])
        self.assertNotIn("c-lang", a.written[rel]["subjects"])
        self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))

    def test_an_exam_a_stopped_write_made_stays_the_folders_once_its_paper_is_there(self):
        """Folder A's first Write makes exam mst1 and stops after the manifest; folder B's paper joins mst1. A's
        paper turns out to be 2023-24, and that Write stops after the manifest too. mst1 is still A's: once B's
        paper leaves it, A's next Write removes it, so no exam is left with no paper."""
        self.sem1_manifest()
        other = self.src.parent / "Second folder"
        make_pdf(other / "more.pdf", 1)
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        use = {"status": "use", "course": "bca", "semester": 1, "kind": "mst1", "session": "2024-25"}
        a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**use, "subject": "maths"}]}, "tests.pdf#2": skip,
                                           "tests.pdf#3": skip, "end/two papers.pdf#1": skip}})
        b = decisions.from_dict({"pages": {"more.pdf#1": {"parts": [{**use, "subject": "c-lang"}]}},
                                 "subjects": {"bca/1": [{"id": "c-lang", "name": "C Programming", "aliases": []}]}})
        sa, sb = list_sources(self.src)[0], list_sources(other)[0]
        real, calls = export.save, []

        def stop_at_the_end(*args):
            calls.append(1)
            if len(calls) == 4:  # the record of the whole Write
                raise PermissionError("desk-decisions.json is open in another program")
            return real(*args)

        with mock.patch.object(export, "save", stop_at_the_end), self.assertRaises(PermissionError):
            export.write(self.src, a, sa)
        a = decisions.load(self.src)
        export.write(other, b, sb)
        a.pages["tests.pdf#1"].parts[0].session = "2023-24"
        calls.clear()
        with mock.patch.object(export, "save", stop_at_the_end), self.assertRaises(PermissionError):
            export.write(self.src, a, sa)
        a = decisions.load(self.src)
        plan, results = export.write(self.src, a, sa)
        self.assertTrue(results[0]["ok"], results[0]["check"])
        b.pages["more.pdf#1"].parts[0] = Part(status="skip", reason="not a question paper")
        export.write(other, b, sb)
        plan, results = export.write(self.src, a, sa)
        self.assertTrue(results[0]["ok"], results[0]["check"])  # mst1 is gone with B's paper
        m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
        self.assertEqual([(f["file"], f["exam"]) for f in m["files"]], [("bca-sem1_2023-24_mst1.pdf", "mst1-2023-24")])
        self.assertEqual([e["id"] for e in m["exams"]], ["mst1-2023-24"])
        self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))

    def test_a_pdf_a_stopped_write_was_removing_is_left_to_the_folder_that_takes_its_name(self):
        """Folder A skips its End Sem. That Write stops at the manifest, or after it before its record is
        saved, and the desk is started again. Folder B then writes its own End Sem of that year. A's next
        Write removes its own End Sem and leaves B's PDF, paper and exam alone."""
        paper = {"status": "use", "course": "bca", "semester": 1, "session": "2024-25", "subject": "maths"}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        for stop, older in (("manifest", False), ("record", False), ("manifest", True)):
            with self.subTest(stop=stop, older=older):
                self.setUp()
                self.sem1_manifest()
                other = self.src.parent / "Second folder"
                make_pdf(other / "more.pdf", 1)
                a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "kind": "mst1"}]}, "tests.pdf#2": skip,
                                                   "tests.pdf#3": skip, "end/two papers.pdf#1": {"parts": [{**paper, "kind": "end"}]}}})
                b = decisions.from_dict({"pages": {"more.pdf#1": {"parts": [{**paper, "kind": "end"}]}}})
                sa, sb = list_sources(self.src)[0], list_sources(other)[0]
                export.write(self.src, a, sa)
                if older:  # written by a desk that kept no record of its PDFs, nor ids
                    was = a.written["data/raw/test-college/bca/sem1/manifest.yaml"]
                    a.written["data/raw/test-college/bca/sem1/manifest.yaml"] = {n: was[n] for n in ("files", "exams", "subjects")}
                    (self.sem1 / "manifest.yaml").write_text(before_ids((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"), was["note"]), encoding="utf-8")
                a.pages["end/two papers.pdf#1"].parts[0] = Part(status="skip", reason="not a question paper")
                real, calls = export.save, []

                def save(*args):
                    calls.append(1)
                    if len(calls) == 4:  # the record of the whole Write
                        raise PermissionError("desk-decisions.json is open in another program")
                    return real(*args)

                stopping = (mock.patch.object(export, "_write_text", mock.Mock(side_effect=PermissionError("the manifest is open")))
                            if stop == "manifest" else mock.patch.object(export, "save", save))
                with stopping, self.assertRaises(PermissionError):
                    export.write(self.src, a, sa)
                a = decisions.load(self.src)
                export.write(other, b, sb)
                m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
                theirs = next(f["file"] for f in m["files"] if f["file"] in b.written["data/raw/test-college/bca/sem1/manifest.yaml"]["files"])
                pdf = (self.sem1 / theirs).read_bytes()
                plan, results = export.write(self.src, a, sa)
                self.assertTrue(results[0]["ok"], results[0]["check"])
                m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
                self.assertEqual([f["file"] for f in m["files"]], ["bca-sem1_2024-25_mst1.pdf", theirs])
                self.assertEqual((self.sem1 / theirs).read_bytes(), pdf)
                self.assertEqual(sorted(p.name for p in self.sem1.glob("*.pdf")), sorted(["bca-sem1_2024-25_mst1.pdf", theirs]))
                self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))

    def drop_by_hand(self, name: str, exam: str = "") -> None:
        """The maintainer deletes a paper by hand: its entry in the manifest (and its exam, if given) and its PDF."""
        manifest = self.sem1 / "manifest.yaml"
        lines = manifest.read_text(encoding="utf-8").splitlines()
        i, j = export._item(lines, *export._section(lines, "files"), "file", name)
        del lines[i - (not lines[i - 1].strip()):j]  # and the blank line before it
        if exam:
            del lines[slice(*export._item(lines, *export._section(lines, "exams"), "id", exam))]
        manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
        (self.sem1 / name).unlink()

    def test_a_name_freed_by_hand_and_taken_by_another_folder_stays_that_folders(self):
        """Folder A wrote its MST-1. The maintainer deletes its entry and PDF by hand (its exam too, or not), and
        folder B files its own MST-1 of that year under the name now free. A's record still has the name, but
        the entry carries B's id: A's next Write files A's paper under _2 and leaves B's entry and PDF alone.
        From then on neither folder's Write changes the other's papers."""
        paper = {"status": "use", "course": "bca", "semester": 1, "session": "2024-25", "kind": "mst1"}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        name, rel = "bca-sem1_2024-25_mst1.pdf", "data/raw/test-college/bca/sem1/manifest.yaml"
        for exam in ("", "mst1"):
            with self.subTest(exam=exam):
                self.setUp()
                self.sem1_manifest()
                other = self.src.parent / "Second folder"
                make_pdf(other / "more.pdf", 1)
                a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "subject": "maths"}]}, "tests.pdf#2": skip,
                                                   "tests.pdf#3": skip, "end/two papers.pdf#1": skip}})
                b = decisions.from_dict({"pages": {"more.pdf#1": {"parts": [{**paper, "subject": "c-lang"}]}},
                                         "subjects": {"bca/1": [{"id": "c-lang", "name": "C Programming", "aliases": []}]}})
                sa, sb = list_sources(self.src)[0], list_sources(other)[0]
                export.write(self.src, a, sa)
                self.drop_by_hand(name, exam)
                export.write(other, b, sb)
                self.assertEqual(b.written[rel]["files"], [name])
                self.assertIn(f'(note {b.written[rel]["note"]})', (self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
                for folder, desk, sources in [(self.src, a, sa), (other, b, sb)] * 2:
                    theirs = (self.sem1 / name).read_bytes()  # B draws its PDF again at each of its own Writes
                    plan, results = export.write(folder, desk, sources)
                    self.assertTrue(results[0]["ok"], results[0]["check"])
                    if folder == self.src:
                        self.assertEqual((self.sem1 / name).read_bytes(), theirs)
                    m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
                    self.assertEqual({f["file"]: [p["subject"] for p in f["pages"]] for f in m["files"]},
                                     {name: ["c-lang"], "bca-sem1_2024-25_mst1_2.pdf": ["maths"]})
                    self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))
                self.assertEqual((a.written[rel]["files"], b.written[rel]["files"]), (["bca-sem1_2024-25_mst1_2.pdf"], [name]))

    def test_a_no_year_paper_filed_again_never_joins_the_no_year_exam_another_folder_made_again(self):
        """Folder A filed a no-year End Sem. The maintainer deletes its entry, PDF and exam by hand, and folder B
        files its own no-year End Sem: B makes exam end-undated again, under the name now free. A's paper, filed
        again, gets a no-year exam of its own: two folders' no-year papers are never one sitting."""
        paper = {"status": "use", "course": "bca", "semester": 1, "session": "undated", "kind": "end"}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        name, rel = "bca-sem1_undated_end.pdf", "data/raw/test-college/bca/sem1/manifest.yaml"
        self.sem1_manifest()
        other = self.src.parent / "Second folder"
        make_pdf(other / "more.pdf", 1)
        a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "subject": "maths"}]}, "tests.pdf#2": skip,
                                           "tests.pdf#3": skip, "end/two papers.pdf#1": skip}})
        b = decisions.from_dict({"pages": {"more.pdf#1": {"parts": [{**paper, "subject": "c-lang"}]}},
                                 "subjects": {"bca/1": [{"id": "c-lang", "name": "C Programming", "aliases": []}]}})
        sa, sb = list_sources(self.src)[0], list_sources(other)[0]
        export.write(self.src, a, sa)
        self.assertEqual((a.written[rel]["files"], a.written[rel]["exams"]), ([name], ["end-undated"]))
        self.drop_by_hand(name, "end-undated")
        export.write(other, b, sb)
        self.assertEqual((b.written[rel]["files"], b.written[rel]["exams"]), ([name], ["end-undated"]))
        for folder, desk, sources in [(self.src, a, sa), (other, b, sb)] * 2:
            plan, results = export.write(folder, desk, sources)
            self.assertTrue(results[0]["ok"], results[0]["check"])
            m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
            self.assertEqual({f["file"]: (f["exam"], [p["subject"] for p in f["pages"]]) for f in m["files"]},
                             {name: ("end-undated", ["c-lang"]), "bca-sem1_undated_end_2.pdf": ("end-undated-2", ["maths"])})
            self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))

    def test_a_record_that_lost_its_id_keeps_its_papers(self):
        """desk-decisions.json back from a backup older than ids (or saved by a desk that drops them): the record
        has no id while its entries in the manifest carry one. It cannot tell its id from another's, so its
        entries go by the record: the desk asks for one more Write, which gives them a new id and files no paper
        twice."""
        paper = {"status": "use", "course": "bca", "semester": 1, "session": "2024-25", "subject": "maths"}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        mst1, end, rel = "bca-sem1_2024-25_mst1.pdf", "bca-sem1_2024-25_end.pdf", "data/raw/test-college/bca/sem1/manifest.yaml"
        self.sem1_manifest()
        a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "kind": "mst1"}]}, "tests.pdf#2": skip,
                                           "tests.pdf#3": skip, "end/two papers.pdf#1": {"parts": [{**paper, "kind": "end"}]}}})
        sa = list_sources(self.src)[0]
        export.write(self.src, a, sa)
        old = a.written[rel].pop("note")
        decisions.save(self.src, a)
        a = decisions.load(self.src)
        self.assertEqual(export.freshness(self.src, a, sa)["stale"], {rel: NO_ID})
        plan, results = export.write(self.src, a, sa)
        self.assertTrue(results[0]["ok"], results[0]["check"])
        self.assertEqual(plan.warnings, [])
        text = (self.sem1 / "manifest.yaml").read_text(encoding="utf-8")
        self.assertEqual({f["file"]: f["exam"] for f in yaml.safe_load(text)["files"]}, {mst1: "mst1", end: "end"})
        self.assertEqual((text.count(f"(note {old})"), text.count(f"(note {a.written[rel]['note']})")), (0, 2))
        self.assertEqual(sorted(p.name for p in self.sem1.glob("*.pdf")), [end, mst1])
        self.assertEqual(export.freshness(self.src, a, sa), FRESH)

    def test_an_entry_edited_by_hand_stays_with_the_folder_its_id_names(self):
        """The id is read wherever it is on an entry's first line, whatever its case or quotes: a note added
        after it by hand, or the comment in capitals or single quotes, never makes another folder's entry this
        folder's, nor this folder's another's. With the comment gone, the entry goes by the record, and the desk
        asks for one more Write."""
        paper = {"status": "use", "course": "bca", "semester": 1, "session": "2024-25"}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        name, end, rel = "bca-sem1_2024-25_mst1.pdf", "bca-sem1_2024-25_end.pdf", "data/raw/test-college/bca/sem1/manifest.yaml"
        edits = {"a note after it": lambda c: c + " - checked against the photo", "capitals": str.upper,
                 "single quotes": lambda c: c.replace('"', "'")}

        def comment(file: str, change) -> None:  # the comment on the first line of the entry of `file`, edited by hand
            manifest = self.sem1 / "manifest.yaml"
            lines = manifest.read_text(encoding="utf-8").splitlines()
            i = export._item(lines, *export._section(lines, "files"), "file", file)[0]
            head, sep, c = lines[i].partition("#")
            lines[i] = head + sep + change(c)
            manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")

        for how, change in edits.items():
            with self.subTest(edit=how):
                self.setUp()
                self.sem1_manifest()
                manifest = self.sem1 / "manifest.yaml"
                other = self.src.parent / "Second folder"
                make_pdf(other / "more.pdf", 1)
                a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "kind": "mst1", "subject": "maths"}]}, "tests.pdf#2": skip,
                                                   "tests.pdf#3": skip, "end/two papers.pdf#1": {"parts": [{**paper, "kind": "end", "subject": "maths"}]}}})
                b = decisions.from_dict({"pages": {"more.pdf#1": {"parts": [{**paper, "kind": "mst1", "subject": "c-lang"}]}},
                                         "subjects": {"bca/1": [{"id": "c-lang", "name": "C Programming", "aliases": []}]}})
                sa, sb = list_sources(self.src)[0], list_sources(other)[0]
                export.write(self.src, a, sa)
                self.drop_by_hand(name)
                export.write(other, b, sb)
                theirs = (self.sem1 / name).read_bytes()
                comment(name, change)  # B's entry, under a name A's record has
                comment(end, change)  # A's own
                plan, results = export.write(self.src, a, sa)
                self.assertTrue(results[0]["ok"], results[0]["check"])
                m = yaml.safe_load(manifest.read_text(encoding="utf-8"))
                self.assertEqual({f["file"]: [p["subject"] for p in f["pages"]] for f in m["files"]},
                                 {end: ["maths"], name: ["c-lang"], "bca-sem1_2024-25_mst1_2.pdf": ["maths"]})
                self.assertEqual((self.sem1 / name).read_bytes(), theirs)
                export.write(other, b, sb)
                self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))
        comment(end, lambda c: "")  # the comment gone: the record says whose it is
        manifest.write_text(manifest.read_text(encoding="utf-8").replace(f"{end}   #\n", f"{end}\n"), encoding="utf-8")
        self.assertEqual(export.freshness(self.src, a, sa)["stale"], {rel: NO_ID})
        export.write(self.src, a, sa)
        m = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        self.assertEqual(sorted(f["file"] for f in m["files"]), [end, name, "bca-sem1_2024-25_mst1_2.pdf"])
        self.assertEqual(export.freshness(self.src, a, sa), FRESH)

    def test_a_pdf_of_the_same_bytes_as_another_folders_is_never_taken_for_its_own(self):
        """Both folders file the same photo the same way, so they draw the same PDF bytes. Folder A skips its
        MST-1, and that Write stops once the PDF is removed: at saving its record, or at removing its End Sem
        (open in a viewer). Folder B then files the same page under the name now free. B's PDF passes for the
        one A wrote, but the entry carries B's id: A's next Write leaves B's entry and PDF alone."""
        paper = {"status": "use", "course": "bca", "semester": 1, "session": "2024-25", "subject": "maths"}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        name, end, rel = "bca-sem1_2024-25_mst1.pdf", "bca-sem1_2024-25_end.pdf", "data/raw/test-college/bca/sem1/manifest.yaml"

        def same_bytes(images, out):  # a PDF that does not say when it was drawn: the same pages give the same bytes
            images[0].save(out, save_all=True, append_images=images[1:], resolution=200.0, creationDate=time.gmtime(0), modDate=time.gmtime(0))

        for stop in ("record", "pdf"):
            with self.subTest(stop=stop), mock.patch.object(intake, "save_pdf", same_bytes):
                self.setUp()
                self.sem1_manifest()
                other = self.src.parent / "Second folder"
                other.mkdir()
                shutil.copy(self.src / "tests.pdf", other / "tests.pdf")
                a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "kind": "mst1"}]}, "tests.pdf#2": skip,
                                                   "tests.pdf#3": skip, "end/two papers.pdf#1": {"parts": [{**paper, "kind": "end"}]}}})
                b = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "kind": "mst1"}]}, "tests.pdf#2": skip, "tests.pdf#3": skip}})
                sa, sb = list_sources(self.src)[0], list_sources(other)[0]
                export.write(self.src, a, sa)
                mark = a.written[rel]["pdfs"][name]
                a.pages["tests.pdf#1"].parts[0] = Part(status="skip", reason="not a question paper")
                if stop == "pdf":
                    a.pages["end/two papers.pdf#1"].parts[0] = Part(status="skip", reason="not a question paper")
                with self.stop_after_the_manifest(stop, end), self.assertRaises(PermissionError):
                    export.write(self.src, a, sa)
                a = decisions.load(self.src)
                self.assertFalse((self.sem1 / name).exists())
                export.write(other, b, sb)
                self.assertTrue(export.same_pdf(self.sem1 / name, mark))  # B's PDF passes for A's by its mark
                theirs = (self.sem1 / name).read_bytes()
                for folder, desk, sources in [(self.src, a, sa), (other, b, sb)] * 2:
                    plan, results = export.write(folder, desk, sources)
                    self.assertTrue(results[0]["ok"], results[0]["check"])
                    self.assertTrue((self.sem1 / name).is_file())
                    self.assertEqual((self.sem1 / name).read_bytes(), theirs)
                    m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
                    self.assertEqual({f["file"]: f["exam"] for f in m["files"]}, {name: "mst1"} if stop == "pdf" else {end: "end", name: "mst1"})
                    self.assertEqual(sorted(p.name for p in self.sem1.glob("*.pdf")), [name] if stop == "pdf" else [end, name])
                    self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))
                self.assertEqual((a.written[rel]["files"], b.written[rel]["files"]), ([] if stop == "pdf" else [end], [name]))

    def test_a_pdf_of_its_own_replaced_by_hand_is_drawn_again(self):
        """A PDF the desk wrote, replaced by hand, is still the desk's: its entry carries the desk's id. The next
        Write draws it again under its name, also when the Write that made it stopped once the manifest listed it
        (at saving the record right after the manifest, or at the end), and never files the paper again under _2."""
        paper = {"status": "use", "course": "bca", "semester": 1, "session": "2024-25", "subject": "maths", "kind": "mst1"}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        name, rel = "bca-sem1_2024-25_mst1.pdf", "data/raw/test-college/bca/sem1/manifest.yaml"
        for stop in ("", "claim", "record"):
            with self.subTest(stop=stop):
                self.setUp()
                self.sem1_manifest()
                a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [paper]}, "tests.pdf#2": skip, "tests.pdf#3": skip, "end/two papers.pdf#1": skip}})
                sa = list_sources(self.src)[0]
                if stop:
                    with self.stop_after_the_manifest(stop), self.assertRaises(PermissionError):
                        export.write(self.src, a, sa)
                    a = decisions.load(self.src)
                    self.assertIn(name, a.written[rel]["claimed"])  # only planned, as far as the record knows
                else:
                    export.write(self.src, a, sa)
                pdf = self.sem1 / name
                pdf.write_bytes(pdf.read_bytes() + b"\n% made again by hand\n")
                self.assertFalse(export.freshness(self.src, a, sa)["fresh"])
                plan, results = export.write(self.src, a, sa)
                self.assertTrue(results[0]["ok"], results[0]["check"])
                self.assertNotIn(b"made again by hand", pdf.read_bytes())
                m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
                self.assertEqual([f["file"] for f in m["files"]], [name])
                self.assertEqual(sorted(p.name for p in self.sem1.glob("*.pdf")), [name])
                self.assertEqual(export.freshness(self.src, a, sa), FRESH)

    def test_two_folders_writing_one_manifest_leave_each_other_alone(self):
        """Two folders (two days of uploads, say), each with a held-back page and no-year papers for one
        semester: writing either never makes the other out of date, and no exam id moves."""
        self.two_folders(self.src.parent / "Second folder")

    def test_two_folders_of_one_name_leave_each_other_alone(self):
        self.two_folders(self.src.parent / "elsewhere" / self.src.name)

    def two_folders(self, other: Path) -> None:
        self.sem1_manifest()
        make_pdf(other / "more.pdf", 3)
        use = {"status": "use", "course": "bca", "semester": 1, "subject": "maths", "session": "undated"}

        def desk_for(src):
            return decisions.from_dict({"pages": {
                f"{src}#1": {"parts": [{**use, "kind": "end"}]},
                f"{src}#2": {"parts": [{**use, "kind": "mst1"}]},
                f"{src}#3": {"parts": [{"status": "held", "reason": "no subject", "course": "bca", "semester": 1, "note": "two\nlines"}]}}})

        desks = [(self.src, desk_for("tests.pdf"), list_sources(self.src)[0]), (other, desk_for("more.pdf"), list_sources(other)[0])]
        rounds = []
        for folder, desk, sources in desks * 3:
            plan, results = export.write(folder, desk, sources)
            self.assertEqual(plan.errors, [])
            self.assertTrue(results[0]["ok"], results[0]["check"])
            for f, d, s in desks:
                if d.written:
                    self.assertEqual(export.freshness(f, d, s), FRESH, f)
            rounds.append(yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8")))
        ids = [e["id"] for e in rounds[1]["exams"]]
        self.assertEqual(ids, ["mst1-undated", "end-undated", "mst1-undated-2", "end-undated-2"])
        self.assertTrue(all([e["id"] for e in m["exams"]] == ids for m in rounds[1:]))  # the same after every Write
        text = (self.sem1 / "manifest.yaml").read_text(encoding="utf-8")
        self.assertIn('Held back by the intake desk from "Senior folder"', text)
        self.assertIn(f'Held back by the intake desk from "{other.name}"', text)
        self.assertEqual(text.count("Held back by the intake desk"), 2)
        self.assertIn('"tests.pdf" page 3: no subject. two lines', text)  # a note of two lines stays one comment line
        self.assertIn('"more.pdf" page 3: no subject. two lines', text)

    def test_a_stopped_write_never_takes_the_note_of_a_folder_of_the_same_name(self):
        """Two folders called "Senior folder"; only the second holds a page back. The first one's Write stops
        and the desk is started again: its next Write leaves the other note alone."""
        self.sem1_manifest()
        other = self.src.parent / "elsewhere" / self.src.name
        make_pdf(other / "more.pdf", 2)
        use = {"status": "use", "course": "bca", "semester": 1, "subject": "maths", "session": "2024-25"}
        x = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**use, "kind": "mst1"}]},
                                           "tests.pdf#2": {"parts": [{"status": "skip", "reason": "not a question paper"}]},
                                           "tests.pdf#3": {"parts": [{"status": "skip", "reason": "not a question paper"}]},
                                           "end/two papers.pdf#1": {"parts": [{"status": "skip", "reason": "not a question paper"}]}}})
        y = decisions.from_dict({"pages": {"more.pdf#1": {"parts": [{**use, "kind": "end"}]},
                                           "more.pdf#2": {"parts": [{"status": "held", "reason": "no test number", "course": "bca", "semester": 1}]}}})
        sx, sy = list_sources(self.src)[0], list_sources(other)[0]
        export.write(self.src, x, sx)
        export.write(other, y, sy)
        with mock.patch.object(intake, "save_pdf", mock.Mock(side_effect=PermissionError("open in another program"))), self.assertRaises(PermissionError):
            export.write(self.src, x, sx)
        x = decisions.load(self.src)
        export.write(self.src, x, sx)
        text = (self.sem1 / "manifest.yaml").read_text(encoding="utf-8")
        self.assertEqual(text.count('Held back by the intake desk from "Senior folder"'), 1)
        self.assertIn('"more.pdf" page 2: no test number', text)
        self.assertEqual(export.freshness(other, y, sy), FRESH)
        self.assertEqual(export.freshness(self.src, x, sx), FRESH)

        # Now both hold a page back. The first one's Write gives its note new lines, then stops after the
        # manifest is written: its next Write still knows that note, so each folder keeps one note.
        x.pages["tests.pdf#3"].parts[0] = Part(status="held", reason="no year printed", course="bca", semester=1)
        export.write(self.src, x, sx)
        x.pages["tests.pdf#3"].parts[0].reason = "no year printed, ask the senior"
        real, calls = export.save, []

        def stop_at_the_end(*args):
            calls.append(1)
            if len(calls) == 4:  # the record of the whole Write
                raise PermissionError("desk-decisions.json is open in another program")
            return real(*args)

        with mock.patch.object(export, "save", stop_at_the_end), self.assertRaises(PermissionError):
            export.write(self.src, x, sx)
        x = decisions.load(self.src)
        export.write(self.src, x, sx)
        text = (self.sem1 / "manifest.yaml").read_text(encoding="utf-8")
        self.assertEqual(text.count('Held back by the intake desk from "Senior folder"'), 2)
        self.assertEqual(text.count("ask the senior"), 1)
        self.assertIn('"more.pdf" page 2: no test number', text)
        self.assertEqual((export.freshness(self.src, x, sx), export.freshness(other, y, sy)), (FRESH, FRESH))

        # The first one's page is filed after all: its Write takes its note away, then stops before its record
        # is saved. Its next Write leaves the other folder's note, the only one left with the name, alone.
        x.pages["tests.pdf#3"].parts[0] = Part(status="skip", reason="not a question paper")
        calls.clear()
        with mock.patch.object(export, "save", stop_at_the_end), self.assertRaises(PermissionError):
            export.write(self.src, x, sx)
        x = decisions.load(self.src)
        export.write(self.src, x, sx)
        text = (self.sem1 / "manifest.yaml").read_text(encoding="utf-8")
        self.assertEqual(text.count('Held back by the intake desk from "Senior folder"'), 1)
        self.assertIn('"more.pdf" page 2: no test number', text)
        self.assertEqual((export.freshness(self.src, x, sx), export.freshness(other, y, sy)), (FRESH, FRESH))

        # Held back again, and that note deleted by hand: the next Write adds it again and leaves the other alone.
        x.pages["tests.pdf#3"].parts[0] = Part(status="held", reason="no year printed", course="bca", semester=1)
        export.write(self.src, x, sx)
        lines = (self.sem1 / "manifest.yaml").read_text(encoding="utf-8").split("\n")
        i = next(k for k, s in enumerate(lines) if "no year printed" in s)
        del lines[i - 1:i + 1]  # its marker and its line
        (self.sem1 / "manifest.yaml").write_text("\n".join(lines), encoding="utf-8")
        export.write(self.src, x, sx)
        text = (self.sem1 / "manifest.yaml").read_text(encoding="utf-8")
        self.assertEqual(text.count('Held back by the intake desk from "Senior folder"'), 2)
        self.assertEqual(text.count("no year printed"), 1)
        self.assertIn('"more.pdf" page 2: no test number', text)
        self.assertEqual((export.freshness(self.src, x, sx), export.freshness(other, y, sy)), (FRESH, FRESH))

    def test_two_folders_of_one_name_and_the_same_note_keep_their_notes_after_a_stop(self):
        """Two folders called "Senior folder" (one upload fetched twice, say) hold back the same page, so their
        notes have the same lines. The first one gives its note new lines (and files its paper elsewhere), and
        that Write stops after the manifest is written. Its next Write changes its own note only."""
        paper = {"status": "use", "course": "bca", "semester": 1, "session": "2024-25", "subject": "maths"}
        held = {"parts": [{"status": "held", "reason": "no year", "course": "bca", "semester": 1}]}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        for stop in ("pdf", "claim", "record"):
            with self.subTest(stop=stop):
                self.setUp()
                self.sem1_manifest()
                other = self.src.parent / "elsewhere" / self.src.name
                make_pdf(other / "tests.pdf", 3)
                a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "kind": "mst1"}]}, "tests.pdf#2": skip,
                                                   "tests.pdf#3": held, "end/two papers.pdf#1": skip}})
                b = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "kind": "end"}]}, "tests.pdf#2": skip, "tests.pdf#3": held}})
                sa, sb = list_sources(self.src)[0], list_sources(other)[0]
                manifest = self.sem1 / "manifest.yaml"
                export.write(self.src, a, sa)
                export.write(other, b, sb)

                def notes():
                    return [x for x in manifest.read_text(encoding="utf-8").splitlines() if x.startswith('#   - "tests.pdf" page 3')]

                self.assertEqual(notes(), ['#   - "tests.pdf" page 3: no year'] * 2)
                a.pages["tests.pdf#1"].parts[0] = Part(status="skip", reason="not a question paper")
                a.pages["tests.pdf#3"].parts[0].note = "20 marks"
                with self.stop_after_the_manifest(stop, "bca-sem1_2024-25_mst1.pdf"), self.assertRaises(PermissionError):
                    export.write(self.src, a, sa)
                if stop != "pdf":  # the desk started again
                    a = decisions.load(self.src)
                self.assertEqual(notes(), ['#   - "tests.pdf" page 3: no year. 20 marks', '#   - "tests.pdf" page 3: no year'])
                plan, results = export.write(self.src, a, sa)
                self.assertTrue(results[0]["ok"], results[0]["check"])
                self.assertEqual(notes(), ['#   - "tests.pdf" page 3: no year. 20 marks', '#   - "tests.pdf" page 3: no year'])
                self.assertFalse((self.sem1 / "bca-sem1_2024-25_mst1.pdf").exists())
                self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))
                a.pages["tests.pdf#3"].parts[0] = Part(status="skip", reason="not a question paper")
                export.write(self.src, a, sa)
                self.assertEqual(notes(), ['#   - "tests.pdf" page 3: no year'])
                self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))

    def test_a_note_with_an_id_never_takes_a_note_of_the_same_name_from_before_ids(self):
        """Folder B (called "Senior folder" too) holds a page back with a note written before notes had ids.
        Folder A, whose note has an id, holds back a page with the same lines: neither a Write of A that
        stopped before its manifest, nor A's note deleted by hand, makes A take B's note."""
        self.sem1_manifest()
        other = self.src.parent / "elsewhere" / self.src.name
        make_pdf(other / "tests.pdf", 3)
        paper = {"status": "use", "course": "bca", "semester": 1, "session": "2024-25", "subject": "maths"}
        held = {"status": "held", "reason": "no year", "course": "bca", "semester": 1}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "kind": "mst1"}]}, "tests.pdf#2": skip,
                                           "tests.pdf#3": skip, "end/two papers.pdf#1": skip}})
        b = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "kind": "end"}]}, "tests.pdf#2": skip, "tests.pdf#3": {"parts": [held]}}})
        sa, sb = list_sources(self.src)[0], list_sources(other)[0]
        rel = "data/raw/test-college/bca/sem1/manifest.yaml"
        manifest = self.sem1 / "manifest.yaml"
        export.write(self.src, a, sa)
        export.write(other, b, sb)
        note = b.written[rel].pop("note")  # as a desk older than ids left it
        manifest.write_text(before_ids(manifest.read_text(encoding="utf-8"), note), encoding="utf-8")
        old = export.held_marker(self.src.name)

        def notes():
            lines = manifest.read_text(encoding="utf-8").splitlines()
            return [(x == old, lines[i + 1]) for i, x in enumerate(lines) if x.startswith(old[:-2])]

        b_note = (True, '#   - "tests.pdf" page 3: no year')
        a.pages["tests.pdf#3"].parts[0] = Part(**held)
        with mock.patch.object(intake, "save_pdf", mock.Mock(side_effect=PermissionError("open in another program"))), self.assertRaises(PermissionError):
            export.write(self.src, a, sa)
        self.assertEqual(notes(), [b_note])
        export.write(self.src, a, sa)
        self.assertEqual(notes(), [b_note, (False, '#   - "tests.pdf" page 3: no year')])
        self.assertEqual(export.freshness(self.src, a, sa), FRESH)

        lines = manifest.read_text(encoding="utf-8").split("\n")  # A's note deleted by hand
        i = next(k for k, x in enumerate(lines) if x.startswith(old[:-2]) and x != old)
        del lines[i:i + 2]
        manifest.write_text("\n".join(lines), encoding="utf-8")
        export.write(self.src, a, sa)
        self.assertEqual(notes(), [b_note, (False, '#   - "tests.pdf" page 3: no year')])

        export.write(other, b, sb)  # B's note gets its id, in place
        self.assertEqual(notes(), [(False, '#   - "tests.pdf" page 3: no year')] * 2)
        self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))

    def test_a_note_from_before_ids_a_stopped_write_removed_leaves_the_same_named_note_alone(self):
        """Two folders called "Senior folder" hold back the same page, their notes from before notes had ids.
        The first one's page is filed, and the Write that takes its note away stops after the manifest. Its
        next Write leaves the other folder's note, now the only one with those lines, alone."""
        paper = {"status": "use", "course": "bca", "semester": 1, "session": "2024-25", "subject": "maths"}
        held = {"parts": [{"status": "held", "reason": "no year", "course": "bca", "semester": 1}]}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        rel = "data/raw/test-college/bca/sem1/manifest.yaml"
        for stop in ("pdf", "record"):
            with self.subTest(stop=stop):
                self.setUp()
                self.sem1_manifest()
                other = self.src.parent / "elsewhere" / self.src.name
                make_pdf(other / "tests.pdf", 3)
                a = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "kind": "mst1"}]}, "tests.pdf#2": skip,
                                                   "tests.pdf#3": held, "end/two papers.pdf#1": skip}})
                b = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [{**paper, "kind": "end"}]}, "tests.pdf#2": skip, "tests.pdf#3": held}})
                sa, sb = list_sources(self.src)[0], list_sources(other)[0]
                manifest = self.sem1 / "manifest.yaml"
                export.write(self.src, a, sa)
                export.write(other, b, sb)
                text = manifest.read_text(encoding="utf-8")
                for d in (a, b):  # as a desk older than ids left them
                    text = before_ids(text, d.written[rel].pop("note"))
                manifest.write_text(text, encoding="utf-8")
                for d, folder in ((a, self.src), (b, other)):
                    decisions.save(folder, d)
                a.pages["tests.pdf#1"].parts[0] = Part(status="skip", reason="not a question paper")
                a.pages["tests.pdf#3"].parts[0] = Part(status="skip", reason="not a question paper")
                with self.stop_after_the_manifest(stop, "bca-sem1_2024-25_mst1.pdf"), self.assertRaises(PermissionError):
                    export.write(self.src, a, sa)
                if stop != "pdf":  # the desk started again
                    a = decisions.load(self.src)
                export.write(self.src, a, sa)
                self.assertEqual(manifest.read_text(encoding="utf-8").count('#   - "tests.pdf" page 3: no year'), 1)  # B's
                export.write(other, b, sb)
                text = manifest.read_text(encoding="utf-8")
                self.assertEqual((text.count('#   - "tests.pdf" page 3: no year'), text.count("; note ")), (1, 1))
                self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))

    def test_a_held_back_note_edited_by_hand_is_written_again(self):
        """The desk knows its note by its id, so it writes its own lines over a hand edit. A note from a desk
        older than ids is known by its lines only: edited by hand, it could be the note of another folder with
        the same name, so the desk leaves it as it is, adds its own again, and later removes only that one."""
        self.sem1_manifest()
        desk = self.desk()
        desk.pages["tests.pdf#3"].parts[0].semester = 1
        sources = list_sources(self.src)[0]
        rel = "data/raw/test-college/bca/sem1/manifest.yaml"
        manifest = self.sem1 / "manifest.yaml"
        self.write(desk)
        manifest.write_text(manifest.read_text(encoding="utf-8").replace("20 marks", "20 marks (checked)"), encoding="utf-8")
        self.assertEqual(export.freshness(self.src, desk, sources)["stale"], {rel: "the manifest is not what the pages say now"})
        self.write(desk)
        text = manifest.read_text(encoding="utf-8")
        self.assertEqual((text.count("Held back by the intake desk"), text.count("20 marks"), text.count("(checked)")), (1, 1, 0))
        self.assertEqual(export.freshness(self.src, desk, sources), FRESH)

        # The note as a desk older than ids left it: the next Write gives it its id, in place.
        note = desk.written[rel].pop("note")
        manifest.write_text(before_ids(manifest.read_text(encoding="utf-8"), note), encoding="utf-8")
        self.assertEqual(export.freshness(self.src, desk, sources)["stale"][rel], NO_ID)
        self.write(desk)
        text = manifest.read_text(encoding="utf-8")
        self.assertEqual((text.count("Held back by the intake desk"), text.count("; note "), text.count("20 marks")), (1, 1, 1))
        self.assertEqual(export.freshness(self.src, desk, sources), FRESH)

        # Such a note edited by hand is left as it is.
        note = desk.written[rel].pop("note")
        manifest.write_text(before_ids(manifest.read_text(encoding="utf-8"), note).replace("20 marks", "20 marks (checked)"), encoding="utf-8")
        self.write(desk)
        text = manifest.read_text(encoding="utf-8")
        self.assertEqual((text.count("Held back by the intake desk"), text.count("20 marks (checked)")), (2, 1))
        self.assertEqual(export.freshness(self.src, desk, sources), FRESH)
        desk.pages["tests.pdf#3"].parts[0] = Part(status="skip", reason="not a question paper")
        self.write(desk)
        text = manifest.read_text(encoding="utf-8")
        self.assertEqual((text.count("Held back by the intake desk"), text.count("20 marks")), (1, 1))
        self.assertIn("20 marks (checked)", text)
        self.assertEqual(export.freshness(self.src, desk, sources), FRESH)

    def test_a_paper_filed_by_hand_in_the_desks_no_year_exam_keeps_it(self):
        """The desk wrote a no-year maths End Sem; a paper of the same sitting is filed under it by hand. The
        desk's paper stays in that exam and a Write changes nothing."""
        self.sem1_manifest()
        old = {"status": "use", "course": "bca", "semester": 1, "kind": "end", "session": "undated", "subject": "maths"}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        desk = decisions.from_dict({"pages": {"tests.pdf#1": {"parts": [old]}, "tests.pdf#2": skip, "tests.pdf#3": skip, "end/two papers.pdf#1": skip}})
        sources = list_sources(self.src)[0]
        self.write(desk)
        manifest = self.sem1 / "manifest.yaml"
        make_pdf(self.sem1 / "physics-by-hand.pdf", 1)
        text = manifest.read_text(encoding="utf-8").replace("subjects:\n", "subjects:\n  - id: physics\n    name: Physics\n    aliases: []\n", 1)
        text += "\n  - file: physics-by-hand.pdf\n    exam: end-undated\n    pages:\n      - {page: 1, subject: physics}\n"
        manifest.write_text(text, encoding="utf-8")
        self.assertTrue(export.check(manifest)[0], export.check(manifest)[1])
        self.assertEqual(export.freshness(self.src, desk, sources), FRESH)
        plan, results = self.write(desk)
        self.assertEqual(manifest.read_text(encoding="utf-8"), text)
        self.assertEqual(export.summary(plan)["targets"][0]["exams"][0]["state"], "kept")

    def test_another_folder_never_moves_or_takes_away_what_this_one_uses(self):
        """Folder B's papers go in exams and a subject folder A added, and B's End Sem id comes after A's
        year. A's papers then change: B's exams, subject, ids and PDF names stay, and B is still written."""
        self.sem1_manifest()
        other = self.src.parent / "Second folder"
        make_pdf(other / "more.pdf", 2)
        paper = {"status": "use", "course": "bca", "semester": 1}
        skip = {"parts": [{"status": "skip", "reason": "not a question paper"}]}
        a = decisions.from_dict({"pages": {
            "tests.pdf#1": {"parts": [{**paper, "subject": "maths", "kind": "mst1", "session": "2024-25"}]},
            "tests.pdf#2": {"parts": [{**paper, "subject": "c-lang", "kind": "end", "session": "2024-25"}]},
            "tests.pdf#3": skip, "end/two papers.pdf#1": skip},
            "subjects": {"bca/1": [{"id": "c-lang", "name": "C Programming", "aliases": []}]}})
        b = decisions.from_dict({"pages": {
            "more.pdf#1": {"parts": [{**paper, "subject": "maths", "kind": "end", "session": "2023-24"}]},
            "more.pdf#2": {"parts": [{**paper, "subject": "c-lang", "kind": "mst1", "session": "2024-25"}]}}})
        sa, sb = list_sources(self.src)[0], list_sources(other)[0]
        manifest = lambda: yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))  # noqa: E731
        for folder, desk, sources in ((self.src, a, sa), (other, b, sb)):
            plan, results = export.write(folder, desk, sources)
            self.assertTrue(results[0]["ok"], results[0]["check"])
        b_files = [(f["file"], f["exam"]) for f in manifest()["files"] if f["file"] in b.written["data/raw/test-college/bca/sem1/manifest.yaml"]["files"]]
        self.assertEqual(b_files, [("bca-sem1_2024-25_mst1_2.pdf", "mst1"), ("bca-sem1_2023-24_end.pdf", "end-2023-24")])
        a.subjects["bca/1"][0]["name"] = "C Language"  # B's paper uses A's subject: A's new name is not written, and A says so
        warnings = " ".join(w["message"] for w in export.make_plan(self.src, a, sa).warnings)
        self.assertIn("subject c-lang is also used by a paper this folder did not write; kept it as the manifest has it, C Programming", warnings)
        a.subjects["bca/1"][0]["name"] = "C Programming"

        a.pages["tests.pdf#1"].parts[0].session = "2023-24"  # A's MST-1 was another year
        a.pages["tests.pdf#2"].parts[0] = Part(status="skip", reason="not a question paper")  # and A has no C paper now
        plan, results = export.write(self.src, a, sa)
        self.assertTrue(results[0]["ok"], results[0]["check"])  # B's C paper still has its subject and exam
        m = manifest()
        self.assertEqual({e["id"]: e["session"] for e in m["exams"]}, {"mst1": "2024-25", "end-2023-24": "2023-24", "mst1-2023-24": "2023-24"})
        self.assertIn("c-lang", [s["id"] for s in m["subjects"]])
        self.assertEqual(export.freshness(other, b, sb), FRESH)  # B need not write again
        self.assertEqual(export.freshness(self.src, a, sa), FRESH)
        export.write(other, b, sb)
        self.assertEqual(manifest(), m)

        # B's C paper turns out to be no question paper: A takes back the exam and subject it left alone.
        b.pages["more.pdf#2"].parts[0] = Part(status="skip", reason="not a question paper")
        export.write(other, b, sb)
        self.assertFalse(export.freshness(self.src, a, sa)["fresh"])
        plan, results = export.write(self.src, a, sa)
        self.assertTrue(results[0]["ok"], results[0]["check"])  # no exam or subject left with no paper
        m = manifest()
        self.assertEqual({e["id"] for e in m["exams"]}, {"end-2023-24", "mst1-2023-24"})
        self.assertNotIn("c-lang", [s["id"] for s in m["subjects"]])
        self.assertEqual((export.freshness(self.src, a, sa), export.freshness(other, b, sb)), (FRESH, FRESH))

    def test_a_pdf_the_desk_did_not_make_is_never_touched(self):
        self.sem1.mkdir(parents=True)
        make_pdf(self.sem1 / "bca-sem1_2024-25_mst1.pdf", 1)  # made by hand, before the desk
        by_hand = (self.sem1 / "bca-sem1_2024-25_mst1.pdf").read_bytes()
        (self.sem1 / "manifest.yaml").write_text(SEM5.replace("bca-sem1_2025-26_mst1", "bca-sem1_2024-25_mst1"), encoding="utf-8")
        plan, _ = self.write(self.desk())
        names = [f["file"] for t in plan.targets for f in t.files]
        self.assertIn("bca-sem1_2024-25_mst1_2.pdf", names)
        self.assertEqual((self.sem1 / "bca-sem1_2024-25_mst1.pdf").read_bytes(), by_hand)
        m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
        ids = [e["id"] for e in m["exams"]]
        self.assertEqual(ids[:2], ["mst1", "end-2024-25"])  # untouched; the 2024-25 papers join end-2024-25
        self.assertIn("mst1-2024-25", ids)
        warnings = " ".join(w["message"] for w in plan.warnings)
        self.assertIn("already has maths in end-2024-25", warnings)

    def test_papers_with_no_year_printed(self):
        """Two no-year End Sems of one subject are two sittings: two exams, two PDFs, no dates asked for."""
        make_pdf(self.src / "old.pdf", 3)
        self.sem1.mkdir(parents=True)
        (self.sem1 / "manifest.yaml").write_text(intake.template(CATALOG["courses"][0], 1).replace(
            "subjects:\n  - id: TODO-subject-id\n    name: TODO Subject Name\n    aliases: []",
            "subjects:\n  - id: maths\n    name: Mathematics\n    aliases: [Maths]"), encoding="utf-8")
        old = {"status": "use", "course": "bca", "semester": 1, "kind": "end", "session": "undated", "subject": "maths"}
        desk = self.desk()
        desk.pages["old.pdf#1"] = decisions.from_dict({"pages": {"x": {"parts": [old]}}}).pages["x"]
        desk.pages["old.pdf#2"] = decisions.from_dict({"pages": {"x": {"parts": [{"continues": True}]}}}).pages["x"]
        desk.pages["old.pdf#3"] = decisions.from_dict({"pages": {"x": {"parts": [old]}}}).pages["x"]
        plan, results = self.write(desk)
        self.assertEqual(plan.errors, [])
        m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
        exams = {e["id"]: (e["date"], e["session"]) for e in m["exams"]}
        self.assertEqual(exams["end-undated"], (None, None))
        self.assertEqual(exams["end-undated-2"], (None, None))
        files = {f["file"]: f for f in m["files"]}
        self.assertEqual(files["bca-sem1_undated_end.pdf"]["exam"], "end-undated")
        self.assertEqual([p["page"] for p in files["bca-sem1_undated_end.pdf"]["pages"]], [1, 2])  # the page it continues stays with it
        self.assertEqual(files["bca-sem1_undated-2_end.pdf"]["exam"], "end-undated-2")
        self.assertIn("End Sem no year printed (2)", [f["exam_name"] for t in export.summary(plan)["targets"] for f in t["files"]])
        self.assertTrue(results[0]["ok"], results[0]["check"])

    def test_a_paper_with_no_date_printed_goes_in_with_its_test_and_year(self):
        intake.find_course("bca", 1)
        self.sem1.mkdir(parents=True)
        (self.sem1 / "manifest.yaml").write_text(intake.template(CATALOG["courses"][0], 1).replace(
            "subjects:\n  - id: TODO-subject-id\n    name: TODO Subject Name\n    aliases: []",
            "subjects:\n  - id: maths\n    name: Mathematics\n    aliases: [Maths]"), encoding="utf-8")
        desk = self.desk()
        del desk.exam_dates["bca/1/2024-25/end"]  # no paper of that End Sem prints a date
        plan, results = self.write(desk)
        self.assertEqual(plan.errors, [])
        m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
        exams = {e["id"]: (e["date"], e["session"]) for e in m["exams"]}
        self.assertEqual(exams["end"], (None, "2024-25"))
        self.assertEqual(exams["mst1"], ("2024-09", "2024-25"))
        self.assertIn("# no date printed", (self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
        self.assertTrue(results[0]["ok"], results[0]["check"])
        plan, results = self.write(desk)  # written again: the exam is kept as it is
        self.assertEqual(plan.errors, [])
        m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
        self.assertEqual({e["id"]: (e["date"], e["session"]) for e in m["exams"]}["end"], (None, "2024-25"))

    def test_an_exam_the_manifest_has_with_no_date_keeps_it(self):
        """A hand-written exam with no date: the desk's papers of that test and year join it, and the desk never dates it."""
        self.sem1.mkdir(parents=True)
        make_pdf(self.sem1 / "bca-sem1_2025-26_mst1.pdf", 1)
        make_pdf(self.sem1 / "bca-sem1_2024-25_end.pdf", 1)
        no_date = '{id: end-2024-25, name: End Sem, date: null, session: "2024-25"}'
        (self.sem1 / "manifest.yaml").write_text(SEM5.replace('{id: end-2024-25, name: End Sem, date: "2024-12", session: "2024-25"}', no_date), encoding="utf-8")
        plan, results = self.write(self.desk())  # the desk says 2024-12 for that End Sem
        self.assertEqual(plan.errors, [])
        warnings = [w["message"] for w in plan.warnings]
        self.assertTrue(any("exam end-2024-25 is already in the manifest with no date; kept it (the desk says 2024-12)" in w for w in warnings), warnings)
        self.assertIn({"id": "end-2024-25", "name": "End Sem", "date": None, "session": "2024-25"}, [e for t in plan.targets for e in t.kept_exams])
        text = (self.sem1 / "manifest.yaml").read_text(encoding="utf-8")
        self.assertIn(no_date, text)
        m = yaml.safe_load(text)
        self.assertEqual([e["id"] for e in m["exams"]].count("end-2024-25"), 1)  # not a second End Sem 2024-25
        self.assertIn("end-2024-25", [f["exam"] for f in m["files"] if f["file"] != "bca-sem1_2024-25_end.pdf"])
        # The date is fine; the one problem is the second Mathematics End Sem 2024-25 (the manifest's own and
        # the desk's), which the plan warns about and the check refuses: the pipeline could keep only one.
        self.assertFalse(results[0]["ok"])
        self.assertIn("1 problem(s)", results[0]["check"])
        self.assertIn("maths has two papers in exam end-2024-25", results[0]["check"])

    def test_a_date_outside_its_session_is_refused(self):
        desk = self.desk()
        for date, why in (("2026", "2026 is not a year of session 2024-25"), ("2024-13", "should look like"), ("2024-06", "falls in session 2023-24")):
            desk.exam_dates["bca/1/2024-25/end"] = date
            with self.subTest(date=date):
                plan, results = self.write(desk)
                self.assertEqual(results, [])
                self.assertTrue(any(why in e["message"] for e in plan.errors), plan.errors)
        self.assertFalse(self.sem1.exists())

    def test_nothing_is_written_while_a_page_is_unfinished(self):
        desk = self.desk()
        desk.pages["tests.pdf#1"].parts[0].subject = ""
        desk.exam_dates["bca/1/2024-25/end"] = "2023-12"
        plan, results = self.write(desk)
        self.assertEqual(results, [])
        messages = [e["message"] for e in plan.errors]
        self.assertTrue(any("needs subject" in x for x in messages), messages)
        self.assertTrue(any("falls in session 2023-24" in x for x in messages), messages)
        self.assertFalse(self.sem1.exists())


SECTION_A = SEM5.replace("    exam: end-2024-25\n    pages:\n      - {page: 1, subject: maths}",
                         "    exam: end-2024-25\n    pages:\n      - {page: 1, subject: maths, class_section: A}")


class ClassSections(unittest.TestCase):
    """A sitting with a paper per class section ("I Semester (Section-B)"): one exam, a class_section on each paper."""

    setUp, write = Write.setUp, Write.write  # Write's temporary repo, without running Write's own tests again

    def manifest(self, text: str = ""):
        self.sem1.mkdir(parents=True)
        (self.sem1 / "manifest.yaml").write_text(text or intake.template(CATALOG["courses"][0], 1).replace(
            "subjects:\n  - id: TODO-subject-id\n    name: TODO Subject Name\n    aliases: []",
            "subjects:\n  - id: maths\n    name: Mathematics\n    aliases: [Maths]"), encoding="utf-8")

    def desk(self, *sections: str, session: str = "2024-25") -> Desk:
        """One Mathematics End Sem paper per section given ("" for none), each on its own page of sections.pdf."""
        make_pdf(self.src / "sections.pdf", len(sections))
        use = {"status": "use", "course": "bca", "semester": 1, "subject": "maths", "kind": "end", "session": session}
        return decisions.from_dict({"pages": {f"sections.pdf#{n}": {"parts": [{**use, "class_section": s}]} for n, s in enumerate(sections, start=1)}})

    def plan(self, desk: Desk) -> export.Plan:
        return export.make_plan(self.src, desk, list_sources(self.src)[0])

    def test_section_a_and_b_papers_go_in_one_exam_and_pass_the_check(self):
        from pipeline.manifest import load_manifest, papers

        self.manifest()
        desk = self.desk("A", "B", "")
        desk.pages["sections.pdf#3"] = Page(parts=[Part(continues=True)])  # the Section B paper's second page
        plan, results = self.write(desk)
        self.assertEqual(plan.errors, [])
        self.assertTrue(results[0]["ok"], results[0]["check"])
        text = (self.sem1 / "manifest.yaml").read_text(encoding="utf-8")
        self.assertIn("{page: 2, subject: maths, class_section: B, rotation: 0}", text)
        [f] = yaml.safe_load(text)["files"]
        self.assertEqual((f["file"], f["exam"]), ("bca-sem1_2024-25_end.pdf", "end"))
        self.assertEqual(f["pages"], [{"page": 1, "subject": "maths", "class_section": "A", "rotation": 0},
                                      {"page": 2, "subject": "maths", "class_section": "B", "rotation": 0},
                                      {"page": 3, "subject": "maths", "continues_previous": True, "rotation": 0}])  # the letter only on a paper's first page
        m = load_manifest(self.sem1 / "manifest.yaml")
        self.assertEqual([(p.class_section, len(p.pages)) for p in papers(m)], [("A", 1), ("B", 2)])
        pages = export.summary(plan)["targets"][0]["files"][0]["pages"]
        self.assertEqual([(p["page"], p["class_section"], p["continues"]) for p in pages], [(1, "A", False), (2, "B", False), (3, "B", True)])

    def test_two_papers_of_one_subject_sitting_and_section_stop_the_write(self):
        self.manifest()
        before = (self.sem1 / "manifest.yaml").read_text(encoding="utf-8")
        for sections, says in ((("B", "B"), "maths has two Section B papers in exam end"),
                               (("", ""), "maths has two papers in exam end"),  # as before, only now before anything is written
                               (("", "B"), "maths has a paper with no class_section and a Section B paper in exam end"),
                               (("A", "B", "A"), "maths has two Section A papers in exam end")):
            with self.subTest(sections=sections):
                plan, results = self.write(self.desk(*sections))
                self.assertEqual(results, [])
                [error] = plan.errors  # only its start (the pages, named as on the desk) and the desk's own last words: the pipeline's advice between may change
                self.assertTrue(error["message"].startswith(f'{says} ("sections.pdf" page 1, and "sections.pdf" page {len(sections)}): '), error["message"])
                self.assertTrue(error["message"].endswith(". On the desk: tick Continues, set each paper's Section, or Skip one"), error["message"])
                self.assertEqual(error["piece"], f"sections.pdf#{len(sections)}:0")  # Show goes to the paper that clashes
                self.assertEqual(list(self.sem1.glob("*.pdf")), [])
                self.assertEqual((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"), before)

    def test_the_clash_names_the_first_page_of_a_paper(self):
        self.manifest()
        desk = self.desk("B", "", "B")
        desk.pages["sections.pdf#2"] = Page(parts=[Part(continues=True)])
        [error] = self.plan(desk).errors
        self.assertTrue(error["message"].startswith('maths has two Section B papers in exam end ("sections.pdf" page 1, "sections.pdf" page 2, and "sections.pdf" page 3): '),
                        error["message"])
        desk = self.desk("B", "B", "")
        desk.pages["sections.pdf#3"] = Page(parts=[Part(continues=True)])
        [error] = self.plan(desk).errors
        self.assertEqual(error["piece"], "sections.pdf#2:0")  # the second paper, by its first page

    def test_papers_with_no_year_never_pair_by_section(self):
        """Every no-year paper opens the next no-year sitting, whatever its section: nothing printed shows two
        of them are one sitting. The Section A and B papers go in end-undated and end-undated-2."""
        self.manifest()
        plan, results = self.write(self.desk("A", "B", session="undated"))
        self.assertEqual(plan.errors, [])
        self.assertTrue(results[0]["ok"], results[0]["check"])
        m = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))
        self.assertEqual({f["exam"]: [(p["page"], p.get("class_section")) for p in f["pages"]] for f in m["files"]},
                         {"end-undated": [(1, "A")], "end-undated-2": [(1, "B")]})
        self.assertEqual({e["id"]: (e["date"], e["session"]) for e in m["exams"]}, {"end-undated": (None, None), "end-undated-2": (None, None)})

    def test_a_paper_the_manifest_has_warns_only_when_the_sections_clash(self):
        self.manifest(SECTION_A)  # a Mathematics End Sem 2024-25 Section A paper, written by hand
        make_pdf(self.sem1 / "bca-sem1_2025-26_mst1.pdf", 1)
        make_pdf(self.sem1 / "bca-sem1_2024-25_end.pdf", 1)
        rel = "data/raw/test-college/bca/sem1/manifest.yaml"
        for section, warning in (("A", f"{rel} already has maths Section A in end-2024-25 (bca-sem1_2024-25_end.pdf p1): is this a duplicate?"),
                                 ("", f"{rel} already has maths Section A in end-2024-25 (bca-sem1_2024-25_end.pdf p1): set this paper's Section, or is this a duplicate?"),
                                 ("B", None)):
            plan = self.plan(self.desk(section))
            self.assertEqual([w["message"] for w in plan.warnings if "already has" in w["message"]], [warning] if warning else [], section)
            self.assertEqual(plan.errors, [])  # a paper the desk did not write: a warning only, intake check says the rest
        plan, results = self.write(self.desk("B"))
        self.assertTrue(results[0]["ok"], results[0]["check"])
        self.assertIn("end-2024-25", [f["exam"] for f in yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))["files"]
                                      if f["file"] == "bca-sem1_2024-25_end_2.pdf"])


class SkippedCopies(unittest.TestCase):
    """A paper photographed twice: skipping the copy's first page takes its next pages with it."""

    setUp, write = Write.setUp, Write.write
    manifest, plan = ClassSections.manifest, ClassSections.plan

    @staticmethod
    def warnings(plan: export.Plan) -> list[str]:  # Write's own sample pages are left undecided here
        return [w["message"] for w in plan.warnings if "not decided yet" not in w["message"]]

    BLANK = {"course": "", "semester": None, "subject": "", "kind": "", "session": ""}

    def desk(self, copy: dict, more: int = 1) -> Desk:
        """copies.pdf: a Mathematics End Sem paper (page 1), `copy` on page 2, then `more` pages that continue."""
        make_pdf(self.src / "copies.pdf", 2 + more)
        use = {"status": "use", "course": "bca", "semester": 1, "subject": "maths", "kind": "end", "session": "2024-25"}
        return decisions.from_dict({"pages": {"copies.pdf#1": {"parts": [use]}, "copies.pdf#2": {"parts": [{**use, **copy}]},
                                              **{f"copies.pdf#{n}": {"parts": [{"continues": True}]} for n in range(3, 3 + more)}},
                                    "subjects": {"bca/1": [{"id": "c-lang", "name": "C Programming", "aliases": []}]}})

    def pages(self, plan: export.Plan) -> list[str]:
        return [p["piece"].key for f in plan.targets[0].files for p in f["pages"]]

    def test_the_next_pages_of_a_skipped_copy_are_not_written_into_the_paper_before_it(self):
        self.manifest()
        plan, results = self.write(self.desk({"status": "skip", "reason": "duplicate", "subject": "c-lang"}, more=2))
        self.assertEqual(plan.errors, [])
        self.assertTrue(results[0]["ok"], results[0]["check"])
        [f] = yaml.safe_load((self.sem1 / "manifest.yaml").read_text(encoding="utf-8"))["files"]
        self.assertEqual(f["pages"], [{"page": 1, "subject": "maths", "rotation": 0}])  # before: pages 3 and 4 went in as its pages 2 and 3
        # said once for the copy, at its first page that continues it, in case page 2 is only a second photo of page 1
        self.assertEqual(self.warnings(plan), [
            'is skipped, and so is any page that continues it: it continues "copies.pdf" page 2, which is skipped (duplicate). '
            'If "copies.pdf" page 2 is only another photo of a page of the paper before it (not the first page of another copy), '
            'give it the reason "second photo": then this page goes on with that paper. If this page starts a paper of its own, '
            "untick Continues here"])
        self.assertEqual([w["piece"] for w in plan.warnings if w["message"] in self.warnings(plan)], ["copies.pdf#3:0"])

    def test_a_second_photo_or_a_page_of_no_paper_is_passed_over(self):
        self.manifest()
        for skip in ({"status": "skip", "reason": "second photo"}, {"status": "skip", "reason": "second photo", **self.BLANK},
                     {"status": "skip", "reason": "second photo", "kind": "mst1"}, {"status": "skip", "reason": "answer sheet", **self.BLANK}):
            plan = self.plan(self.desk(skip, more=2))
            self.assertEqual((plan.errors, self.warnings(plan), self.pages(plan)), ([], [], ["copies.pdf#1", "copies.pdf#3", "copies.pdf#4"]), skip)

    def test_the_warning_says_how_to_keep_the_next_page(self):
        self.manifest()
        plan = self.plan(self.desk({"status": "skip", "reason": "duplicate", **self.BLANK}))
        self.assertEqual((self.pages(plan), len(self.warnings(plan))), (["copies.pdf#1"], 1))
        plan = self.plan(self.desk({"status": "skip", "reason": "second photo", **self.BLANK}))  # done as it says
        self.assertEqual((self.pages(plan), self.warnings(plan)), (["copies.pdf#1", "copies.pdf#3"], []))

    def test_the_first_page_filled_in_later_keeps_its_next_page(self):
        """Held back for its year, then the year filled in: the page after the second photo stays with the paper."""
        self.manifest()
        desk = self.desk({"status": "skip", "reason": "second photo"})
        desk.pages["copies.pdf#1"].parts[0] = Part(status="held", reason="no year", course="bca", semester=1, subject="maths", kind="end")
        plan = self.plan(desk)
        self.assertEqual((self.pages(plan), len(plan.targets[0].held)), ([], 2))
        desk.pages["copies.pdf#1"].parts[0] = Part(status="use", course="bca", semester=1, subject="maths", kind="end", session="2024-25")
        plan = self.plan(desk)
        self.assertEqual((plan.errors, self.warnings(plan), self.pages(plan)), ([], [], ["copies.pdf#1", "copies.pdf#3"]))

    def test_a_page_that_continues_nothing(self):
        self.manifest()
        desk = self.desk({})
        desk.pages["copies.pdf#1"] = Page(parts=[Part(status="skip", reason="not a question paper")])
        desk.pages["copies.pdf#2"] = Page(parts=[Part(continues=True)])
        plan = self.plan(desk)
        self.assertEqual([e["message"] for e in plan.errors], ["continues the previous page, but there is no page of a paper before it"])


class Server(Write):
    """The desk page's API, on a real local server."""

    def setUp(self):
        super().setUp()
        import http.client
        import threading
        from http.server import ThreadingHTTPServer

        from pipeline.desk import server

        self.app = server.App()
        self.app.open(self.src)
        self.wait(lambda: self.app.dupes_ready)  # the picture matches run in the background, in the temporary repo
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.app, 0))
        port = self.httpd.server_address[1]
        self.httpd.RequestHandlerClass = server.make_handler(self.app, port)
        self.serving = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.serving.start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.addCleanup(self.settle)
        self.conn = lambda: http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        self.host = f"127.0.0.1:{port}"

    def settle(self):
        """Reading pages, asking the model and the background pictures save into the temporary folders, so they
        end before those are removed (a read a test leaves running would race the clean-up). A thread's default
        name ends with its target's name; the reader starts the questions to the model before its last thread ends."""
        import threading
        import time

        mine = ("(_work)", "(judge_all)", "(background)")
        for _ in range(1000):
            if not any(t.is_alive() and t.name.endswith(mine) for t in threading.enumerate()):
                return
            time.sleep(0.02)
        self.fail("the desk's background work did not end")

    def wait(self, done):
        import time

        for _ in range(250):
            if done():
                return
            time.sleep(0.02)
        self.fail("timed out")

    def request(self, method, path, body=None, raw=None, **headers):
        """`body`: sent as JSON. `raw`: bytes sent as they are (a dropped file)."""
        c = self.conn()
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        kind = "application/octet-stream" if raw is not None else "application/json"
        c.request(method, path, body=data, headers={"Host": self.host, **({"Content-Type": kind} if data is not None else {}), **headers})
        r = c.getresponse()
        return r.status, r.read()

    def drop(self, name, data, folder=""):
        from urllib.parse import urlencode

        status, body = self.request("POST", "/api/upload?" + urlencode({"name": name, **({"folder": folder} if folder else {})}), raw=data)
        return status, json.loads(body)

    def test_saving_keeps_what_the_desk_wrote_and_reopening_restores_it(self):
        self.app.desk.written = {"data/raw/x/manifest.yaml": {"files": ["f.pdf"], "exams": [], "subjects": []}}
        state = {"pages": {"tests.pdf#1": {"rotation": 270, "parts": [{"status": "skip", "reason": "duplicate"}]}}, "written": {}}
        status, _ = self.request("PUT", "/api/state", state)
        self.assertEqual(status, 200)
        again = decisions.load(self.src)
        self.assertEqual(again.pages["tests.pdf#1"].rotation, 270)
        self.assertEqual(again.written, {"data/raw/x/manifest.yaml": {"files": ["f.pdf"], "exams": [], "subjects": []}})
        status, body = self.request("GET", "/api/folder")
        info = json.loads(body)
        self.assertEqual(info["state"]["pages"]["tests.pdf#1"]["parts"][0]["reason"], "duplicate")
        self.assertNotIn("written", info["state"])
        self.assertEqual([(s["id"], s["pages"]) for s in info["sources"]], [("end/two papers.pdf", 1), ("tests.pdf", 3)])
        status, _ = self.request("PUT", "/api/state", {"pages": {"tests.pdf#1": {"rotation": 45}}})
        self.assertEqual(status, 400)
        self.assertEqual(decisions.load(self.src).pages["tests.pdf#1"].rotation, 270)  # a bad state is not saved

    def test_the_desk_says_when_the_manifests_are_older_than_the_decisions(self):
        """Opening a folder, or a Write, says whether the manifests on disk are what a Write would leave now."""
        self.sem1_manifest()
        sem1 = "data/raw/test-college/bca/sem1/manifest.yaml"
        state = decisions.to_dict(self.desk())
        self.assertEqual(self.request("PUT", "/api/state", state)[0], 200)
        info = json.loads(self.request("GET", "/api/folder")[1])
        self.assertEqual((info["written"], info["written_fresh"], info["stale"].get(sem1)), ([], False, "not written yet"))
        status, body = self.request("POST", "/api/write", {})
        self.assertEqual(status, 200)
        r = json.loads(body)
        self.assertEqual((r["written_fresh"], r["stale"]), (True, {}))
        self.assertIn(sem1, r["written"])
        self.app.open(self.src)  # opened again, nothing changed: Write is done
        self.wait(lambda: self.app.dupes_ready)
        info = json.loads(self.request("GET", "/api/folder")[1])
        self.assertEqual((info["written_fresh"], info["stale"]), (True, {}))
        # A change since (say, saved while the desk was closed), then the folder opened again: write again.
        state["pages"]["end/two papers.pdf#1"]["parts"][0]["class_section"] = "B"
        self.assertEqual(self.request("PUT", "/api/state", state)[0], 200)
        self.app.open(self.src)
        self.wait(lambda: self.app.dupes_ready)
        info = json.loads(self.request("GET", "/api/folder")[1])
        self.assertEqual((info["written_fresh"], info["stale"], info["blocked"]), (False, {sem1: "the manifest is not what the pages say now"}, ""))
        self.assertIn(sem1, info["written"])
        # Asked again before a run: written again, then a PDF changed on disk; then a page that cannot be written.
        self.assertEqual(self.request("POST", "/api/write", {})[0], 200)
        self.assertEqual(json.loads(self.request("GET", "/api/written")[1])["written_fresh"], True)
        pdf = self.sem1 / "bca-sem1_2024-25_end.pdf"
        pdf.write_bytes(pdf.read_bytes() + b"\n% saved again by a PDF viewer\n")
        r = json.loads(self.request("GET", "/api/written")[1])
        self.assertEqual((r["written_fresh"], r["stale"]), (False, {sem1: OTHER_PDF.format("bca-sem1_2024-25_end.pdf")}))
        state["pages"]["tests.pdf#3"]["parts"][0] = {"status": "use", "course": "bca", "semester": 1, "kind": "mst1", "session": "2024-25"}
        self.assertEqual(self.request("PUT", "/api/state", state)[0], 200)
        r = json.loads(self.request("GET", "/api/written")[1])
        self.assertEqual(r["blocked"], "Your decisions have 1 problem to fix before they can be written (Write… lists it).")

    def test_pictures(self):
        thumb = "/api/thumb?src=tests.pdf&page=1&rot=90&split=h&at=0.5&part=1&prot=0&boxes=0.1,0.1,0.5,0.2&w=100"
        status, body = self.request("GET", thumb)
        self.assertEqual(status, 200)
        self.assertEqual(Image.open(io.BytesIO(body)).format, "JPEG")
        self.assertEqual(self.request("GET", "/api/image?src=../secret.pdf&page=1")[0], 400)
        self.assertEqual(self.request("GET", "/api/thumb?src=../secret.pdf&page=1")[0], 400)

    def test_small_pictures_are_kept_so_a_folder_opened_again_renders_nothing(self):
        from pipeline.desk import server

        thumb = "/api/thumb?src=tests.pdf&page=2&w=240"
        first = self.request("GET", thumb)[1]
        self.wait(lambda: len(list((self.root / server.THUMBS).glob("*.jpg"))) == 4)  # every page of the folder, made in the background
        self.app.open(self.src)  # opened again: nothing is rendered, the pictures come from data/work/desk/thumbs/
        self.wait(lambda: self.app.dupes_ready)
        with mock.patch.object(server, "load_page", side_effect=AssertionError("rendered again")), \
                mock.patch.object(server, "load_pages", side_effect=AssertionError("rendered again")):
            self.assertEqual(self.request("GET", thumb), (200, first))
            self.app.warm(self.app.gen)
        # The file changed (another size or time): its old pictures are not used.
        before = server.App.small_file(self.src, "tests.pdf", 2)
        make_pdf(self.src / "tests.pdf", 3, landscape=True)
        self.assertNotEqual(server.App.small_file(self.src, "tests.pdf", 2), before)
        # Pictures not made for a month go when the desk starts.
        import os
        import time

        old = time.time() - 40 * 86400
        os.utime(before, (old, old))
        server.prune_thumbs()
        self.assertFalse(before.exists())
        self.assertEqual(len(list((self.root / server.THUMBS).glob("*.jpg"))), 3)

    def test_a_run_shows_the_reports_unsure_list(self):
        import sys
        import time

        from pipeline.desk import server

        run_dir = self.root / "runs" / "20261031-000000"
        run_dir.mkdir(parents=True)
        unsure = [{"page_ref": "x.pdf#p2", "step": "validate", "error": "text too short", "raw": "Q3"}]
        (run_dir / "report.json").write_text(json.dumps({"unsure": unsure, "papers": [{"questions": 7}], "dropped": [], "disagreements": [{}]}), encoding="utf-8")
        # A stand-in for build_pack: prints like it, calls no model.
        r = server.Run("data/raw/x/manifest.yaml", cmd=[sys.executable, "-c", "print('model: m | papers: 1'); print('report: runs/20261031-000000/report.md')"])
        for _ in range(100):
            if r.code is not None:
                break
            time.sleep(0.05)
        self.assertEqual(r.code, 0)
        self.assertIn("model: m | papers: 1", r.lines)
        rep = r.report()
        self.assertEqual((rep["unsure"], rep["questions"], rep["disagreements"]), (unsure, 7, 1))

    def test_stop_ends_a_run_and_says_so(self):
        import sys
        import time

        from pipeline.desk import server

        # A stand-in for a long build_pack: prints a line, then would wait a minute.
        r = server.Run("data/raw/x/manifest.yaml", cmd=[sys.executable, "-c", "import time; print('model: m', flush=True); time.sleep(60)"])
        for _ in range(200):
            if r.lines[1:]:
                break
            time.sleep(0.05)
        self.assertEqual(r.lines[1:], ["model: m"])
        status, body = self.request("POST", "/api/run/stop", {})
        self.assertEqual((status, json.loads(body)), (200, {"stopping": False}))  # this desk has no run of its own
        r.stop()
        for _ in range(200):
            if r.code is not None:
                break
            time.sleep(0.05)
        self.assertNotEqual(r.code, None)  # ended long before its minute
        self.assertNotEqual(r.code, 0)
        self.assertTrue(r.stopped)
        self.assertTrue(r.lines[-1].startswith("Stopped. The answers received so far are cached"))
        r.stop()  # a second Stop, or closing the desk afterwards, does nothing
        self.assertIsNone(r.report())

    def test_the_page_can_stop_its_run(self):
        import sys
        import time

        from pipeline.desk import server

        manifest = self.root / "data" / "raw" / "x" / "manifest.yaml"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text("schema_version: '1.0'\n", encoding="utf-8")
        slow = [sys.executable, "-c", "import time; print('model: m', flush=True); time.sleep(60)"]
        real = server.Run
        run = mock.patch.object(server, "Run", lambda rel, **kw: real(rel, cmd=slow, **kw))  # never the real build_pack
        run.start()
        self.addCleanup(run.stop)
        self.addCleanup(lambda: self.app.run and self.app.run.stop())
        status, body = self.request("POST", "/api/run", {"manifest": "data/raw/x/manifest.yaml"})
        self.assertEqual(status, 200, body)
        self.wait(lambda: self.app.run.lines[1:])
        status, body = self.request("POST", "/api/run/stop", {})
        self.assertEqual((status, json.loads(body)), (200, {"stopping": True}))
        for _ in range(200):
            r = json.loads(self.request("GET", "/api/run")[1])
            if r["done"]:
                break
            time.sleep(0.05)
        self.assertEqual((r["done"], r["stopped"], r["report"]), (True, True, None))
        self.assertNotEqual(r["code"], 0)
        self.assertTrue(r["lines"][-1].startswith("Stopped."))
        status, body = self.request("POST", "/api/run", {"manifest": "data/raw/x/manifest.yaml"})  # free to run again
        self.assertEqual(status, 200, body)

    def test_runs_wait_their_turn(self):
        """Run pressed during a run queues that manifest: one run at a time, the next starting when one ends."""
        import sys

        from pipeline.desk import server

        flag = self.root / "a may end"
        cmds = {  # stand-ins for build_pack; never the real one
            "data/raw/a/manifest.yaml": [sys.executable, "-c", f"import pathlib, time; print('run a', flush=True)\nfor _ in range(1500):\n    time.sleep(0.02)\n    if pathlib.Path(r'{flag}').exists(): break\nprint('a ends')"],
            "data/raw/b/manifest.yaml": [sys.executable, "-c", "import sys; print('run b'); sys.exit(3)"],  # fails: the next still runs
            "data/raw/c/manifest.yaml": [sys.executable, "-c", "import time; print('run c', flush=True); time.sleep(60)"],
        }
        for rel in cmds:
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text("schema_version: '1.0'\n", encoding="utf-8")
        real = server.Run
        run = mock.patch.object(server, "Run", lambda rel, **kw: real(rel, cmd=cmds[rel], **kw))
        run.start()
        self.addCleanup(run.stop)
        self.addCleanup(lambda: self.app.stop_run())
        post = lambda rel: self.request("POST", "/api/run", {"manifest": rel})  # noqa: E731
        a, b, c = cmds
        self.assertEqual(json.loads(post(a)[1]), {"started": a, "queue": []})
        self.wait(lambda: self.app.run.lines[1:])
        self.assertEqual(json.loads(post(b)[1]), {"queued": b, "queue": [b]})
        for again in (a, b):
            status, body = post(again)
            self.assertNotEqual(status, 200)
            self.assertIn("already", json.loads(body)["error"])
        self.assertEqual(json.loads(post(c)[1])["queue"], [b, c])
        first = json.loads(self.request("GET", "/api/run")[1])
        self.assertEqual((first["manifest"], first["done"], first["ended"], first["queue"], first["ran"]), (a, False, False, [b, c], []))

        flag.write_text("", encoding="utf-8")  # a ends; b runs and fails; c starts
        self.wait(lambda: self.app.run.manifest == c and self.app.run.lines[1:])
        with self.app.lock:  # held by a Write for up to a minute: the log and Stop do not wait for it
            r = json.loads(self.request("GET", f"/api/run?id={first['id']}&from={first['next']}")[1])
        self.assertNotEqual(r["id"], first["id"])
        self.assertEqual((r["manifest"], r["next"], r["done"], r["queue"]), (c, len(self.app.run.lines), False, []))
        # nothing lost at the hand-overs: the end of a's log, then b's (which ended before the page asked), then c's
        self.assertEqual([x for x in r["lines"] if not x.startswith("$ ")],
                         ["a ends", f"── next in the queue: {b} ──", "run b", f"── next in the queue: {c} ──", "run c"])
        self.assertEqual([(x["manifest"], x["code"], x["stopped"]) for x in r["ran"]], [(a, 0, False), (b, 3, False)])
        self.assertEqual(json.loads(self.request("GET", f"/api/run?id={r['id']}&from={r['next']}")[1])["lines"], [])
        unknown = json.loads(self.request("GET", "/api/run?id=0&from=5")[1])  # a reload, or a run of an earlier queue
        self.assertEqual(unknown["lines"][1:], ["run c"])
        self.assertTrue(self.app.busy())

        post(a)  # waits behind c
        self.assertEqual(self.app.queue, [a])
        with self.app.lock:
            status, body = self.request("POST", "/api/run/stop", {})
        self.assertEqual((status, json.loads(body)), (200, {"stopping": True}))
        self.assertEqual(self.app.queue, [])  # Stop drops the ones waiting too
        self.wait(lambda: self.app.run.code is not None)
        r = json.loads(self.request("GET", "/api/run")[1])
        self.assertEqual((r["manifest"], r["done"], r["stopped"], r["queue"]), (c, True, True, []))
        self.assertFalse(self.app.busy())

    def test_one_file_opens_on_its_own(self):
        status, body = self.request("POST", "/api/open", {"folder": f'"{self.src / "tests.pdf"}"'})  # quotes as Windows copies a path
        self.assertEqual(status, 200, body)
        info = json.loads(body)
        self.assertEqual(([s["id"] for s in info["sources"]], info["name"], info["state_file"]), (["tests.pdf"], "tests.pdf", "tests.pdf.desk-decisions.json"))
        self.wait(lambda: self.app.dupes_ready)
        self.request("PUT", "/api/state", {"pages": {"tests.pdf#1": {"parts": [{"status": "skip"}]}}})
        self.assertTrue((self.src / "tests.pdf.desk-decisions.json").exists())
        self.assertFalse((self.src / "desk-decisions.json").exists())
        status, body = self.request("GET", "/api/browse?path=" + str(self.src).replace(" ", "%20"))
        self.assertEqual([f["name"] for f in json.loads(body)["files"]], ["tests.pdf"])

    def test_reading_pages_through_the_api(self):
        from pipeline.desk import reader
        from pipeline.providers import Provider

        class StandIn(Provider):  # answers every page the same way; no model is called
            model = "stand-in"

            def generate(self, prompt, images=None, step=""):
                return json.dumps({"rotation": 0, "kind": "question paper", "papers": [
                    {"position": "whole", "has_header": True, "exam_title": "MST-1", "subject_name": "Maths", "course_name": "BCA",
                     "semester": "I Sem", "date": "Sept. 2024", "year": None}]})

        for p in (mock.patch.object(reader, "provider", lambda: StandIn()), mock.patch.object(reader, "problem", lambda: "")):
            p.start()
            self.addCleanup(p.stop)
        self.sem1.mkdir(parents=True)
        (self.sem1 / "manifest.yaml").write_text(intake.template(CATALOG["courses"][0], 1).replace(
            "subjects:\n", "subjects:\n  - id: maths\n    name: Mathematics\n    aliases: [Maths]\n", 1), encoding="utf-8")
        decided = {"pages": {"tests.pdf#3": {"parts": [{"status": "skip"}]}}}  # a decided page is not read
        self.request("PUT", "/api/state", decided)
        status, body = self.request("POST", "/api/read", {})
        self.assertEqual(json.loads(body), {"queued": 3, "judging": 0, "model": "stand-in"})
        self.wait(lambda: not json.loads(self.request("GET", "/api/read")[1])["running"])
        r = json.loads(self.request("GET", "/api/read")[1])
        self.assertEqual((r["done"], r["failed"], r["dupes_ready"]), (3, 0, True))
        s = r["suggestions"]["tests.pdf#1"]["parts"][0]
        self.assertEqual({k: s[k] for k in ("status", "course", "semester", "subject", "kind", "session", "date")},
                         {"status": "use", "course": "bca", "semester": 1, "subject": "maths", "kind": "mst1", "session": "2024-25", "date": "2024-09"})
        # Readings are kept in the decisions file, and saving the page's state does not drop them.
        self.request("PUT", "/api/state", decided)
        self.assertEqual(sorted(decisions.load(self.src).reads), ["end/two papers.pdf#1", "tests.pdf#1", "tests.pdf#2"])
        self.assertNotIn("reads", json.loads(self.request("GET", "/api/folder")[1])["state"])
        self.assertEqual(json.loads(self.request("POST", "/api/read", {})[1])["queued"], 0)  # all read already
        self.assertEqual(json.loads(self.request("POST", "/api/read", {"pages": ["tests.pdf#1", "nope.pdf#1"]})[1])["queued"], 1)

    def test_after_reading_the_model_is_asked_about_a_name_the_semester_does_not_have(self):
        from pipeline.desk import reader
        from pipeline.providers import Provider

        asked = []

        class StandIn(Provider):  # reads every page as a "Numerical Methods" test, and says that is Numerical Analysis
            model = "stand-in"

            def generate(self, prompt, images=None, step=""):
                if not images:
                    asked.append(prompt)
                    return json.dumps({"same_as": 1, "reason": "the same course under its new name"})
                return json.dumps({"rotation": 0, "kind": "question paper", "papers": [
                    {"position": "whole", "has_header": True, "exam_title": "MST-1", "subject_name": "Numerical Methods", "course_name": "BCA",
                     "semester": "I Sem", "date": "Sept. 2025", "year": None, "questions": ["Find a root by the bisection method"]}]})

        for p in (mock.patch.object(reader, "provider", lambda: StandIn()), mock.patch.object(reader, "problem", lambda: "")):
            p.start()
            self.addCleanup(p.stop)
        self.sem1.mkdir(parents=True)
        (self.sem1 / "manifest.yaml").write_text(intake.template(CATALOG["courses"][0], 1).replace(
            "subjects:\n", "subjects:\n  - id: numerical-analysis\n    name: Numerical Analysis\n    aliases: []\n", 1), encoding="utf-8")
        self.request("POST", "/api/read", {"pages": ["tests.pdf#1"]})
        status = lambda: json.loads(self.request("GET", "/api/read")[1])
        self.wait(lambda: not status()["running"] and not status()["judging"]["running"] and status()["judging"]["done"])
        r = status()
        self.assertEqual((r["judging"]["done"], r["judging"]["waiting"], len(asked)), (1, 0, 1))  # one question, in words only
        self.assertIn('prints its subject as: "Numerical Methods"', asked[0])
        s = r["suggestions"]["tests.pdf#1"]["parts"][0]
        self.assertEqual((s["subject"], s["alias"], s["worked"], s["likely"]), ("numerical-analysis", "Numerical Methods", "name", True))
        # The answer is kept with the decisions, is not sent to the page, and saving the page's state does not drop it.
        self.request("PUT", "/api/state", {"pages": {}})
        self.assertEqual(decisions.load(self.src).judged["names"]["bca/1"]["numerical method"]["to"], "id:numerical-analysis")
        self.assertNotIn("judged", json.loads(self.request("GET", "/api/folder")[1])["state"])
        self.assertEqual(json.loads(self.request("POST", "/api/read", {})[1])["judging"], 0)  # the other pages are read first; nothing is asked meanwhile
        self.wait(lambda: not status()["running"] and not status()["judging"]["running"])
        self.assertEqual(len(asked), 1)  # the same name on the pages read now is not asked about again

    def test_the_sittings_judge_knows_carry_each_papers_class_section(self):
        self.sem1.mkdir(parents=True)
        two = SECTION_A.replace("      - {page: 1, subject: maths, class_section: A}",
                                "      - {page: 1, subject: maths, class_section: A}\n      - {page: 2, subject: maths, continues_previous: true}")
        (self.sem1 / "manifest.yaml").write_text(two, encoding="utf-8")
        known = self.app.known("bca", 1)
        self.assertEqual(known["sittings"], {"maths": {("s", "mst1", "2025-26", ""), ("s", "end", "2024-25", "A")}})
        info = self.app.manifest_info("bca", 1)
        self.assertEqual([(p["page"], p["class_section"]) for p in info["papers"] if p["exam"] == "end-2024-25"], [(1, "A"), (2, "A")])

    def test_reading_needs_a_key_but_nothing_else_does(self):
        from pipeline.desk import reader

        with mock.patch.dict("os.environ", {"MODEL_PROVIDER": "gemini", "GEMINI_API_KEY": ""}):
            self.assertEqual(reader.problem(), "no GEMINI_API_KEY in .env")
            status, body = self.request("POST", "/api/read", {})
            self.assertEqual((status, json.loads(body)["error"]), (400, "cannot read pages: no GEMINI_API_KEY in .env"))
            self.assertEqual(json.loads(self.request("GET", "/api/folder")[1])["reader"]["problem"], "no GEMINI_API_KEY in .env")

    def test_the_page_comes_whole_with_the_sites_fonts(self):
        from pipeline.desk import server

        status, body = self.request("GET", "/")
        page = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("<style>", page)
        self.assertIn("function updateSteps", page)
        self.assertNotIn('href="desk.css"', page)  # one response: never a page without its look
        self.assertNotIn('src="desk.js"', page)
        repo = Path(__file__).resolve().parents[2]
        for name in server.FONTS:
            self.assertTrue((repo / "web" / "src" / "app" / "fonts" / name).exists(), name)
        fonts = self.root / "web" / "src" / "app" / "fonts"
        fonts.mkdir(parents=True)
        (fonts / "inter-latin.woff2").write_bytes(b"wOF2 stand-in")
        self.assertEqual(self.request("GET", "/fonts/inter-latin.woff2"), (200, b"wOF2 stand-in"))
        self.assertEqual(self.request("GET", "/fonts/../../../.env")[0], 404)

    def test_dropped_files_go_into_the_inbox(self):
        data = (self.src / "tests.pdf").read_bytes()
        status, r = self.drop("MST 1.pdf", data)
        self.assertEqual(status, 200, r)
        folder = Path(r["folder"])
        self.assertEqual(folder.parent, (self.root / "data" / "inbox").resolve())
        self.assertEqual((folder / "MST 1.pdf").read_bytes(), data)
        self.assertEqual(self.drop("MST 1.pdf", data, str(folder))[1]["file"], "MST 1 (2).pdf")
        self.assertEqual(self.drop("../../End Sem.pdf", data, str(folder))[1]["file"], "End Sem.pdf")
        # A dropped folder keeps its layout: the semester is read from "Sem 5/...".
        self.assertEqual(self.drop("Sem 5\\Internal 1 2k24.pdf", data, str(folder))[1]["file"], "Sem 5/Internal 1 2k24.pdf")
        self.assertEqual(sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.pdf")),
                         ["End Sem.pdf", "MST 1 (2).pdf", "MST 1.pdf", "Sem 5/Internal 1 2k24.pdf"])
        for name, where in (("run.cmd", str(folder)), ("x.pdf", str(self.src)), ("..", str(folder))):
            self.assertEqual(self.drop(name, data, where)[0], 400, name)
        self.assertFalse((self.src / "x.pdf").exists())
        # Only a dropped file comes as bytes, and only as bytes: nothing else may be posted that way.
        self.assertEqual(self.request("PUT", "/api/state", raw=b"{}")[0], 403)
        self.assertEqual(self.request("POST", "/api/upload?name=x.pdf", {"data": "x"})[0], 400)
        info = json.loads(self.request("POST", "/api/open", {"folder": str(folder)})[1])
        self.assertEqual((info["inbox"], [s["id"] for s in info["sources"]]),
                         (True, ["End Sem.pdf", "MST 1 (2).pdf", "MST 1.pdf", "Sem 5/Internal 1 2k24.pdf"]))

    def test_a_dropped_zip_is_unpacked_to_its_pdfs_and_photos(self):
        import zipfile

        pdf = (self.src / "tests.pdf").read_bytes()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Papers/Sem 3/End Sem 2k25.pdf", pdf)
            z.writestr("Papers/notes.txt", "not a paper")
            z.writestr("../../outside.pdf", pdf)  # never leaves the inbox folder
            z.writestr("__MACOSX/Papers/._End Sem 2k25.pdf", b"mac metadata")
            z.writestr(".hidden/x.pdf", pdf)
        status, r = self.drop("drive-download.zip", buf.getvalue())
        self.assertEqual((status, r["files"]), (200, 2), r)
        folder = Path(r["folder"])
        self.assertEqual(sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()),
                         ["Papers/Sem 3/End Sem 2k25.pdf", "outside.pdf"])
        self.assertFalse((folder.parent.parent / "outside.pdf").exists())
        # A zip with nothing to take, or that is no zip, says so and leaves no folder behind.
        inbox = self.root / "data" / "inbox"
        before = sorted(p.name for p in inbox.iterdir())
        empty = io.BytesIO()
        with zipfile.ZipFile(empty, "w") as z:
            z.writestr("readme.txt", "hello")
        status, r = self.drop("empty.zip", empty.getvalue())
        self.assertEqual((status, r["error"]), (400, "no PDFs or photos in empty.zip"))
        status, r = self.drop("broken.zip", b"this is not a zip")
        self.assertEqual(status, 400)
        self.assertIn("would not open as a zip", r["error"])
        self.assertEqual(sorted(p.name for p in inbox.iterdir()), before)

    def test_the_start_screen_shows_how_far_each_folder_got(self):
        self.request("PUT", "/api/state", {"pages": {"tests.pdf#1": {"parts": [{"status": "skip"}]}}})
        st = json.loads(self.request("GET", "/api/start")[1])
        self.assertEqual(st["root"], str(self.root))
        mine = next(r for r in st["recent"] if r["path"] == str(self.src))
        self.assertEqual({k: mine[k] for k in ("name", "file", "inbox", "pages", "parts", "decided", "written")},
                         {"name": "Senior folder", "file": False, "inbox": False, "pages": 4, "parts": 4, "decided": 1, "written": 0})

    def test_close_stops_the_desk(self):
        self.assertEqual(self.request("POST", "/api/quit", {}), (200, b'{"closed": true}'))
        self.serving.join(5)
        self.assertFalse(self.serving.is_alive())

    def test_a_second_start_opens_the_desk_already_running(self):
        from pipeline.desk import server

        port = int(self.host.split(":")[1])
        self.assertIsNone(server.running_desk())  # nothing written: no desk running
        (self.root / server.RUNNING).parent.mkdir(parents=True, exist_ok=True)
        (self.root / server.RUNNING).write_text(json.dumps({"port": port}), encoding="utf-8")
        self.assertEqual(server.running_desk(), port)
        with mock.patch.object(server, "ThreadingHTTPServer", side_effect=AssertionError("started a second desk")), mock.patch("webbrowser.open") as browser:
            server.serve(self.src / "tests.pdf", 8790, True)
        browser.assert_called_once_with(f"http://127.0.0.1:{port}/")
        self.assertEqual(self.app.only, "tests.pdf")  # the file given to the second start opened in the first

    def test_the_desk_stops_itself_when_no_page_is_open(self):
        import socket
        import threading

        from pipeline.desk import server

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        with mock.patch("sys.stdout", io.StringIO()):
            t = threading.Thread(target=server.serve, args=(None, port, False, 0.3), daemon=True)
            t.start()
            t.join(10)
        self.assertFalse(t.is_alive())
        self.assertFalse((self.root / server.RUNNING).exists())

    def test_other_sites_cannot_use_it(self):
        self.assertEqual(self.request("GET", "/api/folder", Host="evil.example:80")[0], 403)
        self.assertEqual(self.request("PUT", "/api/state", {"pages": {}}, Origin="https://evil.example")[0], 403)
        c = self.conn()
        c.request("POST", "/api/run", body=b'{"manifest": "x"}', headers={"Host": self.host, "Content-Type": "text/plain"})
        self.assertEqual(c.getresponse().status, 403)  # a form post from another page cannot start a paid run


if __name__ == "__main__":
    unittest.main()
