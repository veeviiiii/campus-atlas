import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pipeline import todo

MANIFEST = """\
{extra}college: {{id: c}}
course: {{id: bca, name: BCA, semester: {sem}}}
files:
  - {{file: a{sem}.pdf}}
"""
BUSY = "flash could not be asked: model call failed after retries: ServerError: 503"
USED_UP = "flash could not be asked: every model's free quota for today is used up"


class Todo(unittest.TestCase):
    """Which semester the daily task should offer to run."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bad: dict[str, list[str]] = {}  # semester folder -> what intake check says (tested in test_intake)
        p = mock.patch.object(todo, "problems", lambda m: self.bad.get(m.parent.name, []))
        p.start()
        self.addCleanup(p.stop)

    def semester(self, sem, unsure=None, built=2000, extra="", pdf=1000):
        """A manifest and its PDF, and a pack built at `built` when `unsure` is a list."""
        d = self.root / "data" / "raw" / "c" / "bca" / f"sem{sem}"
        d.mkdir(parents=True)
        for f, text in ((d / "manifest.yaml", MANIFEST.format(sem=sem, extra=extra)), (d / f"a{sem}.pdf", "x")):
            f.write_text(text, encoding="utf-8")
            os.utime(f, (pdf, pdf))
        if unsure is not None:
            pack = self.root / "packs" / "c" / f"bca-sem{sem}.json"
            pack.parent.mkdir(parents=True, exist_ok=True)
            pack.write_text(json.dumps({"unsure": unsure}), encoding="utf-8")
            os.utime(pack, (built, built))
        return d

    def states(self):
        t = todo.todo(self.root)
        return {s["manifest"].split("/")[-2]: s["state"] for s in t["all"]}, t

    @staticmethod
    def page(ref, error):
        return {"page_ref": ref, "step": "second-read", "error": error}

    def test_new_first_then_the_waiting_ones_take_turns(self):
        self.semester(1, [self.page("p1", USED_UP)], built=5000)
        self.semester(2, [self.page("p1", BUSY), self.page("p1", BUSY), self.page("p2", USED_UP)], built=3000)
        self.semester(3)
        states, t = self.states()
        self.assertEqual(states, {"sem1": "waiting", "sem2": "waiting", "sem3": "new"})
        self.assertEqual([x["manifest"].split("/")[-2] for x in (t["next"], *t["then"])], ["sem3", "sem2", "sem1"])
        self.assertEqual(t["then"][0]["pages_waiting"], 2)

    def test_a_paper_added_since_the_last_run(self):
        d = self.semester(1, [])
        self.assertEqual(self.states()[0], {"sem1": "done"})
        os.utime(d / "a1.pdf", (3000, 3000))
        states, t = self.states()
        self.assertEqual(states, {"sem1": "changed"})
        self.assertIn("a1.pdf", t["next"]["why"])

    def test_what_a_person_has_to_do_is_never_offered_as_a_run(self):
        self.semester(1)
        self.bad["sem1"] = ["two papers in one exam"]
        (self.semester(2, []) / "new.pdf").write_text("x", encoding="utf-8")  # a PDF nobody listed
        self.semester(3, [self.page("p1", "flash could not be asked: 1 validation error for Extraction")])
        (self.semester(4) / "manifest.yaml").write_text("course: [", encoding="utf-8")
        states, t = self.states()
        self.assertEqual(states, dict.fromkeys(("sem1", "sem2", "sem3", "sem4"), "fix"))
        self.assertIsNone(t["next"])
        self.assertIn("new.pdf", t["fix"][1]["problems"][0])

    def test_a_pack_checked_by_hand_is_left_alone(self):
        self.semester(1, [self.page("p1", USED_UP)], extra="models: {MODEL_ID: gemma}\n", pdf=9000)
        self.assertEqual(self.states()[0], {"sem1": "done"})

    def test_other_unsure_questions_do_not_ask_for_a_run(self):
        self.semester(1, [{"page_ref": "p1", "step": "group", "error": "no topic"}])
        self.assertEqual(self.states()[0], {"sem1": "done"})


if __name__ == "__main__":
    unittest.main()
