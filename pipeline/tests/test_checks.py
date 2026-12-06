"""The quick checks of a run: which way a page faces, bleed-through, and a manifest the pipeline would
waste a run on. No model is called: a stand-in answers."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from pipeline import build_pack, contamination, extract
from pipeline.manifest import PageInfo
from pipeline.report import RunReport


class Stand_in:
    """Answers with reply(prompt); remembers every prompt; `cached` prompts count as answered before."""

    def __init__(self, reply, cached=()):
        self.reply, self.cached, self.prompts = reply, set(cached), []

    def generate(self, prompt, images=None, step=""):
        self.prompts.append(prompt)
        return self.reply(prompt)

    def is_cached(self, prompt, images=None):
        return prompt in self.cached


class Orient(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        (self.work / "pages").mkdir()
        Image.new("RGB", (40, 20), "white").save(self.work / "pages" / "x_p1.png")

    def orient(self, rotation, answer):
        model = Stand_in(lambda prompt: json.dumps({"rotation": answer}))
        report = RunReport(subjects=["maths"])
        with mock.patch.object(extract, "light_provider", lambda: model):
            out = extract.orient_page(PageInfo("x.pdf", "end", 1, "maths", rotation), report, self.work)
        return model, report, Image.open(out).size

    def test_a_rotation_in_the_manifest_is_used_with_no_model_call(self):
        # the intake desk writes rotation: 0 for its pages, which it has already turned upright
        model, report, size = self.orient(0, 90)
        self.assertEqual(model.prompts, [])
        self.assertEqual(size, (40, 20))
        model, report, size = self.orient(90, 0)
        self.assertEqual((model.prompts, size), ([], (20, 40)))
        self.assertEqual(report.pages, [{"page_ref": "x.pdf#p1", "rotation": 90}])
        self.assertEqual(report.disagreements, [])

    def test_with_no_rotation_the_quick_model_is_asked(self):
        model, report, size = self.orient(None, 90)
        self.assertEqual(model.prompts, [extract.ORIENT_PROMPT])
        self.assertEqual(size, (20, 40))


def q(n, position="bottom", cut=False, page="x.pdf#p1"):
    return {"id": f"maths-end-q{n}", "text": f"Question number {n}: prove the theorem.", "position_on_page": position,
            "looks_cut_off": cut, "page_ref": page}


class BleedThrough(unittest.TestCase):
    """One call per page for its questions near the bottom or cut off; each still gets its own verdict."""

    images = {"x.pdf#p1": Path("p1.png"), "x.pdf#p2": Path("p2.png")}

    def check(self, questions, reply, cached=()):
        model, report = Stand_in(reply, cached), RunReport(subjects=["maths"])
        with mock.patch.object(contamination, "light_provider", lambda: model):
            kept = contamination.check_paper(questions, "Mathematics", self.images, report)
        return kept, model.prompts, report

    def test_a_page_is_asked_about_once(self):
        def reply(prompt):
            self.assertIn("These 2 pieces of text", prompt)
            self.assertIn('1. (near the bottom of the page) "Question number 2', prompt)
            self.assertIn('2. (near the bottom of the page, partly cut off) "Question number 3', prompt)
            return json.dumps({"items": [{"n": 2, "on_main_paper": False, "likely_subject": "Physics", "reason": "another sheet"},
                                         {"n": 1, "on_main_paper": True, "reason": "same layout"}]})

        kept, prompts, report = self.check([q(1, "top"), q(2), q(3, cut=True)], reply)
        self.assertEqual(len(prompts), 1)
        self.assertEqual([(x["id"], x["contamination_checked"]) for x in kept], [("maths-end-q1", False), ("maths-end-q2", True)])
        self.assertEqual([(d["text"][:17], d["likely_subject"]) for d in report.dropped], [("Question number 3", "Physics")])

    def test_one_question_on_a_page_is_asked_as_before(self):
        kept, prompts, _ = self.check([q(1), q(2, "top", page="x.pdf#p2")], lambda prompt: '{"on_main_paper": true}')
        self.assertEqual(prompts, [contamination._one_prompt(q(1), "Mathematics")])
        self.assertEqual(len(kept), 2)

    def test_questions_checked_one_by_one_before_keep_those_answers(self):
        # a pack already on the site, run again: the same answers, from the cache, not a new page call
        qs = [q(1), q(2)]
        one_by_one = [contamination._one_prompt(x, "Mathematics") for x in qs]
        kept, prompts, _ = self.check(qs, lambda prompt: '{"on_main_paper": true}', cached=one_by_one)
        self.assertEqual(prompts, one_by_one)
        self.assertEqual(len(kept), 2)

    def test_a_question_the_page_answer_leaves_out_is_asked_alone(self):
        def reply(prompt):
            if "pieces of text" in prompt:
                return json.dumps({"items": [{"n": 1, "on_main_paper": True}, {"n": 1, "on_main_paper": False}, {"n": 3, "on_main_paper": True}]})
            return '{"on_main_paper": false, "likely_subject": "Chemistry"}'

        kept, prompts, report = self.check([q(1), q(2), q(3)], reply)
        # 1 twice and no 2: the page is asked again once (the usual retry), then 1 and 2 are asked alone
        self.assertEqual(sum("pieces of text" in p for p in prompts), 2)
        self.assertEqual(prompts[2:], [contamination._one_prompt(q(1), "Mathematics"), contamination._one_prompt(q(2), "Mathematics")])
        self.assertEqual([x["id"] for x in kept], ["maths-end-q3"])
        self.assertEqual(len(report.dropped), 2)
        self.assertEqual(report.retries[0]["step"], "contamination")

    def test_a_page_answer_that_stays_invalid_falls_back_to_one_by_one(self):
        replies = iter(["not json", "still not json", '{"on_main_paper": true}', "no answer at all", "nor this"])
        kept, prompts, report = self.check([q(1), q(2)], lambda prompt: next(replies))
        self.assertEqual(len(prompts), 5)
        self.assertEqual([x["id"] for x in kept], ["maths-end-q1"])
        self.assertEqual([u["raw"][:17] for u in report.unsure], ["Question number 2"])  # never silently dropped


class SameSittingTwice(unittest.TestCase):
    def test_the_run_stops_before_any_model_call(self):
        m = {"files": [{"file": "x.pdf", "exam": "end", "pages": [{"page": 1, "subject": "maths"}, {"page": 2, "subject": "maths"}]}]}
        with mock.patch.object(build_pack, "load_manifest", lambda path: m), mock.patch.object(build_pack, "run") as run, \
                mock.patch.object(build_pack, "build_pack") as pack, mock.patch.object(build_pack, "get_provider", side_effect=AssertionError("no model call")), \
                mock.patch("sys.argv", ["build_pack", "--manifest", "x/manifest.yaml", "--all"]):
            with self.assertRaises(SystemExit) as stop:
                build_pack.main()
        self.assertIn("Not run: fix the manifest first.", str(stop.exception.code))
        self.assertIn("maths has two papers in exam end (x.pdf#p1, and x.pdf#p2)", str(stop.exception.code))
        run.assert_not_called()
        pack.assert_not_called()
        m["files"][0]["pages"][1]["continues_previous"] = True  # one paper over two pages: runs
        with mock.patch.object(build_pack, "load_manifest", lambda path: m), mock.patch.object(build_pack, "run") as run, \
                mock.patch.object(build_pack, "build_pack") as pack, mock.patch("sys.argv", ["build_pack", "--manifest", "x/manifest.yaml", "--all"]):
            build_pack.main()
        run.assert_called_once()
        pack.assert_called_once()


if __name__ == "__main__":
    unittest.main()
