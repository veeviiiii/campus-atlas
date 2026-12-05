import tempfile
import unittest
from pathlib import Path

from pipeline.build_pack import about
from pipeline.manifest import check_exams, exam_order
from pipeline.pack import blind_spot, came_back, confidence, export_pages, topic_marks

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


class ReportItems(unittest.TestCase):
    def test_page_1_is_not_page_10(self):
        items = [{"page_ref": "e.pdf#p10"}, {"page_ref": "e.pdf#p1"}, {"page_ref": "e.pdf#p9, e.pdf#p10"}]
        self.assertEqual(about(items, {"e.pdf#p1"}), [{"page_ref": "e.pdf#p1"}])
        self.assertEqual(len(about(items, {"e.pdf#p9", "e.pdf#p10"})), 2)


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
