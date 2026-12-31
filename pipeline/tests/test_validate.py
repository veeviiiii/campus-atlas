import unittest

from pipeline import validate
from pipeline.validate import Orientation, Question, ask, parse_json, validate_items


def item(**kw):
    return {"text": "Explain the working of a He-Ne laser.", "marks": 10, "position_on_page": "top", **kw}


class FakeProvider:
    """Replies from a list, in order; a RuntimeError in the list is raised (model unreachable)."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def generate(self, prompt, images=None, step=""):
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class ParseJson(unittest.TestCase):
    def test_fences_and_stray_prose(self):
        self.assertEqual(parse_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(parse_json('Here you go: {"a": 1} hope it helps'), {"a": 1})
        with self.assertRaises(ValueError):
            parse_json("no json here")

    def test_latex_backslash_the_model_did_not_double(self):
        self.assertEqual(parse_json(r'{"t": "$A = \{1, 2\}$"}'), {"t": r"$A = \{1, 2\}$"})
        self.assertEqual(parse_json(r'{"t": "\\frac{1}{2} \{x\}", "u": "a\nb"}'), {"t": r"\frac{1}{2} \{x\}", "u": "a\nb"})


class ValidateItems(unittest.TestCase):
    def test_keeps_good_questions_and_says_why_others_fail(self):
        good, bad = validate_items(
            [item(), item(text="Too sh"), item(marks=50), item(page=3), {"text": "Missing where it sits on the page"}],
            max_marks=20,
            n_pages=2,
        )
        self.assertEqual(len(good), 1)
        self.assertIsInstance(good[0], Question)
        reasons = [why for _, why in bad]
        self.assertEqual(len(bad), 4)  # nothing silently dropped
        self.assertIn("text too short", reasons[0])
        self.assertIn("not plausible", reasons[1])
        self.assertIn("outside 1..2", reasons[2])
        self.assertIn("position_on_page", reasons[3])


class TwoSlips(unittest.TestCase):
    """Two slips behind many re-reads of a page (2-4 minutes each) are read as meant, where nothing is lost."""

    def test_marks_printed_per_part_are_added_up(self):
        for marks, total in (("1+5", 6), ("2 + 2 + 2", 6), ("2.5+2.5", 5), (" 3+4 ", 7)):
            good, bad = validate_items([item(marks=marks)], 20, 1)
            self.assertEqual((bad, good[0].marks), ([], total), marks)
        for marks in ("1+", "five", "1+five", "1 2"):  # anything else is still refused (and asked again)
            good, bad = validate_items([item(marks=marks)], 20, 1)
            self.assertEqual(len(bad), 1, marks)

    def test_parts_given_as_objects_are_their_text(self):
        parts = [{"text": "Define entropy."}, {"text": "Define enthalpy.", "marks": None, "has_table": False}, "State the second law."]
        good, bad = validate_items([item(sub_parts=parts)], 20, 1)
        self.assertEqual(bad, [])
        self.assertEqual(good[0].sub_parts, ["Define entropy.", "Define enthalpy.", "State the second law."])
        good, bad = validate_items([item(sub_parts=[{"marks": 2}])], 20, 1)  # no text: still refused
        self.assertEqual(len(bad), 1)

    def test_a_part_with_marks_or_a_table_of_its_own_is_asked_again(self):
        # a real first reply: the re-read made each of these parts a question of its own, with its marks and table
        for part in ({"text": "Draw a scatter plot of the data.", "marks": 4},
                     {"text": "Find the variance of the data.", "has_table": True, "table_markdown": "| x | f |\n|---|---|\n| 1 | 2 |"}):
            good, bad = validate_items([item(sub_parts=[part])], 20, 1)
            self.assertEqual((good, len(bad)), ([], 1), part)

    def test_added_up_marks_are_still_checked_against_the_paper(self):
        good, bad = validate_items([item(marks="10+15")], 20, 1)
        self.assertEqual(good, [])
        self.assertIn("marks 25.0 not plausible", bad[0][1])


class Ask(unittest.TestCase):
    def test_valid_first_time(self):
        value, err, retried = ask(FakeProvider('{"rotation": 180}'), "p", [], Orientation, "orient")
        self.assertEqual((value.rotation, err, retried), (180, None, False))

    def test_retries_once_with_the_error(self):
        provider = FakeProvider('{"rotation": 45}', '{"rotation": 90}')
        value, err, retried = ask(provider, "p", [], Orientation, "orient")
        self.assertEqual((value.rotation, err, retried), (90, None, True))
        self.assertIn("not valid", provider.prompts[1])

    def test_still_invalid_goes_back_with_the_error(self):
        value, err, retried = ask(FakeProvider("nope", "still nope"), "p", [], Orientation, "orient")
        self.assertIsNone(value)
        self.assertTrue(err)
        self.assertTrue(retried)

    def test_model_unreachable(self):
        value, err, retried = ask(FakeProvider(RuntimeError("503 after 5 tries")), "p", [], Orientation, "orient")
        self.assertEqual((value, retried), (None, False))
        self.assertIn("503", err)


class NoHtml(unittest.TestCase):
    """Some models write superscripts as HTML; the site shows maths, not tags."""

    def test_superscripts_and_subscripts_become_maths(self):
        from pipeline.validate import no_html
        self.assertEqual(no_html("2<sup>nd</sup> April 2026"), "2$^{\\text{nd}}$ April 2026")
        self.assertEqual(no_html("x<sup>2</sup> + H<sub>2</sub>O"), "x$^{2}$ + H$_{2}$O")
        self.assertEqual(no_html("first line<br>second<br/>third"), "first line second third")

    def test_code_that_looks_like_a_tag_is_left_alone(self):
        from pipeline.validate import no_html
        code = 'if (a<b<c) printf("%d", a+c ==b>c); <sup>unclosed'
        self.assertEqual(no_html(code), code)

    def test_applied_to_text_parts_and_table(self):
        q = Question(text="Pass the entries for 2<sup>nd</sup> April.", sub_parts=["i. 3<sup>rd</sup> May"], has_table=True,
                     table_markdown="| Date |\n|---|\n| 4<sup>th</sup> April |", position_on_page="top")
        self.assertEqual(q.text, "Pass the entries for 2$^{\\text{nd}}$ April.")
        self.assertEqual(q.sub_parts, ["i. 3$^{\\text{rd}}$ May"])
        self.assertIn("4$^{\\text{th}}$ April", q.table_markdown)


class LatexBackslash(unittest.TestCase):
    r"""A model that writes "\frac" with one backslash in JSON: read as the LaTeX it meant, not a form feed."""

    def test_commands_that_start_like_json_escapes_are_kept(self):
        got = parse_json(r'{"t": "$V(\bar{y}_n) = \left( \frac{1}{n} - \frac{1}{N} \right) S^2$, \theta \times \neq \beta"}')
        self.assertEqual(got["t"], r"$V(\bar{y}_n) = \left( \frac{1}{n} - \frac{1}{N} \right) S^2$, \theta \times \neq \beta")

    def test_real_escapes_and_doubled_backslashes_are_left_alone(self):
        got = parse_json('{"t": "line one\\nline two\\ni) part\\ttab \\\\frac{1}{2} \\"quoted\\""}')
        self.assertEqual(got["t"], 'line one\nline two\ni) part\ttab \\frac{1}{2} "quoted"')

    def test_off_for_a_pinned_pack(self):
        from pipeline import validate
        validate.REPAIR_LATEX = False
        self.addCleanup(setattr, validate, "REPAIR_LATEX", True)
        self.assertEqual(parse_json(r'{"t": "\frac"}')["t"], "\x0crac")  # as it was read before the repair


class BareList(unittest.TestCase):
    def test_questions_without_their_wrapper_are_read(self):
        value, err = validate._check('```json\n[{"text": "What is a BJT?"}]\n```', validate.Extraction, None)
        self.assertIsNone(err)
        self.assertEqual(value.questions, [{"text": "What is a BJT?"}])

    def test_only_for_questions(self):
        self.assertIsNone(validate._check("[1, 2]", validate.Belongs, None)[0])
        self.assertIsNone(validate._check('["a"]', validate.Extraction, None)[0])


if __name__ == "__main__":
    unittest.main()
