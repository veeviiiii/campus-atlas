import tempfile
import unittest
from pathlib import Path

import pymupdf

from pipeline.render import render_pdf


class Render(unittest.TestCase):
    def test_a_page_picture_left_empty_by_a_stopped_run_is_drawn_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf, out = Path(tmp, "paper.pdf"), Path(tmp, "pages")
            with pymupdf.open() as doc:
                for text in ("Q1. Define entropy.", "Q2. State Bayes' theorem."):
                    doc.new_page(width=200, height=200).insert_text((20, 40), text)
                doc.save(pdf)
            first = render_pdf(pdf, out, dpi=50)
            self.assertEqual([p.name for p in first], ["paper_p1.png", "paper_p2.png"])
            first[1].write_bytes(b"")  # what a run stopped while writing page 2 used to leave
            kept = first[0].stat().st_mtime_ns
            render_pdf(pdf, out, dpi=50)
            self.assertGreater(first[1].stat().st_size, 0)
            self.assertEqual(first[0].stat().st_mtime_ns, kept)  # a whole picture is not drawn again
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["paper_p1.png", "paper_p2.png"])  # no temporary files


if __name__ == "__main__":
    unittest.main()
