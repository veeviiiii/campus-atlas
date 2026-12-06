import contextlib
import io
import json
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from pipeline import pack, repeats
from pipeline.build_pack import about
from pipeline.manifest import check_exams, exam_order
from pipeline.match import Grouping as GroupingAnswer, question_line
from pipeline.pack import blind_spot, came_back, confidence, export_pages, group_all, stale_sections, topic_marks

ROOT = Path(__file__).resolve().parents[2]

ORDER = {"mst1-2024-25": 0, "end-2024-25": 1, "mst1": 2, "mst2": 3, "end": 4}


class Scoring(unittest.TestCase):
    def test_came_back_needs_an_end_sem_after_an_earlier_paper(self):
        self.assertTrue(came_back({"mst1", "end"}, ORDER))
        self.assertTrue(came_back({"end-2024-25", "end"}, ORDER))  # any earlier year counts
        self.assertFalse(came_back({"end"}, ORDER))
        self.assertFalse(came_back({"mst1", "mst2"}, ORDER))

    def test_a_paper_with_no_year_counts_only_where_the_order_cannot_matter(self):
        order = {"end-undated": 0, "mst1-undated": 0, **{k: v + 1 for k, v in ORDER.items()}}
        self.assertTrue(came_back({"end-undated", "end"}, order))  # two End Sems: the later one asked it again
        self.assertFalse(came_back({"mst1-undated", "end"}, order))  # that mid-sem may have come after this End Sem
        self.assertFalse(came_back({"end-undated", "mst1"}, order))
        self.assertTrue(came_back({"mst1-undated", "mst1", "end"}, order))  # the dated papers say it
        self.assertFalse(came_back({"end-undated"}, order))

    def test_a_paper_with_no_date_printed_is_placed_by_its_session(self):
        m = {"exams": [
            {"id": "mst2-2023-24", "name": "MST-2", "date": None, "session": "2023-24"},  # no date printed
            {"id": "end-2023-24", "name": "End Sem", "date": "2024-04"},
            {"id": "end", "name": "End Sem", "date": "2025-04"},
        ], "files": []}
        check_exams(m)
        order = exam_order(m)
        self.assertTrue(came_back({"mst2-2023-24", "end-2023-24"}, order))  # its year is known: an earlier paper
        self.assertTrue(came_back({"mst2-2023-24", "end"}, order))
        self.assertFalse(came_back({"mst2-2023-24"}, order))

    def test_blind_spot_is_end_sem_only_in_every_year(self):
        self.assertTrue(blind_spot({"end", "end-2024-25"}))
        self.assertFalse(blind_spot({"end", "mst1-2024-25"}))
        self.assertFalse(blind_spot({"mst2"}))

    def test_parts_of_one_printed_question_share_its_marks(self):
        a = {"id": "x-end-q3", "exam": "end", "page_ref": "p.pdf#p2", "label": "3(a)", "marks": 10}
        b = {**a, "id": "x-end-q4", "label": "3(b)"}
        c = {**a, "id": "x-end-q5", "label": "4", "marks": 2.5}
        self.assertEqual(topic_marks([a, b]), 10)
        self.assertEqual(topic_marks([a, c]), 12.5)
        self.assertEqual(topic_marks([{**a, "marks": None}]), 0)

    def test_confidence_drops_with_each_check_it_needed(self):
        self.assertEqual(confidence({}), 0.9)
        self.assertEqual(confidence({"contamination_checked": True, "extract_retried": True}), 0.7)


class Grouping(unittest.TestCase):
    def test_every_subject_is_grouped_at_the_same_time(self):
        m = {"exams": [{"id": "end", "session": "2025-26"}, {"id": "end-2024-25", "session": "2024-25"}],
             "subjects": [{"id": "a", "name": "Subject A"}, {"id": "b", "name": "Subject B"}]}
        both = threading.Barrier(2, timeout=5)  # broken (an error) if the second grouping waits for the first

        def fake_group(name, questions, sessions):
            both.wait()
            return name, [q["id"] for q in questions], sessions

        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "extracted").mkdir()
            for sid, exam in (("a", "end"), ("b", "end-2024-25")):
                ex = {"papers": [{"questions": [{"id": f"{sid}-q1", "exam": exam}]}]}
                Path(tmp, "extracted", f"{sid}.json").write_text(json.dumps(ex), encoding="utf-8")
            with mock.patch.object(pack, "work_dir", lambda _: Path(tmp)), mock.patch.object(pack, "group_subject", fake_group):
                got = group_all(m, ["a", "b"], workers=4)
        self.assertEqual(got, {"a": ("Subject A", ["a-q1"], ["2025-26"]), "b": ("Subject B", ["b-q1"], ["2024-25"])})


class ReportItems(unittest.TestCase):
    def test_page_1_is_not_page_10(self):
        items = [{"page_ref": "e.pdf#p10"}, {"page_ref": "e.pdf#p1"}, {"page_ref": "e.pdf#p9, e.pdf#p10"}]
        self.assertEqual(about(items, {"e.pdf#p1"}), [{"page_ref": "e.pdf#p1"}])
        self.assertEqual(len(about(items, {"e.pdf#p9", "e.pdf#p10"})), 2)


def sq(qid, exam, marks, page, section=None, label="1", text="Explain the working of a full adder circuit."):
    """An extracted question; class_section only on a section's paper, as extract writes it."""
    return {"id": qid, "exam": exam, **({"class_section": section} if section else {}), "label": label, "section": None, "text": text,
            "marks": marks, "sub_parts": [], "has_table": False, "table_markdown": None, "is_or_choice": False, "page_ref": page}


class ClassSections(unittest.TestCase):
    """A sitting with a paper per class section is one exam: counted once, never a repeat of itself."""

    def test_total_marks_counts_each_exam_once_at_its_heavier_section_paper(self):
        a, b = sq("x-end-q1", "end", 10, "e.pdf#p1", "A"), sq("x-end-b-q1", "end", 10, "e.pdf#p2", "B")
        self.assertEqual(topic_marks([a, b]), 10)
        self.assertEqual(topic_marks([a, sq("x-mst1-q1", "mst1", 5, "m.pdf#p1")]), 15)
        b2 = sq("x-end-b-q2", "end", 6, "e.pdf#p2", "B", label="2")
        self.assertEqual(topic_marks([a, {**b, "marks": 6}, b2]), 12)  # Section B asked it for 6 + 6
        self.assertEqual(topic_marks([{**b, "marks": 6}, b2, a]), 12)

    def test_with_no_class_section_the_marks_are_the_sum_as_before(self):
        qs = [sq("x-mst1-q1", "mst1", 2.5, "m.pdf#p1"), sq("x-end-q3", "end", 10, "e.pdf#p2", label="3(a)"),
              sq("x-end-q4", "end", 10, "e.pdf#p2", label="3(b)"), sq("x-end-q5", "end", 5, "e.pdf#p3", label="5")]
        self.assertEqual(topic_marks(qs), 17.5)

    def build(self, files, extracted, topics):
        """build_subject for subject x with these manifest files, extracted papers and topics (no model call)."""
        m = {"exams": [{"id": "mst1", "name": "MST-1", "date": "2025-10"}, {"id": "end", "name": "End Sem", "date": "2026-01"}],
             "subjects": [{"id": "x", "name": "Digital Electronics"}], "files": files}
        check_exams(m)
        grouping = GroupingAnswer(units=[{"name": "Combinational circuits", "topics": [{"name": n, "question_ids": ids} for n, ids in topics]}])
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "extracted").mkdir()
            Path(tmp, "extracted", "x.json").write_text(json.dumps({"papers": extracted}), encoding="utf-8")
            with mock.patch.object(pack, "work_dir", lambda _: Path(tmp)), \
                    mock.patch.object(pack, "find_repeats", lambda *a, **k: ([], [], [])), \
                    mock.patch.object(pack, "group_subject", side_effect=AssertionError("no model call")), \
                    contextlib.redirect_stdout(io.StringIO()):
                subject, unsure, _ = pack.build_subject(m, "x", 1, None, (grouping, [], None))
        return {t["name"]: t for u in subject["units"] for t in u["topics"]}, unsure

    FILES = [
        {"file": "m.pdf", "exam": "mst1", "pages": [{"page": 1, "subject": "x"}]},
        {"file": "e.pdf", "exam": "end", "pages": [{"page": 1, "subject": "x", "class_section": "A"}, {"page": 2, "subject": "x", "class_section": "B"}]},
    ]

    def papers(self, b_section="B"):
        return [
            {"exam": "mst1", "page_refs": ["m.pdf#p1"], "questions": [sq("x-mst1-q1", "mst1", 5, "m.pdf#p1", text="Design a half adder using NAND gates.")]},
            {"exam": "end", "class_section": "A", "page_refs": ["e.pdf#p1"], "questions": [
                sq("x-end-q1", "end", 10, "e.pdf#p1", "A"), sq("x-end-q2", "end", 10, "e.pdf#p1", "A", label="2", text="Design a half adder circuit.")]},
            {"exam": "end", **({"class_section": b_section} if b_section else {}), "page_refs": ["e.pdf#p2"], "questions": [
                sq("x-end-b-q1", "end", 10, "e.pdf#p2", b_section)]},
        ]

    def test_a_topic_asked_in_both_sections_of_one_exam(self):
        topics, unsure = self.build(self.FILES, self.papers(), [("Full adder", ["x-end-b-q1", "x-end-q1"]), ("Half adder", ["x-end-q2", "x-mst1-q1"])])
        full = topics["Full adder"]
        self.assertEqual((full["exams_count"], full["is_repeat"], full["total_marks"]), (1, False, 10))
        # Section A before Section B, though "x-end-b-q1" sorts before "x-end-q1" as text
        self.assertEqual([(q["id"], q["class_section"]) for q in full["questions"]], [("x-end-q1", "A"), ("x-end-b-q1", "B")])
        self.assertEqual(list(full["questions"][0])[:3], ["id", "exam", "class_section"])
        half = topics["Half adder"]
        self.assertEqual((half["exams_count"], half["is_repeat"], half["total_marks"]), (2, True, 15))
        self.assertEqual([q["id"] for q in half["questions"]], ["x-mst1-q1", "x-end-q2"])
        self.assertNotIn("class_section", half["questions"][0])  # a paper with no section: no key, never null
        self.assertEqual(unsure, [])

    def test_a_class_section_changed_after_extraction_is_reported(self):
        files = [self.FILES[0], {"file": "e.pdf", "exam": "end", "pages": [
            {"page": 1, "subject": "x", "class_section": "A"}, {"page": 2, "subject": "x", "class_section": "C"}]}]
        _, unsure = self.build(files, self.papers(), [("Full adder", ["x-end-q1", "x-end-b-q1"]), ("Half adder", ["x-end-q2", "x-mst1-q1"])])
        self.assertEqual(unsure, [{"subject": "x", "page_ref": "e.pdf#p2", "step": "manifest", "raw": "",
                                   "error": "extracted as Section B, but the manifest now says Section C: run the extract stage for this paper again"}])
        m = {"files": [{"file": "e.pdf", "exam": "end", "pages": [{"page": 1, "subject": "x"}]}]}
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(stale_sections(m, {"papers": [{"exam": "end", "page_refs": ["e.pdf#p1"], "questions": []}]}, "x"), [])
            [item] = stale_sections(m, {"papers": [{"exam": "end", "class_section": "A", "page_refs": ["e.pdf#p1"], "questions": []}]}, "x")
        self.assertIn("extracted as Section A, but the manifest now says no class_section", item["error"])

    def stale(self, pages, extracted):
        """stale_sections for subject x with these pages of e.pdf (exam end) and these extracted papers."""
        m = {"files": [{"file": "e.pdf", "exam": "end", "pages": [{"subject": "x", **p} for p in pages]}]}
        with contextlib.redirect_stdout(io.StringIO()):
            return stale_sections(m, {"papers": [{"exam": "end", "questions": [], **p} for p in extracted]}, "x")

    def test_a_page_that_now_starts_another_sections_paper_is_reported(self):
        # p2 was read as the second page of the Section A paper; it is now the first page of Section B's
        [item] = self.stale([{"page": 1, "class_section": "A"}, {"page": 2, "class_section": "B"}],
                            [{"class_section": "A", "page_refs": ["e.pdf#p1", "e.pdf#p2"]}])
        self.assertEqual((item["page_ref"], item["error"]), ("e.pdf#p1, e.pdf#p2",
                         "extracted as Section A, but the manifest now says Section B for e.pdf#p2: run the extract stage for this paper again"))

    def test_a_paper_that_now_continues_another_sections_paper_is_reported(self):
        # p2 was read as Section B's paper; it is now the second page of Section A's
        [item] = self.stale([{"page": 1, "class_section": "A"}, {"page": 2, "continues_previous": True}],
                            [{"class_section": "A", "page_refs": ["e.pdf#p1"]}, {"class_section": "B", "page_refs": ["e.pdf#p2"]}])
        self.assertEqual((item["page_ref"], item["error"]), ("e.pdf#p2",
                         "extracted as Section B, but the manifest now says Section A: run the extract stage for this paper again"))

    def test_pages_regrouped_with_no_class_section_stay_silent(self):
        one, two = [{"page": 1}, {"page": 2, "continues_previous": True}], [{"page": 1}, {"page": 2}]
        self.assertEqual(self.stale(one, [{"page_refs": ["e.pdf#p1"]}, {"page_refs": ["e.pdf#p2"]}]), [])
        self.assertEqual(self.stale(two, [{"page_refs": ["e.pdf#p1", "e.pdf#p2"]}]), [])


class OneHot:
    """A stand-in embedder: identical texts get the same vector, different texts are orthogonal."""

    def encode(self, texts, **_):
        index = {t: i for i, t in enumerate(dict.fromkeys(texts))}
        return np.eye(len(index))[[index[t] for t in texts]]


class SectionRepeats(unittest.TestCase):
    def links(self, questions, order):
        with mock.patch.object(repeats, "embedder", OneHot), mock.patch.object(repeats, "get_provider", side_effect=AssertionError("no model call")):
            links, judged, unsure = repeats.find_repeats("Digital Electronics", questions, order, workers=1)
        self.assertEqual((judged, unsure), ([], []))
        return [(x["from"], x["to"], x["type"]) for x in links]

    def test_the_section_a_and_b_papers_of_one_exam_are_never_linked(self):
        order = {"mst1": 0, "end": 1}
        a, b = sq("x-end-q1", "end", 10, "e.pdf#p1", "A"), sq("x-end-b-q1", "end", 10, "e.pdf#p2", "B")
        self.assertEqual(self.links([a, b], order), [])
        mst = sq("x-mst1-q1", "mst1", 5, "m.pdf#p1")
        self.assertEqual(self.links([mst, a], order), [("x-end-q1", "x-mst1-q1", "exact")])
        self.assertEqual(sorted(self.links([a, b, mst], order)), [("x-end-b-q1", "x-mst1-q1", "exact"), ("x-end-q1", "x-mst1-q1", "exact")])


class GroupingPrompt(unittest.TestCase):
    def test_a_question_line_names_the_class_section_only_when_set(self):
        q = {"id": "x-end-q1", "exam": "end", "text": "Explain the  working\nof a full adder.", "sub_parts": ["sum", "carry"]}
        self.assertEqual(question_line(q), "[x-end-q1] (end) Explain the working of a full adder. [parts: sum; carry]")
        self.assertEqual(question_line({**q, "class_section": None}), question_line(q))
        self.assertEqual(question_line({**q, "id": "x-end-b-q1", "class_section": "B"}),
                         "[x-end-b-q1] (end, Section B) Explain the working of a full adder. [parts: sum; carry]")


class PublishedPacks(unittest.TestCase):
    def test_sdsf_packs_have_no_class_section_and_the_ids_they_always_had(self):
        packs = sorted((ROOT / "packs" / "davv-sdsf").glob("*.json"))
        if not packs:
            self.skipTest("no davv-sdsf packs here")
        for path in packs:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn('"class_section"', text, path.name)
            p = json.loads(text)
            for s in p["subjects"]:
                for u in s["units"]:
                    for t in u["topics"]:
                        for q in t["questions"]:
                            self.assertRegex(q["id"], rf"^{re.escape(s['id'])}-{re.escape(q['exam'])}-q\d+$", path.name)


class PagePhotos(unittest.TestCase):
    def test_only_the_manifest_pages_are_published(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            src, dest = Path(tmp, "oriented"), Path(tmp, "pages")
            src.mkdir()
            for stem in ("paper_end_p1", "paper_end_p3"):  # p3: from a run before the page was skipped
                Image.new("RGB", (40, 60), "white").save(src / f"{stem}.png")
            export_pages(src, dest, {"paper_end_p1", "paper_end_p2"})
            self.assertEqual(sorted(p.name for p in dest.iterdir()), ["paper_end_p1.jpg"])


if __name__ == "__main__":
    unittest.main()
