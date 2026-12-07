"""The desk's page reader, its suggestions and its picture matches. No API key, no model calls: the
model is a stand-in that returns the replies each test gives it."""

import json
import random
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import pymupdf
from PIL import Image, ImageDraw

from pipeline import intake
from pipeline.desk import decisions, dupes, reader, suggest
from pipeline.desk.decisions import Page, Part
from pipeline.desk.sources import list_sources
from pipeline.providers import Provider

COURSES = json.loads(intake.CATALOG.read_text(encoding="utf-8"))["courses"]
SUBJECTS = {("mtech-aids-dual", 5): [{"id": "data-engineering", "name": "Data Engineering", "aliases": ["DE"]}]}


def subjects_for(course: str, sem: int) -> list[dict]:
    return SUBJECTS.get((course, sem), [])


def paper(**fields) -> dict:
    return {"position": "whole", "has_header": True, "exam_title": None, "subject_name": None, "course_name": None,
            "semester": None, "date": None, "year": None, **fields}


def reading(*parts, split: str = "", rotation: int = 0, error: str = "") -> dict:
    return {"model": "stand-in", "rotation": rotation, "split": split, "error": error,
            "parts": [{"rotation": 0, "kind": kind, "paper": p, "error": ""} for kind, p in parts]}


class Parsing(unittest.TestCase):
    def test_file_names(self):
        """Names seniors gave their PDFs: semester, exam and year when they say them, nothing guessed."""
        cases = {  # name: (semester, kind, session, date)
            "M.tech_Sem1_ENDSEMQP_2k24-25.pdf": (1, "end", "2024-25", None),
            "M.tech_1stSem_Internal1_2k24.pdf": (1, "mst1", None, "2024"),
            "Sem 3 Int1 2k25.pdf": (3, "mst1", None, "2025"),
            "Sem-3 End Sem 2k25.pdf": (3, "end", None, "2025"),
            "1st sem ll-internal.pdf": (1, "mst2", None, None),  # "ll": II typed with two l's
            "2nd sem end sem 2024 (1).pdf": (2, "end", None, "2024"),
            "2nd sem internal 2024 (1).pdf": (2, None, None, "2024"),  # which internal: not said
            "Second Sem Internal papers.pdf": (2, None, None, None),  # "Second" is the semester, not the test
            "sem 3rd internal papers.pdf": (3, None, None, None),
            "Third Semester Test-II 2024.pdf": (3, "mst2", None, "2024"),
            "Sem 4/2023-24/MST 2.pdf": (4, "mst2", "2023-24", None),  # folders count too
            "MST-1 Dec 2024.pdf": (None, "mst1", None, "2024-12"),
            "II Sem Mid Term 2023 2024.pdf": (2, None, "2023-24", None),  # two years in a row: most often the session
            "MST-2 2k23_2k24.pdf": (None, "mst2", "2023-24", None),
            "II Sem Mid Term 2022 2024.pdf": (2, None, None, None),  # two years apart: neither
            "Sem 2/Mid Term 2023 2024.pdf": (2, None, "2023-24", None),
            "2023/Sem 3 MST-1 2024.pdf": (3, "mst1", None, None),  # one year from a folder: maybe the batch's
            "Batch 2023 MST-1 2024.pdf": (None, "mst1", None, None),
            "MST-1 Sep 2024 2023.pdf": (None, "mst1", None, None),  # a month: not the two years
            "MCA 2024 Sem 3 MST-1 15.09.2025.pdf": (3, "mst1", None, None),  # a date too (2024: the batch's)
            "MCA 2024 Sem 3 MST-1 15_09_2025.pdf": (3, "mst1", None, None),
            "PYQ.pdf": (None, None, None, None),
        }
        got = {k: tuple(suggest.from_name(k)[f] for f in ("semester", "kind", "session", "date")) for k in cases}
        self.assertEqual(got, cases)

    def test_semesters(self):
        cases = {"Semester-III": 3, "III Sem": 3, "5th Semester": 5, "Fifth Semester": 5, "Sem. V": 5, "VII": 7, "B.Tech. VII Sem": 7,
                 "semester 10": 10, "Mid Semester Test": None, "Second Mid-Sem Exam": None, "": None, None: None}
        self.assertEqual({k: suggest.parse_semester(k) for k in cases}, cases)

    def test_dates_and_sessions(self):
        dates = {"12/10/2025": "2025-10", "05.01.26": "2026-01", "Oct 2025": "2025-10", "October-2025": "2025-10",
                 "Nov-Dec 2024": "2024-12", "2025-10": "2025-10", "2025": "2025", "2024-25": None, "Session 2024-25, 12/10/2024": "2024-10", None: None}
        self.assertEqual({k: suggest.parse_date(k) for k in dates}, dates)
        sessions = {"2024-25": "2024-25", "Session 2024-2025": "2024-25", "2024-26": None, "2025-10": None, "12/10/2025": None}
        self.assertEqual({k: suggest.parse_session(k) for k in sessions}, sessions)

    def test_a_year_alone_gives_a_session_only_when_the_semester_settles_it(self):
        self.assertEqual(suggest.session_from_year(2025, 4, "end"), "2024-25")  # even semesters: January to June
        self.assertEqual(suggest.session_from_year(2025, 5, "mst1"), "2025-26")  # odd semesters' tests: autumn
        self.assertIsNone(suggest.session_from_year(2025, 5, "end"))  # December or January
        self.assertIsNone(suggest.session_from_year(2025, None, "mst1"))

    def test_class_sections(self):
        cases = {"I Semester (Section-A)": "A", "M.Tech (5 Years) I Semester (Section-B)": "B", "Section 'A'": "A", "Sec. B": "B",
                 "SECTION: C": "C", "II Sem Sec-D": "D", "Section b": "B",
                 "Section A & B": "", "Sections A and B": "", "Section A, B": "", "Section A and Section B": "",  # a paper for two sections
                 "M.Tech. (AI & DS) 5 Yrs": "", "Second Semester": "", "Section of Data Science": "", "Sec 2": "", "": "", None: ""}
        self.assertEqual({k: suggest.parse_class_section(k) for k in cases}, cases)

    def test_course_names_as_printed(self):
        cases = {"M.Tech. (AI & DS) 5 Yrs": "mtech-aids-dual", "M.Tech (AIDS) Integrated": "mtech-aids-dual",
                 "B.Tech + M.Tech Integrated (Artificial Intelligence & Data Science)": "mtech-aids-dual",
                 "M.Tech. (Int.) Computer Science": "mtech-cs-dual", "MBA (Tourism) 5 Yrs": "mba-tourism-dual",
                 "B.Com.": None,  # taught in two schools: not guessed
                 "School of Data Science and Forecasting": None}
        self.assertEqual({k: suggest.match_course(k, COURSES) for k in cases}, cases)


class Suggestions(unittest.TestCase):
    def suggestions(self, desk, keys, dups=None):
        return suggest.suggestions(desk, keys, COURSES, subjects_for, dups or {})

    def test_a_reading_becomes_fields_and_reasons(self):
        desk = decisions.Desk(reads={
            "a.pdf#1": reading(("question paper", paper(position="top", exam_title="Mid Semester Test-I", subject_name="Data Engg.",
                                                         course_name="M.Tech. (AI & DS) 5 Yrs", semester="V Sem", date="12/10/2024")),
                               ("question paper", paper(position="bottom", exam_title="Mid Semester Test", subject_name="Cloud Computing")),
                               split="h"),
            "a.pdf#2": reading(("question paper", paper(has_header=False))),
            "a.pdf#3": reading(("answer sheet", None)),
            "a.pdf#4": reading(("", None), error="model call failed after retries"),
        })
        out = self.suggestions(desk, ["a.pdf#1", "a.pdf#2", "a.pdf#3", "a.pdf#4"])
        top, bottom = out["a.pdf#1"]["parts"]
        self.assertEqual(out["a.pdf#1"]["split"], "h")
        self.assertEqual({k: top[k] for k in ("status", "course", "semester", "subject", "kind", "session", "date")},
                         {"status": "use", "course": "mtech-aids-dual", "semester": 5, "subject": "", "kind": "mst1", "session": "2024-25", "date": "2024-10"})
        self.assertEqual(top["new_subject"], "Data Engg.")  # not matched to "Data Engineering": never guessed
        self.assertIn("Mid Semester Test-I", top["printed"])
        # The bottom paper prints no course, semester or year: course and semester from the paper above it.
        self.assertEqual((bottom["status"], bottom["reason"]), ("held", "no year, no test number"))
        self.assertEqual((bottom["course"], bottom["semester"], bottom["new_subject"]), ("mtech-aids-dual", 5, "Cloud Computing"))
        self.assertIn("course as the page before", bottom["notes"])
        self.assertTrue(out["a.pdf#2"]["parts"][0]["continues"])
        self.assertEqual((out["a.pdf#3"]["parts"][0]["status"], out["a.pdf#3"]["parts"][0]["reason"]), ("skip", "answer sheet"))
        self.assertEqual(out["a.pdf#4"]["parts"][0]["status"], "todo")  # nothing to accept; the page shows the error
        self.assertEqual(out["a.pdf#4"]["error"], "model call failed after retries")

    def test_a_class_section_comes_from_the_course_or_semester_line_only(self):
        head = dict(exam_title="Mid Semester Test-I", subject_name="Data Engineering", date="12/10/2024")
        desk = decisions.Desk(reads={
            "a.pdf#1": reading(("question paper", paper(**head, course_name="M.Tech. (AI & DS) 5 Yrs", semester="V Sem (Section-B)"))),
            "a.pdf#2": reading(("question paper", paper(**head, course_name="M.Tech. (AI & DS) 5 Yrs Section-A", semester="V Sem"))),
            # "SECTION A" headings inside the paper are parts of it, not a class section
            "a.pdf#3": reading(("question paper", paper(**head, course_name="M.Tech. (AI & DS) 5 Yrs", semester="V Sem",
                                                        questions=["SECTION A Answer any five questions", "Section B: explain in detail"]))),
            "a.pdf#4": reading(("question paper", paper(has_header=False))),  # takes its paper's, as every continuing page
        })
        keys = [f"a.pdf#{n}" for n in range(1, 5)]
        out = self.suggestions(desk, keys)
        self.assertEqual([out[k]["parts"][0]["class_section"] for k in keys], ["B", "A", "", ""])
        first = out["a.pdf#1"]["parts"][0]
        self.assertEqual((first["semester"], first["subject"], first["sure"]), (5, "data-engineering", True))  # a printed section is no doubt

    def test_subjects_match_by_name_and_alias(self):
        desk = decisions.Desk(reads={"a.pdf#1": reading(("question paper", paper(exam_title="TEST-II", subject_name="DE", course_name="M.Tech (AIDS)",
                                                                                  semester="Semester-V", date="Feb 2025")))})
        s = self.suggestions(desk, ["a.pdf#1"])["a.pdf#1"]["parts"][0]
        self.assertEqual((s["subject"], s["kind"], s["session"], s["new_subject"]), ("data-engineering", "mst2", "2024-25", ""))

    def test_a_decided_page_gives_its_course_to_the_next_reading(self):
        desk = decisions.from_dict({"pages": {"a.pdf#1": {"parts": [{"status": "use", "course": "bca", "semester": 3}]}}})
        desk.reads["a.pdf#2"] = reading(("question paper", paper(exam_title="End Semester Examination", subject_name="Maths", date="Dec 2024")))
        s = self.suggestions(desk, ["a.pdf#1", "a.pdf#2"])["a.pdf#2"]["parts"][0]
        self.assertEqual((s["course"], s["semester"], s["kind"], s["session"]), ("bca", 3, "end", "2024-25"))

    def test_a_copy_of_another_page_is_suggested_skip(self):
        one = {"label": '"a.pdf" page 1 in this folder', "of": "a.pdf#1"}
        out = self.suggestions(decisions.Desk(), ["a.pdf#1", "a.pdf#2", "a.pdf#3"], {"a.pdf#3": one})
        self.assertEqual(list(out), ["a.pdf#3"])
        s = out["a.pdf#3"]["parts"][0]
        self.assertEqual((s["status"], s["reason"]), ("skip", "duplicate"))  # another copy: what continues it goes with it
        self.assertIn('looks the same as "a.pdf" page 1 in this folder', s["notes"])
        self.assertTrue(s["sure"])  # a copy by its picture: taken by "Accept all sure pages"

    def test_the_page_just_before_photographed_again_is_a_second_photo(self):
        """The paper's next page goes on with that paper: taken as suggested, nothing is lost."""
        one = {"label": '"a.pdf" page 1 in this folder', "of": "a.pdf#1"}
        keys = [f"a.pdf#{n}" for n in range(1, 6)]
        desk = decisions.Desk(reads={"a.pdf#1": reading(("question paper", paper(exam_title="TEST-II", subject_name="DE", course_name="M.Tech (AIDS)",
                                                                                 semester="Semester-V", date="Feb 2025"))),
                                     "a.pdf#4": reading(("question paper", paper(has_header=False)))})
        raw = {"label": "data/raw/x/sem1/a.pdf page 1, already added", "of": "data/raw/x/sem1/a.pdf#1"}
        out = self.suggestions(desk, keys, {"a.pdf#2": one, "a.pdf#3": one, "a.pdf#5": raw})
        two, three, five = (out[k]["parts"][0] for k in ("a.pdf#2", "a.pdf#3", "a.pdf#5"))
        self.assertEqual((two["status"], two["reason"], two["sure"]), ("skip", "second photo", True))
        self.assertIn('looks the same as "a.pdf" page 1 in this folder: a second photo of it, so the paper\'s next page still goes with that paper',
                      two["notes"])
        self.assertEqual(three["reason"], "second photo")  # a third photo of it, after the second
        self.assertEqual(five["reason"], "duplicate")  # a page already added is a copy
        desk.pages = {k: Page(parts=[Part(**{f: s[f] for f in Part.__dataclass_fields__ if f in s})])
                      for k in keys[:4] for s in [out[k]["parts"][0]]}
        ps = decisions.pieces(desk, keys[:4])
        self.assertEqual((ps[3].decision.status, ps[3].follows.key), ("use", "a.pdf#1"))

    def test_a_copy_with_another_page_between_is_a_copy_not_a_second_photo(self):
        """Page 1, page 2, page 1 again, then a page that continues: which paper that page belongs to is not known."""
        one = {"label": '"a.pdf" page 1 in this folder', "of": "a.pdf#1"}
        desk = decisions.Desk(reads={k: reading(("question paper", paper(has_header=False))) for k in ("a.pdf#2", "a.pdf#4")})
        s = self.suggestions(desk, [f"a.pdf#{n}" for n in range(1, 5)], {"a.pdf#3": one})["a.pdf#3"]["parts"][0]
        self.assertEqual((s["status"], s["reason"]), ("skip", "duplicate"))  # what continues it goes with it, and Write says so

    def test_a_copy_of_a_page_skipped_for_a_reason_of_its_own_is_not_sure(self):
        """The maintainer skipped page 1 (blurred, say): they may keep its copy instead, so they choose."""
        one = {"label": '"a.pdf" page 1 in this folder', "of": "a.pdf#1"}
        desk = decisions.from_dict({"pages": {"a.pdf#1": {"parts": [{"status": "skip", "reason": "blurred"}]}}})
        desk.reads["a.pdf#2"] = reading(("question paper", paper(exam_title="TEST-II", subject_name="NM", course_name="M.Tech (AIDS)",
                                                                semester="Semester-V", date="Feb 2025")))
        desk.judged = {"names": {"mtech-aids-dual/5": {"nm": {"to": "id:numerical-analysis", "to_name": "Numerical Analysis"}}}}
        s = self.suggestions(desk, ["a.pdf#1", "a.pdf#2"], {"a.pdf#2": one})["a.pdf#2"]["parts"][0]
        self.assertEqual((s["status"], s["sure"], s["likely"]), ("skip", False, False))  # not taken by "Accept all sure pages"
        self.assertIn('you skipped "a.pdf" page 1 in this folder (blurred): use this copy instead if it is the one to keep', s["notes"])
        # Only one half of a split page skipped for a reason of its own (the other as a copy): still not sure.
        desk.pages["a.pdf#1"] = decisions.from_dict({"pages": {"a.pdf#1": {"split": "h", "parts": [
            {"status": "skip", "reason": "blurred"}, {"status": "skip", "reason": "duplicate"}]}}}).pages["a.pdf#1"]
        s = self.suggestions(desk, ["a.pdf#1", "a.pdf#2"], {"a.pdf#2": one})["a.pdf#2"]["parts"][0]
        self.assertEqual((s["status"], s["sure"], s["likely"]), ("skip", False, False))
        self.assertIn('you skipped part of "a.pdf" page 1 in this folder (blurred): use this copy instead if it is the one to keep', s["notes"])

    def test_a_copy_of_a_page_skipped_as_a_copy_or_no_paper_is_skipped_too(self):
        """Page 1 skipped as a copy (it is already in data/raw/, say) or as no paper: the same photo again is skipped with it."""
        raw = {"label": "data/raw/x/sem5/mst2.pdf page 1, already added", "of": "data/raw/x/sem5/mst2.pdf#1"}
        one = {"label": '"a.pdf" page 1 in this folder', "of": "a.pdf#1"}
        for reason, dupes, then in (("duplicate", {"a.pdf#1": raw, "a.pdf#2": one}, "second photo"), ("duplicate", {"a.pdf#2": one}, "second photo"),
                                    ("answer sheet", {"a.pdf#2": one}, "answer sheet")):
            desk = decisions.from_dict({"pages": {"a.pdf#1": {"parts": [{"status": "skip", "reason": reason}]}}})
            s = self.suggestions(desk, ["a.pdf#1", "a.pdf#2"], dupes)["a.pdf#2"]["parts"][0]
            self.assertEqual((s["status"], s["reason"], s["sure"]), ("skip", then, True), (reason, list(dupes)))

    def test_the_file_name_fills_in_what_the_paper_does_not_print(self):
        printed = dict(subject_name="DE", course_name="M.Tech (AIDS)")  # no exam, semester or year on the paper
        desk = decisions.Desk(reads={
            "Sem 5/M.tech_Sem5_ENDSEMQP_2k24-25.pdf#1": reading(("question paper", paper(**printed))),
            "Sem-5 Int1 2k25.pdf#1": reading(("question paper", paper(**printed))),
            "Sem 5 MST-2 2024-25.pdf#1": reading(("question paper", paper(**printed, exam_title="TEST-I", date="Sept 2024"))),
        })
        out = self.suggestions(desk, list(desk.reads))
        end = out["Sem 5/M.tech_Sem5_ENDSEMQP_2k24-25.pdf#1"]["parts"][0]
        self.assertEqual({k: end[k] for k in ("status", "semester", "subject", "kind", "session", "sure")},
                         {"status": "use", "semester": 5, "subject": "data-engineering", "kind": "end", "session": "2024-25", "sure": True})
        self.assertIn("year from the file name", end["notes"])
        mst = out["Sem-5 Int1 2k25.pdf#1"]["parts"][0]  # only a year: the session is worked out, so it is not sure
        self.assertEqual((mst["status"], mst["kind"], mst["session"], mst["date"], mst["sure"]), ("use", "mst1", "2025-26", "2025", False))
        self.assertIn("only the year 2025 is in the file name: session 2025-26 worked out from the semester", mst["notes"])
        # What the paper prints wins; the file name only adds a note to look at.
        both = out["Sem 5 MST-2 2024-25.pdf#1"]["parts"][0]
        self.assertEqual((both["kind"], both["session"], both["sure"]), ("mst1", "2024-25", False))
        self.assertIn("the file name says mst2, the paper mst1", both["notes"])

    def test_only_a_suggestion_with_nothing_to_doubt_is_sure(self):
        full = dict(exam_title="TEST-II", subject_name="DE", course_name="M.Tech (AIDS)", semester="Semester-V")
        desk = decisions.Desk(reads={
            "a.pdf#1": reading(("question paper", paper(**full, date="Feb 2025"))),  # every field matched
            "a.pdf#2": reading(("question paper", paper(has_header=False))),  # the next page of that paper
            "a.pdf#3": reading(("question paper", paper(**full, date="2025"))),  # only a year: session worked out
            "a.pdf#4": reading(("question paper", paper(**{**full, "subject_name": "Quantum Basket Weaving"}, date="Feb 2025"))),
            "a.pdf#5": reading(("question paper", paper(**full))),  # no year printed: worth a look
            "a.pdf#6": reading(("answer sheet", None)),  # the model's word only
            "a.pdf#7": reading(("", None), error="model call failed after retries"),
        })
        keys = [f"a.pdf#{n}" for n in range(1, 8)]
        sure = {k: [s["sure"] for s in v["parts"]] for k, v in self.suggestions(desk, keys).items()}
        self.assertEqual(sure, {"a.pdf#1": [True], "a.pdf#2": [True], "a.pdf#3": [False], "a.pdf#4": [False],
                                "a.pdf#5": [False], "a.pdf#6": [False], "a.pdf#7": [False]})

    def test_a_date_outside_the_printed_session_is_never_sure(self):
        """Write refuses it (manifest.date_problem), so "Accept all sure pages" must not take it."""
        full = dict(exam_title="TEST-II", subject_name="DE", course_name="M.Tech (AIDS)", semester="Semester-V", year="Session 2024-25")
        desk = decisions.Desk(reads={
            "a.pdf#1": reading(("question paper", paper(**full, date="2025"))),  # one of the session's two years
            "a.pdf#2": reading(("question paper", paper(**full, date="2023"))),
            "a.pdf#3": reading(("question paper", paper(**full, date="Dec 2023"))),
        })
        out = self.suggestions(desk, ["a.pdf#1", "a.pdf#2", "a.pdf#3"])
        got = {k: tuple(v["parts"][0][f] for f in ("session", "date", "sure")) for k, v in out.items()}
        self.assertEqual(got, {"a.pdf#1": ("2024-25", "2025", True), "a.pdf#2": ("2024-25", "2023", False), "a.pdf#3": ("2024-25", "2023-12", False)})
        self.assertIn("the date 2023 is not in the printed session 2024-25", out["a.pdf#2"]["parts"][0]["notes"])

    def test_a_paper_that_prints_no_year_is_suggested_as_no_year_printed(self):
        full = dict(exam_title="Internal Test II", subject_name="DE", course_name="M.Tech (AIDS)", semester="Semester-V")
        desk = decisions.Desk(reads={
            "a.pdf#1": reading(("question paper", paper(**full))),
            "Sem-5 Int2 2k25.pdf#1": reading(("question paper", paper(**full))),  # the file name has the year
            "a.pdf#2": reading(("question paper", paper(**{**full, "exam_title": "Class Test"}))),  # no test number either
        })
        out = self.suggestions(desk, ["a.pdf#1", "Sem-5 Int2 2k25.pdf#1", "a.pdf#2"])
        s = out["a.pdf#1"]["parts"][0]
        self.assertEqual({k: s[k] for k in ("status", "reason", "kind", "session", "date", "sure")},
                         {"status": "use", "reason": "", "kind": "mst2", "session": "undated", "date": "", "sure": False})
        self.assertIn("no year on the paper or in the file name: No year printed"
                      " (if another paper of the same sitting prints the year, set Session instead)", s["notes"])
        self.assertEqual(out["Sem-5 Int2 2k25.pdf#1"]["parts"][0]["session"], "2025-26")
        # Its test was not read either: the year may be in what was not read, so it stays held back.
        held = out["a.pdf#2"]["parts"][0]
        self.assertEqual((held["status"], held["reason"], held["session"]), ("held", "no year, no test number", ""))

    def test_a_year_that_is_printed_or_named_but_not_read_is_never_no_year_printed(self):
        full = dict(exam_title="Internal Test II", subject_name="DE", course_name="M.Tech (AIDS)", semester="Semester-V")
        desk = decisions.Desk(reads={
            "a.pdf#1": reading(("question paper", paper(**full, year="2022"))),  # a year alone, where a session is printed
            "a.pdf#2": reading(("question paper", paper(**full, date="Dec-25"))),  # a two-digit year with no day
            "Sem 5 MST2 2022 2024.pdf#1": reading(("question paper", paper(**full))),  # two years apart: which is unclear
        })
        out = self.suggestions(desk, ["a.pdf#1", "a.pdf#2", "Sem 5 MST2 2022 2024.pdf#1"])
        for key, note in (("a.pdf#1", '"2022" is printed, but no year could be read from it: set Session'),
                          ("a.pdf#2", '"Dec-25" is printed, but no year could be read from it: set Session'),
                          ("Sem 5 MST2 2022 2024.pdf#1", "the file name has 2022 and 2024: pick the session")):
            s = out[key]["parts"][0]
            self.assertEqual((s["status"], s["reason"], s["session"]), ("held", "no year", ""), key)
            self.assertIn(note, s["notes"])

    def test_two_years_in_a_row_are_taken_as_the_session_but_checked(self):
        full = dict(exam_title="Internal Test II", subject_name="DE", course_name="M.Tech (AIDS)", semester="Semester-V")
        desk = decisions.Desk(reads={
            "a.pdf#1": reading(("question paper", paper(**full, year="2023 2024"))),
            "a.pdf#2": reading(("question paper", paper(**full, date="2023 & 2024"))),
            "a.pdf#3": reading(("question paper", paper(**full, date="Nov, 2022 - Feb, 2023"))),  # a month: the date says
            "Sem 5 MST2 2023 2024.pdf#1": reading(("question paper", paper(**full))),
        })
        out = self.suggestions(desk, ["a.pdf#1", "a.pdf#2", "a.pdf#3", "Sem 5 MST2 2023 2024.pdf#1"])
        want = {"a.pdf#1": ("2023-24", "", '"2023 2024" is printed: taken as the session 2023-24'),
                "a.pdf#2": ("2023-24", "", '"2023 & 2024" is printed: taken as the session 2023-24'),
                "Sem 5 MST2 2023 2024.pdf#1": ("2023-24", "", "the file name has 2023 and 2024: taken as the session 2023-24")}
        for key, (session, date, note) in want.items():
            s = out[key]["parts"][0]
            self.assertEqual((s["status"], s["session"], s["date"], s["sure"]), ("use", session, date, False), key)
            self.assertIn(note, s["notes"])
        ranged = out["a.pdf#3"]["parts"][0]  # as before: the session from the month, nothing to check
        self.assertEqual((ranged["session"], ranged["date"], ranged["sure"]), ("2022-23", "2022-11", True))
        self.assertFalse([n for n in ranged["notes"] if "taken as the session" in n])
        self.assertIsNone(suggest.session_from_years("2022 2024"))
        self.assertIsNone(suggest.session_from_years("Batch 2023-2028, 2024"))  # three years: none is the session
        self.assertIsNone(suggest.session_from_years("Batch 2023-28, 2024"))
        kept = self.suggestions(decisions.Desk(reads={"a.pdf#1": reading(("question paper", paper(**full, year="2023 2024", date="2024")))}),
                                ["a.pdf#1"])["a.pdf#1"]["parts"][0]  # a year printed on its own is kept
        self.assertEqual((kept["session"], kept["date"]), ("2023-24", "2024"))


class StandIn(Provider):
    """A model that answers from a list (or a function of the call), and keeps the pictures it was sent."""

    name = "stand-in"
    model = "stand-in"

    def __init__(self, replies):
        self.replies, self.seen, self.lock = replies, [], threading.Lock()

    def generate(self, prompt, images=None, step=""):
        with self.lock:
            self.seen.append([im.size for im in images or []])
            return self.replies(prompt) if callable(self.replies) else self.replies.pop(0)


def page_reply(rotation=0, *papers, kind="question paper"):
    return json.dumps({"rotation": rotation, "kind": kind, "papers": list(papers)})


class Reading(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        doc = pymupdf.open()
        doc.new_page(width=200, height=300)
        doc.save(self.folder / "p.pdf")

    def test_a_sideways_page_is_read_again_upright(self):
        model = StandIn([page_reply(90, paper(subject_name="read sideways")), page_reply(0, paper(subject_name="Data Engineering"))])
        r = reader.read_page(self.folder, "p.pdf", 1, Page(), model)
        self.assertEqual((r["rotation"], r["split"], r["error"]), (90, "", ""))
        self.assertEqual(r["parts"][0]["paper"]["subject_name"], "Data Engineering")
        (w, h), = model.seen[0]
        self.assertEqual(model.seen[1], [(h, w)])  # the second picture is the page turned

    def test_two_papers_suggest_a_split_in_page_order(self):
        model = StandIn([page_reply(0, paper(position="right", subject_name="B"), paper(position="left", subject_name="A"))])
        r = reader.read_page(self.folder, "p.pdf", 1, Page(), model)
        self.assertEqual(r["split"], "v")
        self.assertEqual([p["paper"]["subject_name"] for p in r["parts"]], ["A", "B"])

    def test_a_page_already_split_is_read_half_by_half(self):
        model = StandIn([page_reply(0, paper(subject_name="top")), page_reply(180, paper(subject_name="bottom")),
                         page_reply(0, paper(subject_name="bottom, upright"))])
        pg = Page(split="h", at=0.5, parts=[Part(), Part()])
        r = reader.read_page(self.folder, "p.pdf", 1, pg, model)
        self.assertEqual([(p["rotation"], p["paper"]["subject_name"]) for p in r["parts"]], [(0, "top"), (180, "bottom, upright")])
        (w, h), = model.seen[0]
        self.assertAlmostEqual(h, 300 * 200 / 72 / 2, delta=2)  # each half is read on its own (the page is 300 pt at 200 dpi)
        self.assertEqual(len(model.seen), 3)

    def test_a_bad_answer_is_asked_again_then_kept_as_an_error(self):
        model = StandIn(["not JSON", page_reply(0, paper(position="top"), paper(position="left"))])
        r = reader.read_page(self.folder, "p.pdf", 1, Page(), model)
        self.assertIn('"top" and "bottom"', r["error"])
        self.assertEqual(r["parts"][0]["kind"], "")

    def test_black_out_boxes_are_burned_in_before_the_model_sees_the_page(self):
        doc = pymupdf.open()
        page = doc.new_page(width=200, height=300)
        page.draw_rect(pymupdf.Rect(20, 20, 80, 35), color=None, fill=(1, 0, 0))
        doc.save(self.folder / "named.pdf")
        sent = []
        with mock.patch.object(reader, "ask", side_effect=lambda prov, prompt, images, *a, **k: (sent.extend(images), (None, "stop", False))[1]):
            reader.read_page(self.folder, "named.pdf", 1, Page(boxes=[[0.05, 0.03, 0.45, 0.15]]), StandIn([]))
        data = sent[0].convert("RGB").tobytes()
        self.assertEqual(sum(1 for i in range(0, len(data), 3) if data[i] > 200 and data[i + 1] < 80), 0)

    def test_the_job_reads_every_page_and_gives_up_when_all_fail(self):
        stored = {}
        job = reader.Reader(lambda key: {"error": "", "key": key}, stored.__setitem__)
        self.assertEqual(job.add([f"p.pdf#{i}" for i in range(1, 8)]), 7)
        self.wait(job)
        self.assertEqual(sorted(stored), [f"p.pdf#{i}" for i in range(1, 8)])
        self.assertEqual((job.status()["done"], job.status()["failed"]), (7, 0))

        def fail(key):
            time.sleep(0.01)
            raise RuntimeError("API key not valid")
        job = reader.Reader(fail, stored.__setitem__, workers=1)
        job.add([f"q.pdf#{i}" for i in range(1, 30)])
        self.wait(job)
        st = job.status()
        self.assertEqual((st["done"], st["total"]), (reader.GIVE_UP, reader.GIVE_UP))
        self.assertIn("API key not valid", st["stopped"])
        self.assertIn("RuntimeError", stored["q.pdf#1"]["error"])  # shown on the page, never dropped

    def wait(self, job):
        for _ in range(200):
            if not job.status()["running"]:
                return
            time.sleep(0.02)
        self.fail("the reading job did not finish")


def document(seed: int, size=(600, 850)) -> Image.Image:
    """A white page with lines of 'text' (dark bars) laid out by the seed."""
    rnd = random.Random(seed)
    img = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(img)
    y = 40
    while y < size[1] - 40:
        d.rectangle((40, y, 40 + rnd.randint(80, size[0] - 80), y + 10), fill=(30, 30, 30))
        y += rnd.randint(18, 60)
    return img


class Workers(unittest.TestCase):
    def test_the_number_of_pages_read_at_once_comes_from_the_env(self):
        for value, want in (("", reader.WORKERS), ("6", 6), ("0", 1), ("99", 8), ("many", reader.WORKERS)):
            with mock.patch.dict("os.environ", {"DESK_READ_WORKERS": value}):
                self.assertEqual(reader.workers_wanted(), want, value)
                self.assertEqual(reader.Reader(lambda k: {}, lambda k, r: None).workers, want)


class Duplicates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "repo"
        self.folder = Path(tmp.name) / "uploads"
        self.folder.mkdir()
        p = mock.patch.object(intake, "ROOT", self.root)
        p.start()
        self.addCleanup(p.stop)

    def test_the_same_picture_twice_matches_even_turned_and_recompressed(self):
        document(1).save(self.folder / "a.jpg", quality=95)
        document(2).save(self.folder / "b.jpg", quality=95)
        document(1).rotate(180).save(self.folder / "c copy.jpg", quality=40)
        sources, _ = list_sources(self.folder)
        found = dupes.find(self.folder, sources, set())
        self.assertEqual(list(found), ["c copy.jpg#1"])
        self.assertEqual(found["c copy.jpg#1"]["of"], "a.jpg#1")

    def test_a_page_already_in_data_raw_matches(self):
        raw = self.root / "data" / "raw" / "x" / "bca" / "sem1"
        raw.mkdir(parents=True)
        document(3).save(raw / "added.pdf")
        document(4).save(raw / "desk wrote this.pdf")
        document(3).save(self.folder / "again.jpg")
        document(4).save(self.folder / "mine.jpg")
        sources, _ = list_sources(self.folder)
        found = dupes.find(self.folder, sources, {(raw / "desk wrote this.pdf").resolve()})
        self.assertEqual(found, {"again.jpg#1": {"label": "data/raw/x/bca/sem1/added.pdf page 1, already added", "of": "data/raw/x/bca/sem1/added.pdf#1"}})
        self.assertTrue((self.root / dupes.CACHE).exists())

    def test_fingerprints_are_kept_until_the_file_changes(self):
        document(1).save(self.folder / "a.jpg", quality=95)
        document(1).save(self.folder / "a again.jpg", quality=60)
        sources, _ = list_sources(self.folder)
        first = dupes.find(self.folder, sources, set())
        self.assertEqual(list(first), ["a.jpg#1"])  # "a again.jpg" sorts first, so it is the one kept
        with mock.patch.object(dupes, "load_pages", side_effect=AssertionError("looked at the picture again")):
            self.assertEqual(dupes.find(self.folder, sources, set()), first)
        document(2).save(self.folder / "a.jpg", quality=95)  # another picture under the same name
        self.assertEqual(dupes.find(self.folder, sources, set()), {})
        (self.folder / "a again.jpg").unlink()  # a file that is gone leaves the cache at the next change
        document(3).save(self.folder / "b.jpg")
        sources, _ = list_sources(self.folder)
        dupes.find(self.folder, sources, set())
        kept = dupes.read_cache()
        self.assertEqual(sorted(Path(k).name for k in kept), ["a.jpg", "b.jpg"])

    def test_blank_and_nearly_empty_pages_match_nothing(self):
        for name in ("blank 1.png", "blank 2.png", "stamp 1.png", "stamp 2.png"):
            img = Image.new("RGB", (600, 850), "white")
            if name.startswith("stamp"):
                img.paste((200, 0, 0), (60, 60, 240, 110) if name == "stamp 1.png" else (300, 700, 480, 750))
            img.save(self.folder / name)
        sources, _ = list_sources(self.folder)
        self.assertEqual(dupes.find(self.folder, sources, set()), {})

    def test_different_pages_of_one_layout_do_not_match(self):
        for i in range(10, 30):
            document(i).save(self.folder / f"{i}.jpg")
        sources, _ = list_sources(self.folder)
        self.assertEqual(dupes.find(self.folder, sources, set()), {})


if __name__ == "__main__":
    unittest.main()
