"""What the desk works out about subjects (pipeline/desk/judge.py): one subject under two names, a
subject that is not printed, one paper photographed twice. No API key, no model calls: the model is
a stand-in that returns the replies each test gives it."""

import json
import unittest

from pipeline.desk import decisions, judge, reader, suggest
from pipeline.desk.decisions import Page, Part
from pipeline.manifest import match_exam
from pipeline.tests.test_desk_suggest import COURSES, StandIn, paper, reading

IT2 = ("mtech-it-dual", 2)
SUBJECTS = {IT2: [{"id": "numerical-analysis", "name": "Numerical Analysis", "aliases": []},
                  {"id": "mathematics-ii", "name": "Mathematics II", "aliases": []}]}
KNOWN = {IT2: {"sittings": {"numerical-analysis": {("s", "mst1", "2024-25")}},
               "samples": {"numerical-analysis": ["Find a root of x^3 - x - 1 = 0 by the bisection method"]}}}
HEAD = {"course_name": "M.Tech. (IT) 5 Yrs", "semester": "II Sem"}
ROOTS = ["Find a real root of the equation x^3 - 2x - 5 = 0 using Newton-Raphson method",
         "Solve the system of equations by Gauss elimination method",
         "Evaluate the integral using Simpson's one third rule taking six intervals",
         "State and derive Lagrange's interpolation formula for unequal intervals"]
CURVES = ["Fit a straight line to the following data by the method of least squares",
          "Solve dy/dx = x + y with y(0) = 1 by Euler's method",
          "Using Runge-Kutta method of fourth order find y(0.2)"]
CPP = ["What is a constructor? Explain copy constructor with a suitable example",
       "Differentiate between function overloading and function overriding with examples",
       "Write a C++ program to demonstrate multiple inheritance",
       "Explain the use of virtual functions and pure virtual functions"]


def subjects_for(course: str, sem: int) -> list[dict]:
    return SUBJECTS.get((course, sem), [])


def known_for(course: str, sem: int) -> dict:
    return {"subjects": subjects_for(course, sem), "sittings": {}, "samples": {}, **KNOWN.get((course, sem), {})}


def page(exam="Internal Test I", subject=None, date=None, questions=(), **more) -> dict:
    return reading(("question paper", paper(exam_title=exam, subject_name=subject, date=date, questions=list(questions), **HEAD, **more)))


def section_page(section: str, subject=None, questions=CPP, date="10/03/2026") -> dict:
    """A paper whose semester line prints its class section, "II Sem (Section-B)" ("" prints none)."""
    head = {**HEAD, "semester": f"II Sem (Section-{section})" if section else HEAD["semester"]}
    return reading(("question paper", paper(exam_title="Internal Test I", subject_name=subject, date=date, questions=list(questions), **head)))


def half(subject: str, questions: list[str]) -> tuple:
    """One of two half-sheet papers on a page (reading(half(...), half(...), split="h"))."""
    return "question paper", paper(exam_title="Internal Test I", subject_name=subject, date="10/03/2026", questions=questions, **HEAD)


class Desk(unittest.TestCase):
    def before(self, desk, keys):
        return suggest.suggestions(desk, keys, COURSES, subjects_for, {}, worked=False)

    def after(self, desk, keys):
        return {k: v["parts"][0] for k, v in suggest.suggestions(desk, keys, COURSES, subjects_for, {}).items()}

    def after_page(self, desk, keys, key) -> list[dict]:
        return suggest.suggestions(desk, keys, COURSES, subjects_for, {})[key]["parts"]

    def taken(self, desk, keys, dupes=None) -> list[tuple]:
        """Every part as decisions.pieces() resolves it once each undecided page is taken as suggested: (status, the part it follows)."""
        out = suggest.suggestions(desk, keys, COURSES, subjects_for, dupes or {})
        pages = {k: Page(split=v["split"], parts=[Part(**{f: s[f] for f in Part.__dataclass_fields__ if f in s}) for s in v["parts"]]) for k, v in out.items()}
        done = decisions.Desk(pages={**pages, **{k: pg for k, pg in desk.pages.items() if any(p.status != "todo" for p in pg.parts)}})
        return [(p.decision.status, p.follows.id if p.follows else None) for p in decisions.pieces(done, keys)]

    def ask_all(self, desk, keys, replies):
        """Every open question put to a stand-in model and its answers kept, as the desk does after reading."""
        prov = StandIn(replies)
        todo = judge.waiting(desk.judged, judge.tasks(desk, keys, self.before(desk, keys), known_for))
        for t in todo:
            judge.keep(desk.judged, t, judge.judge_one(t, prov, "M.Tech. (IT) 5 Yrs"))
        return todo, prov


class ReadingGaps(unittest.TestCase):
    def test_a_roman_two_read_as_ones_and_ls_and_a_plural_are_still_a_test_number(self):
        for title, kind in (("Internal Test 1I", "mst2"), ("Internal Test lll", "mst3"), ("ll Internal Test", "mst2"),
                            ("1 internals", "mst1"), ("2 internal", "mst2"), ("Internal Test 1", "mst1")):
            self.assertEqual(match_exam(title), kind, title)
        self.assertIsNone(match_exam("11 Internal Test"))  # two digits are not a roman numeral
        self.assertIsNone(match_exam("III Semester Internal Test"))  # a semester, not a test number

    def test_a_date_with_a_two_digit_year_needs_its_day(self):
        self.assertEqual(suggest.parse_date("26Feb24"), "2024-02")
        self.assertEqual(suggest.parse_date("26 Feb 24"), "2024-02")
        self.assertEqual(suggest.parse_date("26Feb2024"), "2024-02")
        self.assertEqual(suggest.parse_date("5-Mar-23"), "2023-03")
        self.assertIsNone(suggest.parse_date("Feb 24"))  # the 24th of February, of a year not printed

    def test_the_reading_keeps_how_the_questions_begin(self):
        p = reader.PaperRead(questions=["  What is   a constructor? ", "", 7, None, "x" * 500] + [f"Question {i}" for i in range(20)])
        self.assertEqual(p.questions[0], "What is a constructor?")
        self.assertEqual((len(p.questions), len(p.questions[2])), (reader.QUESTIONS, reader.QUESTION_CHARS))
        self.assertEqual(reader.PaperRead(questions=None).questions, [])  # a model that sends null is not an error
        self.assertIn('"questions"', reader.READ_PROMPT)


class Names(Desk):
    def test_printed_variants_of_one_name_have_one_key(self):
        same = ["Mathematics II", "Maths-II", "MATHEMATICS - 2", "IT-201: Mathematics II", "IT – 201A (Mathematics-II)"]
        self.assertEqual({judge.name_key(n) for n in same}, {"mathematic 2"})
        for a, b in (("Data Structures", "Data structure"), ("Digital Computer Organisation", "Digital Computer Organizations"),
                     ("Data & Computer Communications", "Data and Computer Communication")):
            self.assertEqual(judge.name_key(a), judge.name_key(b))
        self.assertNotEqual(judge.name_key("Programming in C"), judge.name_key("Programming in C++"))
        self.assertNotEqual(judge.name_key("Mathematics II"), judge.name_key("Mathematics III"))
        self.assertTrue(judge.series_clash("Mathematics II", "Maths-III"))
        self.assertFalse(judge.series_clash("Numerical Analysis", "Numerical Methods"))
        self.assertFalse(judge.series_clash("Mathematics", "Mathematics II"))  # one of them prints no number

    def test_another_spelling_of_a_subject_is_that_subject_without_asking(self):
        desk = decisions.Desk(reads={"a.pdf#1": page(subject="Maths-II (IT-201)", date="12/03/2025")})
        s = self.after(desk, ["a.pdf#1"])["a.pdf#1"]
        self.assertEqual((s["subject"], s["new_subject"], s["sure"]), ("mathematics-ii", "", True))
        self.assertEqual(judge.tasks(desk, ["a.pdf#1"], self.before(desk, ["a.pdf#1"]), known_for), [])

    def test_a_new_name_is_asked_about_once_and_joins_the_subject_the_model_names(self):
        keys = ["a.pdf#1", "a.pdf#2"]
        desk = decisions.Desk(reads={"a.pdf#1": page(subject="Numerical Methods", date="10/03/2026", questions=ROOTS),
                                     "a.pdf#2": page("Internal Test II", subject="Numerical Methods", date="20/04/2026", questions=CURVES)})
        self.assertEqual(self.after(desk, keys)["a.pdf#1"]["new_subject"], "Numerical Methods")  # before asking: a new subject

        todo, prov = self.ask_all(desk, keys, lambda prompt: json.dumps({"same_as": 1, "reason": "both are numerical methods for roots and integration"}))
        self.assertEqual([(t["kind"], t["name"], [c.label for c in t["cands"]]) for t in todo], [("name", "Numerical Methods", ["Numerical Analysis", "Mathematics II"])])
        self.assertEqual(prov.seen, [[]])  # asked once for both papers, in words only: no picture
        for k in keys:
            s = self.after(desk, keys)[k]
            self.assertEqual((s["subject"], s["new_subject"], s["alias"], s["worked"]), ("numerical-analysis", "", "Numerical Methods", "name"))
            self.assertEqual((s["sure"], s["likely"], s["status"]), (False, True, "use"))  # not what is printed: likely, with a note
            self.assertIn('"Numerical Methods" taken as "Numerical Analysis" under another name (both are numerical methods for roots and integration)', s["notes"])
        self.assertEqual(judge.waiting(desk.judged, judge.tasks(desk, keys, self.before(desk, keys), known_for)), [])  # not asked twice
        # the answer is kept with the decisions, and saving the page's state does not lose it
        self.assertEqual(decisions.from_dict(decisions.to_dict(desk)).judged, desk.judged)

    def test_the_question_shows_the_evidence_and_leaves_out_what_cannot_be_the_same(self):
        desk = decisions.Desk(reads={"a.pdf#1": page(subject="Numerical Methods", date="10/03/2026", questions=ROOTS)})
        [t] = judge.tasks(desk, ["a.pdf#1"], self.before(desk, ["a.pdf#1"]), known_for)
        asked = []
        judge.judge_one(t, StandIn(lambda prompt: asked.append(prompt) or '{"same_as": null}'), "M.Tech. (IT) 5 Yrs")
        self.assertIn('prints its subject as: "Numerical Methods"', asked[0])
        self.assertIn("Find a real root of the equation", asked[0])  # how its own questions begin
        self.assertIn('1. "Numerical Analysis" — its papers ask: Find a root of x^3 - x - 1 = 0 by the bisection method', asked[0])
        self.assertIn('2. "Mathematics II"\n', asked[0])  # a subject with no paper to show is still a choice

    def test_two_names_with_a_paper_in_one_sitting_are_never_one_subject(self):
        # Numerical Analysis already has its MST-1 of 2024-25 in the manifest: a second paper of that sitting is another subject.
        desk = decisions.Desk(reads={"a.pdf#1": page(subject="Numerical Methods", date="12/03/2025", questions=ROOTS)})
        [t] = judge.tasks(desk, ["a.pdf#1"], self.before(desk, ["a.pdf#1"]), known_for)
        self.assertEqual([c.label for c in t["cands"]], ["Mathematics II"])
        # ... and so are two names printed in one file for the same test
        keys = ["b.pdf#1", "b.pdf#2"]
        desk = decisions.Desk(reads={"b.pdf#1": page(subject="Operating Systems"), "b.pdf#2": page(subject="System Software")})
        for t in judge.tasks(desk, keys, self.before(desk, keys), known_for):
            self.assertNotIn(t["name"], [c.label for c in t["cands"]])
            self.assertTrue({c.label for c in t["cands"]} <= {"Numerical Analysis", "Mathematics II"})

    def test_parts_of_a_series_are_not_even_asked_about(self):
        keys = ["2025.pdf#1", "2026.pdf#1"]
        desk = decisions.Desk(reads={"2025.pdf#1": page(subject="Applied Chemistry I", date="10/03/2025"),
                                     "2026.pdf#1": page(subject="Applied Chemistry II", date="11/03/2026")})
        todo = judge.tasks(desk, keys, self.before(desk, keys), known_for)
        # Part I has no choice left (Mathematics II carries another number, Numerical Analysis sat that test): nothing is asked.
        # Part II may be another name of a subject the semester has, but never of part I.
        self.assertEqual([(t["name"], [c.label for c in t["cands"]]) for t in todo], [("Applied Chemistry II", ["Numerical Analysis", "Mathematics II"])])

    def test_two_new_names_of_one_subject_become_one_subject_named_as_the_first(self):
        keys = ["2025.pdf#1", "2026.pdf#1"]
        desk = decisions.Desk(reads={"2025.pdf#1": page(subject="C++ Programming", date="10/03/2025", questions=CPP),
                                     "2026.pdf#1": page(subject="Programming with C++ (IT-205)", date="11/03/2026", questions=CPP[::-1])})
        todo, _ = self.ask_all(desk, keys, lambda prompt: json.dumps(
            {"same_as": 1 + [line.split('"')[1] for line in prompt.splitlines() if line[:2] in ("1.", "2.", "3.")].index(
                "Programming with C++" if 'as: "C++ Programming"' in prompt else "C++ Programming"), "reason": "the same language course"}))
        self.assertEqual(sorted(t["name"] for t in todo), ["C++ Programming", "Programming with C++"])
        first, second = (self.after(desk, keys)[k] for k in keys)
        self.assertEqual((first["new_subject"], first["alias"]), ("C++ Programming", ""))  # the first name printed stays the name
        self.assertEqual((second["new_subject"], second["alias"], second["worked"]), ("C++ Programming", "Programming with C++ (IT-205)", "name"))
        self.assertFalse(second["likely"])  # accepting adds a subject: the maintainer looks at it

    def test_no_and_a_failed_answer_change_nothing_and_a_failed_one_is_asked_again(self):
        desk = decisions.Desk(reads={"a.pdf#1": page(subject="Numerical Methods", date="10/03/2026", questions=ROOTS)})
        self.ask_all(desk, ["a.pdf#1"], lambda prompt: '{"same_as": null, "reason": "not sure"}')
        self.assertEqual(self.after(desk, ["a.pdf#1"])["a.pdf#1"]["new_subject"], "Numerical Methods")
        self.assertEqual(judge.waiting(desk.judged, judge.tasks(desk, ["a.pdf#1"], self.before(desk, ["a.pdf#1"]), known_for)), [])

        desk.judged = {}
        _, prov = self.ask_all(desk, ["a.pdf#1"], lambda prompt: '{"same_as": 9}')  # no such choice, twice (the retry)
        kept = desk.judged["names"]["mtech-it-dual/2"][judge.name_key("Numerical Methods")]
        self.assertEqual((kept["to"], len(prov.seen)), ("", 2))
        self.assertIn("1 to 2", kept["error"])
        self.assertEqual(self.after(desk, ["a.pdf#1"])["a.pdf#1"]["new_subject"], "Numerical Methods")
        self.assertEqual(len(judge.waiting(desk.judged, judge.tasks(desk, ["a.pdf#1"], self.before(desk, ["a.pdf#1"]), known_for))), 1)


class SubjectNotPrinted(Desk):
    def test_a_paper_with_no_subject_gets_the_one_its_questions_are_about(self):
        keys = ["a.pdf#1", "a.pdf#2"]
        desk = decisions.Desk(reads={"a.pdf#1": page(subject="Mathematics II", date="10/03/2026"),
                                     "a.pdf#2": page(date="11/03/2026", questions=ROOTS)})
        held = self.after(desk, keys)["a.pdf#2"]
        self.assertEqual((held["status"], held["reason"]), ("held", "no subject"))

        asked = []
        todo, prov = self.ask_all(desk, keys, lambda prompt: asked.append(prompt) or '{"subject": 1, "reason": "root finding and interpolation"}')
        self.assertEqual([(t["kind"], t["id"]) for t in todo], [("subject", "a.pdf#2:0")])
        self.assertIn("does not print its subject", asked[0])
        self.assertIn("- Find a real root of the equation", asked[0])
        # Mathematics II has its paper of this test in the same file: it is not a choice
        self.assertEqual([c.label for c in todo[0]["cands"]], ["Numerical Analysis"])
        s = self.after(desk, keys)["a.pdf#2"]
        self.assertEqual((s["status"], s["reason"], s["subject"], s["worked"], s["likely"], s["sure"]), ("use", "", "numerical-analysis", "questions", True, False))
        self.assertIn('no subject printed: "Numerical Analysis" worked out from the questions (root finding and interpolation)', s["notes"])

    def test_what_else_is_missing_still_holds_the_paper_back(self):
        desk = decisions.Desk(reads={"a.pdf#1": page(questions=ROOTS)})  # no subject and no year
        self.ask_all(desk, ["a.pdf#1"], lambda prompt: '{"subject": 1, "reason": "numerical methods"}')
        s = self.after(desk, ["a.pdf#1"])["a.pdf#1"]
        self.assertEqual((s["status"], s["reason"], s["subject"], s["likely"]), ("held", "no year", "numerical-analysis", False))

    def test_too_few_questions_or_no_answer_leave_it_held(self):
        desk = decisions.Desk(reads={"a.pdf#1": page(date="11/03/2026", questions=ROOTS[:1])})
        self.assertEqual(judge.tasks(desk, ["a.pdf#1"], self.before(desk, ["a.pdf#1"]), known_for), [])
        desk = decisions.Desk(reads={"a.pdf#1": page(date="11/03/2026", questions=ROOTS)})
        self.ask_all(desk, ["a.pdf#1"], lambda prompt: '{"subject": null, "reason": "could be either"}')
        self.assertEqual(self.after(desk, ["a.pdf#1"])["a.pdf#1"]["reason"], "no subject")

    def test_a_decided_page_counts_as_its_decision(self):
        # The maintainer put page 1 in Numerical Analysis: the paper without a subject in the same test is not that one.
        keys = ["a.pdf#1", "a.pdf#2"]
        desk = decisions.Desk(reads={"a.pdf#1": page(subject="NM", date="10/03/2026"), "a.pdf#2": page(date="10/03/2026", questions=ROOTS)},
                              pages={"a.pdf#1": Page(parts=[Part(status="use", course="mtech-it-dual", semester=2, subject="numerical-analysis",
                                                                 kind="mst1", session="2025-26")])})
        [t] = judge.tasks(desk, keys, self.before(desk, keys), known_for)
        self.assertEqual((t["kind"], [c.label for c in t["cands"]]), ("subject", ["Mathematics II"]))


class Copies(Desk):
    def test_questions_that_begin_the_same_are_one_paper(self):
        blurred = [q.replace("the", "thc", 1).upper() for q in CPP]  # a second photo, read a little differently
        self.assertTrue(judge.same_questions(CPP, blurred))
        self.assertTrue(judge.same_questions(CPP[:3], CPP))  # one photo cut the last question off
        self.assertFalse(judge.same_questions(CPP, ROOTS))
        self.assertFalse(judge.same_questions(CPP[:2], CPP[:2]))  # too few to tell
        self.assertFalse(judge.same_questions(CPP[:1] + ROOTS, CPP))  # one shared question is not a copy

    def test_the_copy_that_prints_the_year_is_kept(self):
        keys = ["one.pdf#1", "two.pdf#1"]
        desk = decisions.Desk(reads={"one.pdf#1": page(subject="Mathematics II", questions=CPP),
                                     "two.pdf#1": page(subject="Mathematics II", date="10/03/2026", questions=CPP)})
        out = suggest.suggestions(desk, keys, COURSES, subjects_for, {})
        first, second = out["one.pdf#1"]["parts"][0], out["two.pdf#1"]["parts"][0]
        self.assertEqual((first["status"], first["reason"], first["sure"]), ("skip", "duplicate", False))  # one prints no year: checked by eye
        self.assertIn('its questions begin the same way as those of "two.pdf" page 1', first["notes"][0])
        self.assertEqual(out["one.pdf#1"]["duplicate"]["of"], "two.pdf#1")  # "Show the other copy"
        self.assertEqual((second["status"], second["session"]), ("use", "2025-26"))

    def test_two_copies_that_print_no_year_are_one_paper_but_not_sure(self):
        keys = ["one.pdf#1", "two.pdf#1"]
        desk = decisions.Desk(reads={"one.pdf#1": page(subject="Mathematics II", questions=CPP),
                                     "two.pdf#1": page(subject="Mathematics II", questions=CPP)})
        out = suggest.suggestions(desk, keys, COURSES, subjects_for, {})
        first, second = out["one.pdf#1"]["parts"][0], out["two.pdf#1"]["parts"][0]
        self.assertEqual((first["status"], first["session"]), ("use", "undated"))  # No year printed is not a year
        self.assertEqual((second["status"], second["reason"], second["sure"]), ("skip", "second photo", False))  # right after it
        self.assertIn("(or set again in a year one of them does not print: check)", second["notes"][0])

    def test_two_copies_that_print_the_same_year_are_sure_and_the_first_is_kept(self):
        keys = ["one.pdf#1", "one.pdf#2", "two.pdf#1", "two.pdf#2"]
        more = reading(("question paper", paper(has_header=False)))
        desk = decisions.Desk(reads={"one.pdf#1": page(subject="Mathematics II", date="10/03/2026", questions=CPP), "one.pdf#2": more,
                                     "two.pdf#1": page(subject="Mathematics II", date="10/03/2026", questions=CPP), "two.pdf#2": more})
        after = self.after(desk, keys)
        self.assertEqual([(after[k]["status"], after[k]["continues"]) for k in keys[:2]], [("use", False), ("use", True)])
        self.assertEqual((after["two.pdf#1"]["status"], after["two.pdf#1"]["reason"], after["two.pdf#1"]["sure"]), ("skip", "duplicate", True))
        self.assertIn("one paper photographed twice", after["two.pdf#1"]["notes"][0])
        # the page that continues the copy keeps Continues and goes with it (skipped), so Write can point it out
        self.assertEqual((after["two.pdf#2"]["status"], after["two.pdf#2"]["continues"]), ("use", True))
        self.assertIn("continues a copy (duplicate), so it is skipped with it: check it belongs to that copy", after["two.pdf#2"]["notes"])
        self.assertFalse(after["two.pdf#2"]["sure"])
        self.assertEqual(self.taken(desk, keys), [("use", None), ("use", "one.pdf#1:0"), ("skip", None), ("skip", "two.pdf#1:0")])

    def test_a_copy_right_after_the_page_it_copies_is_a_second_photo(self):
        """The page after it is that paper's next page, whichever photo it was taken with: it is not skipped."""
        keys = ["one.pdf#1", "two.pdf#1", "two.pdf#2"]
        desk = decisions.Desk(reads={"one.pdf#1": page(subject="Mathematics II", date="10/03/2026", questions=CPP),
                                     "two.pdf#1": page(subject="Mathematics II", date="10/03/2026", questions=CPP),
                                     "two.pdf#2": reading(("question paper", paper(has_header=False)))})
        after = self.after(desk, keys)
        self.assertEqual((after["two.pdf#1"]["status"], after["two.pdf#1"]["reason"], after["two.pdf#1"]["sure"]), ("skip", "second photo", True))
        self.assertIn('its questions begin the same way as those of "one.pdf" page 1: a second photo of it, so the paper\'s next page still '
                      "goes with that paper", after["two.pdf#1"]["notes"])
        self.assertEqual((after["two.pdf#2"]["status"], after["two.pdf#2"]["continues"], after["two.pdf#2"]["sure"]), ("use", True, False))
        self.assertIn("comes after a second photo, so it goes on with the paper before it: check it is that paper's next page", after["two.pdf#2"]["notes"])  # the copy may be matched wrongly: you check
        self.assertEqual(self.taken(desk, keys), [("use", None), ("skip", None), ("use", "one.pdf#1:0")])  # it goes with page 1's paper

    def test_more_photos_of_a_page_with_others_between_are_second_photos(self):
        first = page(subject="Mathematics II", date="10/03/2026", questions=CPP)
        more = reading(("question paper", paper(has_header=False)))
        keys = [f"p.pdf#{n}" for n in range(1, 6)]
        # a third photo found by its questions; one after a copy found by its picture; one found by its picture
        # after a retake found by its questions; one after an answer sheet
        for reads, dupes in (({"p.pdf#2": first, "p.pdf#3": first, "p.pdf#4": first}, {}),
                             ({"p.pdf#3": first, "p.pdf#4": first}, {"p.pdf#2": {"label": '"p.pdf" page 1 in this folder', "of": "p.pdf#1"}}),
                             ({"p.pdf#2": first, "p.pdf#4": first}, {"p.pdf#3": {"label": '"p.pdf" page 1 in this folder', "of": "p.pdf#1"}}),
                             ({"p.pdf#2": reading(("answer sheet", None)), "p.pdf#3": first, "p.pdf#4": first}, {})):
            desk = decisions.Desk(reads={"p.pdf#1": first, **reads, "p.pdf#5": more})
            out = suggest.suggestions(desk, keys, COURSES, subjects_for, dupes)
            self.assertEqual([out[k]["parts"][0]["reason"] for k in keys[1:4]][-2:], ["second photo"] * 2, dupes or reads["p.pdf#2"])
            self.assertEqual(self.taken(desk, keys, dupes)[-1], ("use", "p.pdf#1:0"), dupes or reads["p.pdf#2"])

    def test_both_halves_of_a_split_page_photographed_again_are_second_photos(self):
        """Two half-sheet papers on one page, the page photographed again, then the lower paper's next page."""
        two = reading(half("Mathematics II", CPP), half("NM", ROOTS), split="h")
        keys = ["s.pdf#1", "s.pdf#2", "s.pdf#3"]
        desk = decisions.Desk(reads={"s.pdf#1": two, "s.pdf#2": two, "s.pdf#3": reading(("question paper", paper(has_header=False)))})
        out = suggest.suggestions(desk, keys, COURSES, subjects_for, {})
        self.assertEqual([(s["status"], s["reason"]) for s in out["s.pdf#2"]["parts"]], [("skip", "second photo")] * 2)
        self.assertEqual(self.taken(desk, keys)[-1], ("use", "s.pdf#1:1"))

    def test_a_photo_the_maintainer_skipped_is_never_the_copy_kept(self):
        """Page 1's first photo skipped (blurred): the retake after it is the one to use, and page 2 goes with it."""
        first = page(subject="Mathematics II", date="10/03/2026", questions=CPP)
        keys = ["p.pdf#1", "p.pdf#2", "p.pdf#3"]
        desk = decisions.Desk(reads={"p.pdf#1": first, "p.pdf#2": first, "p.pdf#3": reading(("question paper", paper(has_header=False)))},
                              pages={"p.pdf#1": Page(parts=[Part(status="skip", reason="blurred")])})
        self.assertEqual(self.after(desk, keys)["p.pdf#2"]["status"], "use")
        self.assertEqual(self.taken(desk, keys), [("skip", None), ("use", None), ("use", "p.pdf#2:0")])

    def test_one_half_of_a_split_page_photographed_again_is_a_copy(self):
        """Only the upper paper retaken: the next page may go on with either paper, so it is skipped with the copy, and Write says so."""
        keys = ["s.pdf#1", "s.pdf#2", "s.pdf#3"]
        desk = decisions.Desk(reads={"s.pdf#1": reading(half("Mathematics II", CPP), half("NM", ROOTS), split="h"),
                                     "s.pdf#2": reading(half("Mathematics II", CPP)), "s.pdf#3": reading(("question paper", paper(has_header=False)))})
        s = self.after(desk, keys)["s.pdf#2"]
        self.assertEqual((s["status"], s["reason"]), ("skip", "duplicate"))
        self.assertEqual(self.taken(desk, keys)[-1], ("skip", "s.pdf#2:0"))

    def test_a_page_decided_between_a_page_and_its_copy_is_taken_as_decided(self):
        """What the maintainer decided wins over what is suggested for that page: a paper of its own (a
        look-alike) or a copy between, and the page after the copy is skipped with it; a second photo between
        is passed over."""
        keys = [f"p.pdf#{n}" for n in range(1, 5)]
        like = {"label": '"p.pdf" page 1 in this folder', "of": "p.pdf#1"}
        dupes = {"p.pdf#2": like, "p.pdf#3": like}
        for between, then in ((Part(status="use", subject="numerical-analysis", kind="mst1", session="2025-26"), ("skip", "p.pdf#3:0")),
                              (Part(status="skip", reason="duplicate"), ("skip", "p.pdf#3:0")),
                              (Part(status="skip", reason="second photo"), ("use", "p.pdf#1:0"))):
            desk = decisions.Desk(reads={"p.pdf#1": page(subject="Mathematics II", date="10/03/2026", questions=CPP),
                                         "p.pdf#4": reading(("question paper", paper(has_header=False)))},
                                  pages={"p.pdf#2": Page(parts=[between])})
            out = suggest.suggestions(desk, keys, COURSES, subjects_for, dupes)
            self.assertEqual(out["p.pdf#3"]["parts"][0]["reason"], "duplicate" if then[0] == "skip" else "second photo", between)
            self.assertEqual(self.taken(desk, keys, dupes)[-1], then, between)

    def test_another_photo_of_a_page_skipped_as_a_copy_is_a_copy_too(self):
        """Found by its questions as by its picture: skipped with it. A page skipped as no paper is not matched
        (an answer sheet may copy out the questions), and one skipped for a reason of the maintainer's own
        (blurred) lets the other photo be the one kept."""
        first = page(subject="Mathematics II", date="10/03/2026", questions=CPP)
        keys = ["p.pdf#1", "p.pdf#2", "p.pdf#3"]
        for reason, then, last in (("duplicate", "second photo", ("skip", "p.pdf#1:0")), ("second photo", "second photo", None),
                                   ("answer sheet", "", ("use", "p.pdf#2:0")), ("not a question paper", "", ("use", "p.pdf#2:0")),
                                   ("blurred", "", ("use", "p.pdf#2:0"))):
            desk = decisions.Desk(reads={"p.pdf#1": first, "p.pdf#2": first, "p.pdf#3": reading(("question paper", paper(has_header=False)))},
                                  pages={"p.pdf#1": Page(parts=[Part(status="skip", reason=reason)])})
            s = self.after(desk, keys)["p.pdf#2"]
            self.assertEqual((s["status"], s["reason"]), ("skip" if then else "use", then), reason)
            if last:
                self.assertEqual(self.taken(desk, keys)[-1], last, reason)

    def test_a_paper_that_asks_what_a_page_of_no_paper_copied_out_is_kept(self):
        """An answer sheet (or an assignment) that copies out a paper's questions, skipped as no paper, then
        another paper, then that paper: it is kept, and its next page goes with it."""
        keys = ["a.pdf#1", "z.pdf#1", "m.pdf#1", "m.pdf#2"]
        for reason in ("not a question paper", "answer sheet"):
            desk = decisions.Desk(reads={"a.pdf#1": page(exam="Assignment 1", subject="Mathematics II", date="10/03/2026", questions=CPP),
                                         "z.pdf#1": page(subject="NM", date="10/03/2026", questions=ROOTS),
                                         "m.pdf#1": page(subject="Mathematics II", date="10/03/2026", questions=CPP),
                                         "m.pdf#2": reading(("question paper", paper(has_header=False)))},
                                  pages={"a.pdf#1": Page(parts=[Part(status="skip", reason=reason)])})
            self.assertEqual(self.after(desk, keys)["m.pdf#1"]["status"], "use", reason)
            self.assertEqual(self.taken(desk, keys)[-1], ("use", "m.pdf#1:0"), reason)

    def test_a_copy_of_a_page_of_no_paper_is_no_paper_wherever_it_is(self):
        """An answer sheet, a paper, the answer sheet again, the paper's next page: that page goes on with the paper."""
        keys = [f"p.pdf#{n}" for n in range(1, 5)]
        dupes = {"p.pdf#3": {"label": '"p.pdf" page 1 in this folder', "of": "p.pdf#1"}}
        for one in (Page(parts=[Part(status="skip", reason="answer sheet")]), None):  # decided, or only suggested
            desk = decisions.Desk(reads={"p.pdf#1": reading(("answer sheet", None)), "p.pdf#2": page(subject="Mathematics II", date="10/03/2026", questions=CPP),
                                         "p.pdf#4": reading(("question paper", paper(has_header=False)))},
                                  pages={"p.pdf#1": one} if one else {})
            out = suggest.suggestions(desk, keys, COURSES, subjects_for, dupes)
            self.assertEqual((out["p.pdf#3"]["parts"][0]["status"], out["p.pdf#3"]["parts"][0]["reason"]), ("skip", "answer sheet"), one)
            self.assertEqual(self.taken(desk, keys, dupes)[-1], ("use", "p.pdf#2:0"), one)

    def test_a_retake_of_a_page_the_maintainer_did_not_split_follows_its_one_paper(self):
        """The reading split page 1 in two; the maintainer made it one paper. Its retake, read split the same way, is a second photo."""
        two = reading(half("Mathematics II", CPP), half("NM", ROOTS), split="h")
        keys = ["s.pdf#1", "s.pdf#2", "s.pdf#3"]
        desk = decisions.Desk(reads={"s.pdf#1": two, "s.pdf#2": two, "s.pdf#3": reading(("question paper", paper(has_header=False)))},
                              pages={"s.pdf#1": Page(parts=[Part(status="use", subject="mathematics-ii", kind="mst1", session="2025-26")])})
        self.assertEqual([s["reason"] for s in self.after_page(desk, keys, "s.pdf#2")], ["second photo"] * 2)
        self.assertEqual(self.taken(desk, keys)[-1], ("use", "s.pdf#1:0"))

    def test_the_same_questions_in_two_printed_years_are_two_papers(self):
        keys = ["one.pdf#1", "two.pdf#1"]
        desk = decisions.Desk(reads={"one.pdf#1": page(subject="Mathematics II", date="10/03/2025", questions=CPP),
                                     "two.pdf#1": page(subject="Mathematics II", date="10/03/2026", questions=CPP)})
        after = self.after(desk, keys)
        self.assertEqual([after[k]["status"] for k in keys], ["use", "use"])
        self.assertIn("set again in another year", after["two.pdf#1"]["notes"][-1])

    def test_a_decided_page_is_never_the_one_suggested_away(self):
        keys = ["one.pdf#1", "two.pdf#1"]
        desk = decisions.Desk(reads={"one.pdf#1": page(subject="Mathematics II", questions=CPP),
                                     "two.pdf#1": page(subject="Mathematics II", date="10/03/2026", questions=CPP)},
                              pages={"one.pdf#1": Page(parts=[Part(status="use", course="mtech-it-dual", semester=2, subject="mathematics-ii",
                                                                   kind="mst1", session="2025-26")])})
        after = self.after(desk, keys)
        self.assertEqual((after["two.pdf#1"]["status"], after["two.pdf#1"]["reason"]), ("skip", "second photo"))


class ClassSections(Desk):
    """A sitting with a paper per class section: each section's paper is its own place in the sitting."""

    def test_one_sitting_unless_both_sections_are_known_and_differ(self):
        a, b, none = ("s", "end", "2024-25", "A"), ("s", "end", "2024-25", "B"), ("s", "end", "2024-25", "")
        self.assertFalse(judge.same_sitting({a}, {b}))
        self.assertTrue(all(judge.same_sitting({x}, {y}) for x, y in ((a, a), (a, none), (none, b), (none, none))))
        self.assertFalse(judge.same_sitting({a}, {("s", "mst1", "2024-25", "A")}))
        self.assertEqual(judge.sitting(("s", "end", "2024-25")), none)  # one given without a section
        self.assertEqual(judge.Seen(id="x", key="f.pdf#1", source="f.pdf", kind="end", session="2024-25", class_section="B").sittings(),
                         {("f", "f.pdf", "end", "B"), ("s", "end", "2024-25", "B")})

    def test_a_subject_with_a_section_a_paper_can_be_the_section_b_papers_subject(self):
        def known(course, sem):  # Numerical Analysis has its Section A paper of MST-1 2025-26 in the manifest
            return {**known_for(course, sem), "sittings": {"numerical-analysis": {("s", "mst1", "2025-26", "A")}}}

        for section, cands in (("B", ["Numerical Analysis", "Mathematics II"]), ("A", ["Mathematics II"]), ("", ["Mathematics II"])):
            desk = decisions.Desk(reads={"a.pdf#1": section_page(section, questions=ROOTS)})
            [t] = judge.tasks(desk, ["a.pdf#1"], self.before(desk, ["a.pdf#1"]), known)
            self.assertEqual([c.label for c in t["cands"]], cands, section)

    def test_a_decided_section_a_paper_in_the_same_file_leaves_its_subject_a_choice(self):
        keys = ["a.pdf#1", "a.pdf#2"]
        for decided, cands in (("A", ["Numerical Analysis", "Mathematics II"]), ("", ["Mathematics II"])):  # no section is a decision too
            desk = decisions.Desk(reads={"a.pdf#1": section_page("A", subject="NM"), "a.pdf#2": section_page("B", questions=ROOTS)},
                                  pages={"a.pdf#1": Page(parts=[Part(status="use", course="mtech-it-dual", semester=2, subject="numerical-analysis",
                                                                     kind="mst1", session="2025-26", class_section=decided)])})
            [t] = judge.tasks(desk, keys, self.before(desk, keys), known_for)
            self.assertEqual((t["id"], [c.label for c in t["cands"]]), ("a.pdf#2:0", cands), decided)

    def test_papers_of_two_sections_are_not_one_paper_photographed_twice(self):
        keys = ["one.pdf#1", "two.pdf#1", "three.pdf#1"]
        desk = decisions.Desk(reads={"one.pdf#1": section_page("A", subject="Mathematics II"), "two.pdf#1": section_page("B", subject="Mathematics II"),
                                     "three.pdf#1": section_page("B", subject="Mathematics II")})
        after = self.after(desk, keys)
        self.assertEqual([(after[k]["status"], after[k]["class_section"]) for k in keys], [("use", "A"), ("use", "B"), ("skip", "B")])
        self.assertIn('the same questions as "one.pdf" page 1, which is Section A: another class section\'s paper, so both are kept', after["two.pdf#1"]["notes"])
        self.assertIn('its questions begin the same way as those of "two.pdf" page 1', after["three.pdf#1"]["notes"][0])  # the B paper twice
        for a, b in (("B", "B"), ("A", "")):  # the same section, or a section known on one only: one paper twice, as before
            desk = decisions.Desk(reads={"one.pdf#1": section_page(a, subject="Mathematics II"), "two.pdf#1": section_page(b, subject="Mathematics II")})
            after = self.after(desk, keys[:2])
            self.assertEqual((after["two.pdf#1"]["status"], after["two.pdf#1"]["reason"]), ("skip", "second photo"), (a, b))  # right after it
        # a decided page's section counts: the maintainer set Section A on a page that prints none
        desk = decisions.Desk(reads={"one.pdf#1": section_page("", subject="Mathematics II"), "two.pdf#1": section_page("B", subject="Mathematics II")},
                              pages={"one.pdf#1": Page(parts=[Part(status="use", course="mtech-it-dual", semester=2, subject="mathematics-ii",
                                                                   kind="mst1", session="2025-26", class_section="A")])})
        self.assertEqual(self.after(desk, keys[:2])["two.pdf#1"]["status"], "use")

    def test_a_skipped_photo_of_one_sections_paper_does_not_take_the_other_sections(self):
        """Section A's paper, a second photo of it skipped (its section line not read, or read), then Section B's
        paper, which asks much the same: B is kept, and its next page goes with it."""
        keys = ["a.pdf#1", "a.pdf#2", "b.pdf#1", "b.pdf#2"]
        for again, one in ((section_page("", "Mathematics II"), Page(parts=[Part(status="use", subject="mathematics-ii", kind="mst1", session="2025-26",
                                                                class_section="A")])),
                           (section_page("A", "Mathematics II"), Page(parts=[Part(status="use", subject="mathematics-ii", kind="mst1", session="2025-26",
                                                                 class_section="A")])),
                           (section_page("", "Mathematics II"), None)):
            pages = {"a.pdf#2": Page(parts=[Part(status="skip", reason="duplicate")]), **({"a.pdf#1": one} if one else {})}
            desk = decisions.Desk(reads={"a.pdf#1": section_page("A", "Mathematics II"), "a.pdf#2": again, "b.pdf#1": section_page("B", "Mathematics II"),
                                         "b.pdf#2": reading(("question paper", paper(has_header=False)))}, pages=pages)
            self.assertEqual(self.after(desk, keys)["b.pdf#1"]["status"], "use", (again, one))
            self.assertEqual(self.taken(desk, keys)[-1], ("use", "b.pdf#1:0"), (again, one))

    def test_the_page_after_a_copy_is_never_sure(self):
        """A copy may be matched wrongly: Section B's one-page paper, then Section A's page 1 (its section line
        not read), then A's page 2. Page 1 is taken for a second photo of B's; page 2 is left for the maintainer."""
        keys = ["p.pdf#1", "p.pdf#2", "p.pdf#3"]
        desk = decisions.Desk(reads={"p.pdf#1": section_page("B", "Mathematics II"), "p.pdf#2": section_page("", "Mathematics II"),
                                     "p.pdf#3": reading(("question paper", paper(has_header=False)))})
        after = self.after(desk, keys)
        self.assertEqual(after["p.pdf#2"]["reason"], "second photo")
        self.assertEqual({k: after["p.pdf#3"][k] for k in ("status", "continues", "sure", "likely")},
                         {"status": "use", "continues": True, "sure": False, "likely": False})  # not taken by "Accept all sure pages"
        for skip in ("second photo", "duplicate"):  # the same after a page the maintainer skipped as a copy
            desk.pages = {"p.pdf#2": Page(parts=[Part(status="skip", reason=skip)])}
            self.assertFalse(self.after(desk, keys)["p.pdf#3"]["sure"], skip)

    def test_later_pages_of_two_sections_papers_that_ask_the_same_are_both_kept(self):
        keys = ["a.pdf#1", "a.pdf#2", "b.pdf#1", "b.pdf#2", "b.pdf#3"]

        def reads(a: str, b: str) -> dict:  # two papers of one subject: other questions on page 1, the same on page 2
            more = reading(("question paper", paper(has_header=False, questions=CPP)))
            return {"a.pdf#1": section_page(a, subject="Mathematics II", questions=ROOTS), "a.pdf#2": more,
                    "b.pdf#1": section_page(b, subject="Mathematics II", questions=CURVES), "b.pdf#2": more,
                    "b.pdf#3": reading(("question paper", paper(has_header=False)))}

        after = self.after(decisions.Desk(reads=reads("A", "B")), keys)
        self.assertEqual([after[k]["status"] for k in keys], ["use"] * 5)
        self.assertIn('the same questions as "a.pdf" page 2, which is Section A: another class section\'s paper, so both are kept', after["b.pdf#2"]["notes"])
        # with no section on either: one paper twice, as before, and the page after the copy goes with it
        after = self.after(decisions.Desk(reads=reads("", "")), keys)
        self.assertEqual([after[k]["status"] for k in keys], ["use", "use", "use", "skip", "use"])
        self.assertEqual(self.taken(decisions.Desk(reads=reads("", "")), keys)[-1], ("skip", "b.pdf#2:0"))
        # decided pages: the maintainer set the sections on papers that print none, and ticked Continues on their second pages
        first = dict(status="use", course="mtech-it-dual", semester=2, subject="mathematics-ii", kind="mst1", session="2025-26")
        desk = decisions.Desk(reads=reads("", ""), pages={"a.pdf#1": Page(parts=[Part(**first, class_section="A")]), "a.pdf#2": Page(parts=[Part(status="use", continues=True)]),
                                                          "b.pdf#1": Page(parts=[Part(**first, class_section="B")]), "b.pdf#2": Page(parts=[Part(status="use", continues=True)])})
        after = self.after(desk, keys)
        self.assertEqual([after[k]["status"] for k in keys], ["use"] * 5)
        # Continues ticked on the second pages before their first pages were decided: they take the sections read
        desk = decisions.Desk(reads=reads("A", "B"), pages={"a.pdf#2": Page(parts=[Part(status="use", continues=True)]),
                                                          "b.pdf#2": Page(parts=[Part(status="use", continues=True)])})
        after = self.after(desk, keys)
        self.assertEqual([after[k]["status"] for k in keys], ["use"] * 5)


if __name__ == "__main__":
    unittest.main()
