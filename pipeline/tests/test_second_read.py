import json
import os
import unittest
from unittest import mock

from pipeline import extract
from pipeline.report import RunReport, second_reading_summary
from pipeline.second_read import canon, compare, question_canon, vote
from pipeline.validate import Question


def q(text, marks=None, **kw):
    return {"text": text, "marks": marks, "sub_parts": [], "has_table": False, "table_markdown": None,
            "is_or_choice": False, "position_on_page": "top", "page": 1, "looks_cut_off": False, **kw}


class Canon(unittest.TestCase):
    """How a question is written does not matter; what it says does."""

    def test_the_same_thing_written_differently(self):
        same = [
            (r"$\frac{x}{1 \cdot 2} + \dots$", r"$$\frac{x}{1.2} + ............$$"),
            (r"$\int_0^\infty f\,dx$", "$∫_0^∞ f dx$"),
            (r"$x_1 \le 4$ and $x_2 \geq 0$", "$x_1 ≤ 4$ and $x_2 ≥ 0$"),
            (r"$\text{max. } z = 2x_1$", "max. $z = 2x_1$"),
            (r"\begin{array}{lrll} \text{minimize} & z \\ \end{array}", "minimize z"),
            ("The profits are Rs. 3, Rs 2", "the profits are rs 3 , rs. 2"),
            ("Explain IaaS. (2.5+2.5)", "Explain IaaS"),
            ("| x | 1 |\n|---|---|\n| y | 2 |", "| x | 1 |\n| :--- | :--- |\n| y | 2 |"),
            ("**Demand** 7", "Demand 7"),
            ("highest to lowest-\\n&&, +=", "highest to lowest- &&,+="),
            # seen on the MBA papers (21 Dec 2026): the same question, flagged as two readings
            (r"at $10$, $12$ and $15\%$ per annum", "at 10, 12 and 15% per annum"),
            ("prepare 2x2 tables", r"prepare $2 \times 2$ tables"),
            ("judge scores 1st judge 10 6", "judge scores (1st judge 10 6)"),
            (r"\(x + 1\)", "x + 1"),
        ]
        for a, b in same:
            self.assertEqual(canon(a), canon(b), (a, b))

    def test_what_is_read_is_kept(self):
        differ = [
            (r"$\int_0^\infty$", r"$\int_0^\alpha$"),
            ("****** *****", "****** -----"),
            ("drain current = 8.7 mA", "drain current = 87 mA"),
            ("Year 1995 1996", "Year 1995 19996"),
            ("#include<stdio.h>", "#include<stdlo.h>"),
            (r"$\oint_C F$", r"$\int_C F$"),
            ("abcdefg", "abcdef"),
            ("1 2785 690", "1 2783 690"),
            ("contributes 10% of", "contribute 10% of"),
            ("$[a, b)$", "$[a, b]$"),
        ]
        for a, b in differ:
            self.assertNotEqual(canon(a), canon(b), (a, b))

    def test_part_labels_do_not_matter(self):
        self.assertEqual(question_canon(q("Describe:", sub_parts=["(a) Tokens", "b) Data types"])),
                         question_canon(q("Describe:", sub_parts=["Tokens", "Data types"])))


class Compare(unittest.TestCase):
    def test_agreement(self):
        c = compare([q("What is a BJT?", 5), q("Define $\\alpha$.", 2)], [q("What is a BJT?", 5), q("Define α.", 2)])
        self.assertTrue(c.same)
        self.assertEqual(c.agreed, [(0, 0), (1, 1)])

    def test_marks_given_by_one_reading_only_are_not_a_dispute(self):
        c = compare([q("What is a BJT?")], [q("What is a BJT?", 10)])
        self.assertTrue(c.same)
        self.assertEqual(c.marks_from_second, [0])

    def test_two_different_marks_are(self):
        c = compare([q("What is a BJT?", 5)], [q("What is a BJT?", 10)])
        self.assertEqual(c.disputed, [(0, 0)])

    def test_a_misreading_and_a_question_only_one_reader_saw(self):
        c = compare([q("Evaluate $\\int_0^\\infty e^{-x} dx$", 5)],
                    [q("Evaluate $\\int_0^a e^{-x} dx$", 5), q("Write short notes on DDL and DML", 5)])
        self.assertEqual(c.disputed, [(0, 0)])
        self.assertEqual(c.only_second, [1])


class FakeModel:
    """Answers the extraction prompt with fixed questions, or fails."""

    def __init__(self, questions=None, error=None, asked=None):
        self.questions, self.error, self.asked = questions, error, asked if asked is not None else []

    def generate(self, prompt, images, step):
        self.asked.append(step)
        if self.error:
            raise RuntimeError(self.error)
        return json.dumps({"questions": self.questions})


class ReadAgain(unittest.TestCase):
    """The page as read by the first model, read again; where the two differ, the arbiter decides."""

    FIRST = [q("What is a BJT?", 5), q("Evaluate $\\int_0^\\infty e^{-x} dx$", 5)]

    def provider(self, models: dict):
        self.attempts = {}

        def get(model, fallback=None, backup=True, attempts=0):
            self.attempts[model] = attempts
            return models[model]
        return get

    def run_page(self, models: dict, arbiter="flash", tiebreaker=""):
        self.report = RunReport(subjects=["s"])
        env = {"SECOND_READER_ID": "lite2", "MODEL_ID": "lite1", "FALLBACK_MODEL_ID": "lite2", "ARBITER_MODEL_ID": arbiter,
               "TIEBREAKER_ID": tiebreaker}
        with mock.patch.dict(os.environ, env), mock.patch.object(extract, "answered_by", lambda: "lite1"), \
             mock.patch.object(extract, "get_provider", self.provider(models)):
            good = [Question.model_validate(x) for x in self.FIRST]
            return extract._read_again(good, "prompt", [], None, 20, 1, "p.pdf#p1", self.report)

    def test_agreed_page_stands(self):
        got = self.run_page({"lite2": FakeModel([q("What is a BJT?", 5), q("Evaluate $∫_0^∞ e^{-x} dx$", 5)])})
        self.assertEqual([x.text for x in got], [x["text"] for x in self.FIRST])
        self.assertEqual(self.report.second_reads[0]["result"], "agreed")
        self.assertEqual(self.report.unsure, [])

    def test_a_difference_is_settled_by_the_arbiter(self):
        flash = FakeModel([q("What is a BJT?", 5), q("Evaluate $\\int_0^{\\infty} e^{-x}\\,dx$", 5)])
        got = self.run_page({"lite2": FakeModel([q("What is a BJT?", 5), q("Evaluate $\\int_0^a e^{-x} dx$", 5)]), "flash": flash})
        self.assertEqual(got[1].text, "Evaluate $\\int_0^{\\infty} e^{-x}\\,dx$")
        self.assertEqual(flash.asked, ["arbiter"])
        # one try a page: a failed try ("high demand") counts against its 20 a day too
        self.assertEqual(self.attempts["flash"], 1)
        r = self.report.second_reads[0]
        self.assertEqual((r["result"], r["first"], r["second"], r["arbiter"], r["disputed"]), ("settled", "lite1", "lite2", "flash", 1))

    def test_without_the_arbiter_the_difference_goes_to_unsure_and_the_rest_stays(self):
        got = self.run_page({"lite2": FakeModel([q("What is a BJT?", 5), q("Evaluate $\\int_0^a e^{-x} dx$", 5)]),
                             "flash": FakeModel(error="every model's free quota for today is used up")})
        self.assertEqual([x.text for x in got], ["What is a BJT?"])
        [u] = self.report.unsure
        self.assertEqual(u["step"], "second-read")
        self.assertIn("lite1 and lite2 read this differently", u["error"])
        self.assertIn("used up", u["error"])
        self.assertEqual(u["second_reading"], "Evaluate $\\int_0^a e^{-x} dx$")
        self.assertEqual(self.report.second_reads[0]["result"], "unsettled")

    def test_no_second_reader_keeps_the_page_and_says_so(self):
        got = self.run_page({"lite2": FakeModel(error="503")})
        self.assertEqual(len(got), 2)
        self.assertEqual(self.report.second_reads[0]["result"], "read once")

    def test_marks_from_a_section_heading_are_kept(self):
        self.FIRST = [q("What is a BJT?"), q("Define alpha.", 2)]
        got = self.run_page({"lite2": FakeModel([q("What is a BJT?", 10), q("Define alpha.", 2)])})
        self.assertEqual(got[0].marks, 10)
        s = second_reading_summary(self.report.second_reads)
        self.assertEqual((s["pages"], s["agreed"], s["marks_from_one_reader"]), (1, 1, 1))

    # --- the tie-breaker: a third reading, two of three decide ---
    INF, A = "Evaluate $\\int_0^\\infty e^{-x} dx$", "Evaluate $\\int_0^a e^{-x} dx$"

    def test_the_third_reading_backs_the_first(self):
        flash = FakeModel(error="must not be asked")
        got = self.run_page({"lite2": FakeModel([q("What is a BJT?", 5), q(self.A, 5)]), "flash": flash,
                             "gemma": FakeModel([q("What is a BJT?", 5), q("Evaluate $∫_0^∞ e^{-x}dx$", 5)])}, tiebreaker="gemma")
        self.assertEqual([x.text for x in got], ["What is a BJT?", self.INF])
        self.assertEqual(flash.asked, [])  # Flash's 20 a day are kept for what all three read differently
        r = self.report.second_reads[0]
        self.assertEqual((r["result"], r["tiebreaker"], r["voted"]), ("voted", "gemma", 1))
        self.assertEqual(self.report.unsure, [])

    def test_the_third_reading_backs_the_second_and_its_place_is_kept(self):
        self.FIRST = [q("What is a BJT?", 5), q(self.A, 5), q("Define alpha.", 2)]
        got = self.run_page({"lite2": FakeModel([q("What is a BJT?", 5), q(self.INF, 5), q("Define alpha.", 2)]),
                             "gemma": FakeModel([q("What is a BJT?", 5), q(self.INF, 5), q("Define alpha.", 2)])}, tiebreaker="gemma")
        self.assertEqual([x.text for x in got], ["What is a BJT?", self.INF, "Define alpha."])

    def test_a_question_the_first_reader_missed_is_taken_when_the_third_has_it(self):
        both = [q("What is a BJT?", 5), q("State Ohm's law.", 2), q(self.INF, 5)]
        got = self.run_page({"lite2": FakeModel(both), "gemma": FakeModel(both)}, tiebreaker="gemma")
        self.assertEqual([x.text for x in got], ["What is a BJT?", "State Ohm's law.", self.INF])

    def test_different_marks_two_of_three(self):
        self.FIRST = [q("What is a BJT?", 5)]
        got = self.run_page({"lite2": FakeModel([q("What is a BJT?", 10)]), "gemma": FakeModel([q("What is a BJT?", 10)])},
                            tiebreaker="gemma")
        self.assertEqual(got[0].marks, 10)
        self.FIRST = [q("What is a BJT?", 5)]
        got = self.run_page({"lite2": FakeModel([q("What is a BJT?", 10)]), "gemma": FakeModel([q("What is a BJT?")]),
                             "flash": FakeModel(error="every model's free quota for today is used up")}, tiebreaker="gemma")
        self.assertEqual(got, [])  # the third gave no marks: it backs neither number
        self.assertEqual(len(self.report.unsure), 1)

    def test_a_third_way_still_goes_to_the_arbiter(self):
        flash = FakeModel([q("What is a BJT?", 5), q(self.INF, 5)])
        got = self.run_page({"lite2": FakeModel([q("What is a BJT?", 5), q(self.A, 5)]), "flash": flash,
                             "gemma": FakeModel([q("What is a BJT?", 5), q("Evaluate $\\int_0^1 e^{-x} dx$", 5)])}, tiebreaker="gemma")
        self.assertEqual(flash.asked, ["arbiter"])
        self.assertEqual(got[1].text, self.INF)
        self.assertEqual(self.report.second_reads[0]["result"], "settled")

    def test_a_third_way_without_the_arbiter_waits_in_unsure(self):
        got = self.run_page({"lite2": FakeModel([q("What is a BJT?", 5), q(self.A, 5)]),
                             "flash": FakeModel(error="every model's free quota for today is used up"),
                             "gemma": FakeModel([q("What is a BJT?", 5), q("Evaluate $\\int_0^1 e^{-x} dx$", 5)])}, tiebreaker="gemma")
        self.assertEqual([x.text for x in got], ["What is a BJT?"])
        [u] = self.report.unsure
        self.assertIn("read it a third way", u["error"])

    def test_a_tie_breaker_that_cannot_be_asked_leaves_it_to_the_arbiter(self):
        flash = FakeModel([q("What is a BJT?", 5), q(self.INF, 5)])
        self.run_page({"lite2": FakeModel([q("What is a BJT?", 5), q(self.A, 5)]), "flash": flash,
                       "gemma": FakeModel(error="503")}, tiebreaker="gemma")
        self.assertEqual(flash.asked, ["arbiter"])
        s = second_reading_summary(self.report.second_reads)
        self.assertEqual((s["settled"], s["voted"], s["questions_voted"]), (1, 0, 0))

    def test_the_backup_service_as_tie_breaker(self):
        gemma = FakeModel([q("What is a BJT?", 5), q(self.INF, 5)])
        with mock.patch.object(extract, "backup_provider", lambda: gemma):
            got = self.run_page({"lite2": FakeModel([q("What is a BJT?", 5), q(self.A, 5)])}, tiebreaker="backup")
        self.assertEqual(gemma.asked, ["tiebreak"])
        self.assertEqual(got[1].text, self.INF)
        with mock.patch.object(extract, "backup_provider", lambda: None):
            self.run_page({"lite2": FakeModel([q("What is a BJT?", 5), q(self.A, 5)]),
                           "flash": FakeModel(error="used up")}, tiebreaker="backup")
        self.assertIn("BACKUP_* is not set", self.report.unsure[0]["error"])

    def test_one_question_of_the_third_reading_backs_one_question(self):
        same = q("Define alpha.", 2)
        c = compare([same, q("Define beta.", 2)], [same, q("Define alpha.", 2)])
        v = vote([same, q("Define beta.", 2)], [same, q("Define alpha.", 2)], [same], c)
        self.assertEqual(v.decided, 0)  # its one "Define alpha." is the agreed question's

    def test_the_second_reader_is_never_the_model_that_read_first(self):
        self.assertEqual([x for x in ["lite2", "lite1", "lite2"] if x], ["lite2", "lite1", "lite2"])
        with mock.patch.dict(os.environ, {"SECOND_READER_ID": "lite2", "MODEL_ID": "lite1", "FALLBACK_MODEL_ID": "lite2"}):
            self.assertEqual(extract.second_reader_ids(), ["lite2", "lite1"])
        with mock.patch.dict(os.environ, {"SECOND_READER_ID": ""}):
            self.assertEqual(extract.second_reader_ids(), [])


if __name__ == "__main__":
    unittest.main()
