import unittest

from pipeline.manifest import check_exams, exam_kind, exam_order, is_undated, match_exam, match_subject, normalize, papers, session_of, sessions


def manifest(exams=None, files=None):
    return {
        "exams": exams
        if exams is not None
        else [
            {"id": "mst1", "name": "MST-1", "date": "2025-10"},
            {"id": "end", "name": "End Sem", "date": "2026-01"},
        ],
        "subjects": [
            {"id": "physics-1", "name": "Physics-I", "aliases": ["Applied Physics"]},
            {"id": "fundamentals-of-programming", "name": "Fundamentals of Programming", "aliases": ["Fundamental Of Programming language"]},
        ],
        "files": files if files is not None else [{"file": "a.pdf", "exam": "mst1", "pages": []}, {"file": "b.pdf", "exam": "end", "pages": []}],
    }


class Sessions(unittest.TestCase):
    def test_session_starts_in_july(self):
        self.assertEqual(session_of("2025-10"), "2025-26")
        self.assertEqual(session_of("2026-01"), "2025-26")
        self.assertEqual(session_of("2025-06"), "2024-25")
        self.assertEqual(session_of("1999-07"), "1999-00")
        with self.assertRaises(ValueError):  # no month: the manifest must give the session
            session_of("2025")

    def test_exam_kind(self):
        self.assertEqual(exam_kind("mst1"), "mst1")
        self.assertEqual(exam_kind("end-2024-25"), "end")


class CheckExams(unittest.TestCase):
    def test_fills_in_the_session_from_the_date(self):
        m = manifest()
        check_exams(m)
        self.assertEqual([e["session"] for e in m["exams"]], ["2025-26", "2025-26"])

    def test_another_year_carries_its_session_in_the_id(self):
        m = manifest(exams=[{"id": "end", "name": "End Sem", "date": "2026-01"}, {"id": "end-2024-25", "name": "End Sem", "date": "2025-01"}])
        m["files"] = [{"file": "a.pdf", "exam": "end"}, {"file": "b.pdf", "exam": "end-2024-25"}]
        check_exams(m)
        self.assertEqual(sessions(m), ["2024-25", "2025-26"])
        self.assertEqual(sessions(m, {"end"}), ["2025-26"])

    def test_refuses_ids_the_pack_builder_would_misread(self):
        for bad in ("mst4", "end-2023-24", "final"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_exams(manifest(exams=[{"id": bad, "name": "x", "date": "2026-01"}], files=[]))

    def test_refuses_duplicates_and_unknown_exams(self):
        with self.assertRaises(ValueError):
            check_exams(manifest(exams=[{"id": "end", "name": "End Sem", "date": "2026-01"}] * 2, files=[]))
        with self.assertRaises(ValueError):
            check_exams(manifest(files=[{"file": "a.pdf", "exam": "end"}, {"file": "a.pdf", "exam": "mst1"}]))
        with self.assertRaises(ValueError):
            check_exams(manifest(files=[{"file": "a.pdf", "exam": "mst2"}]))

    def test_exam_order_by_month_then_kind(self):
        m = manifest(
            exams=[
                {"id": "end", "name": "End Sem", "date": "2025-12"},
                {"id": "mst2", "name": "MST-2", "date": "2025-12"},
                {"id": "end-2024-25", "name": "End Sem", "date": "2025-01"},
            ],
            files=[],
        )
        check_exams(m)
        self.assertEqual(exam_order(m), {"end-2024-25": 0, "mst2": 1, "end": 2})

    def test_a_year_without_its_month_needs_the_session_and_sorts_by_kind(self):
        with self.assertRaises(ValueError):
            check_exams(manifest(exams=[{"id": "mst1", "name": "MST-1", "date": "2025"}], files=[]))
        with self.assertRaises(ValueError):
            check_exams(manifest(exams=[{"id": "mst1", "name": "MST-1", "date": "Oct 2025", "session": "2025-26"}], files=[]))
        m = manifest(
            exams=[
                {"id": "end", "name": "End Sem", "date": "2025", "session": "2024-25"},
                {"id": "mst3", "name": "MST-3", "date": "2025", "session": "2024-25"},
                {"id": "mst1", "name": "MST-1", "date": "2025-02", "session": "2024-25"},
                {"id": "mst1-2023-24", "name": "MST-1", "date": "2024", "session": "2023-24"},
            ],
            files=[],
        )
        check_exams(m)
        self.assertEqual(exam_order(m), {"mst1-2023-24": 0, "mst1": 1, "mst3": 2, "end": 3})

    def test_papers_with_no_year_printed(self):
        m = manifest(
            exams=[
                {"id": "end", "name": "End Sem", "date": "2026-01"},
                {"id": "end-undated", "name": "End Sem", "date": None, "session": None},
                {"id": "mst1-undated-2", "name": "MST-1", "date": None},
                {"id": "mst1-undated", "name": "MST-1", "date": None, "session": None},
            ],
            files=[],
        )
        check_exams(m)
        self.assertEqual(exam_kind("mst1-undated-2"), "mst1")
        self.assertEqual([is_undated(x) for x in ("end-undated", "mst2-undated-12", "end", "end-2024-25", "end-undated-1", "end-undated-x")],
                         [True, True, False, False, False, False])
        # No place in time: they sort first only so repeat links have a direction.
        self.assertEqual(exam_order(m), {"mst1-undated": 0, "mst1-undated-2": 1, "end-undated": 2, "end": 3})
        self.assertEqual(sessions(m), ["2025-26"])
        self.assertEqual(m["exams"][1]["session"], None)
        for bad in (
            {"id": "end-undated", "name": "End Sem", "date": "2025"},  # a no-year exam has no date
            {"id": "end-undated", "name": "End Sem", "date": None, "session": "2024-25"},
            {"id": "end", "name": "End Sem", "date": None},  # no date and no session: call it end-undated
            {"id": "end", "name": "End Sem", "date": None, "session": "2024"},
            {"id": "end", "name": "End Sem", "date": None, "session": "2024-26"},
            {"id": "end-undated-1", "name": "End Sem", "date": None},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_exams(manifest(exams=[bad], files=[]))

    def test_a_paper_that_prints_no_date_goes_with_its_session(self):
        m = manifest(
            exams=[
                {"id": "end", "name": "End Sem", "date": "2026-01"},
                {"id": "mst2", "name": "MST-2", "date": None, "session": "2025-26"},  # no paper prints the date
                {"id": "mst1-2024-25", "name": "MST-1", "date": None, "session": "2024-25"},
                {"id": "end-undated", "name": "End Sem", "date": None, "session": None},
                {"id": "mst1-2024-25-sem2", "name": "MST-1", "date": None, "session": "2024-25", "set_in_semester": 2},
            ],
            files=[],
        )
        check_exams(m)
        self.assertEqual([(e["date"], e["session"]) for e in m["exams"][1:3]], [(None, "2025-26"), (None, "2024-25")])
        self.assertEqual(sessions(m), ["2024-25", "2025-26"])
        # Placed by its session and its kind, like a paper that prints only the year...
        self.assertEqual(exam_order(m), {"end-undated": 0, "mst1-2024-25": 1, "mst1-2024-25-sem2": 2, "mst2": 3, "end": 4})
        # ...so a year-only date that turns out not to be printed moves nothing (question ids, repeat links).
        dated = manifest(exams=[{**e, "date": "2025"} if e["id"] == "mst2" else dict(e) for e in m["exams"]], files=[])
        check_exams(dated)
        self.assertEqual(exam_order(dated), exam_order(m))
        for bad in (
            {"id": "mst2-2025-26-sem5", "name": "MST-2", "date": None, "set_in_semester": 5},  # set elsewhere: still needs its session
            {"id": "end", "name": "End Sem", "date": ""},  # null, not empty
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                check_exams(manifest(exams=[bad], files=[]))
        # With no date and no session, the hint gives the session the id already says.
        with self.assertRaisesRegex(ValueError, 'give it session: "2023-24"'):
            check_exams(manifest(exams=[{"id": "end-2023-24", "name": "End Sem", "date": None}], files=[]))

    def test_a_date_that_is_given_falls_in_its_session(self):
        m = manifest(
            exams=[
                {"id": "mst1", "name": "MST-1", "date": 2025, "session": "2024-25"},  # unquoted in the YAML: a number
                {"id": "end", "name": "End Sem", "date": "2025-06", "session": "2024-25"},
                {"id": "mst1-2023-24", "name": "MST-1", "date": "2023", "session": "2023-24"},
            ],
            files=[],
        )
        check_exams(m)
        self.assertEqual([e["date"] for e in m["exams"]], ["2025", "2025-06", "2023"])  # text, as the pack wants
        for date, session, why in (
            ("2025-10", "2023-24", "2025-10 falls in session 2025-26, not 2023-24"),
            ("2025-07", "2024-25", "falls in session 2025-26"),  # sessions start in July
            ("2029", "2023-24", "2029 is not a year of session 2023-24"),
            ("2023", "2024-25", "not a year of session"),
            ("2025-13", "2025-26", "should look like"),
            ("2025-00", "2025-26", "should look like"),
        ):
            with self.subTest(date=date), self.assertRaisesRegex(ValueError, why):
                check_exams(manifest(exams=[{"id": "mst1", "name": "MST-1", "date": date, "session": session}], files=[]))

    def test_one_test_and_year_is_one_exam(self):
        # mst1 (2024-25, no date) and mst1-2024-25 would show as two MST-1 2024-25 papers on the site.
        for second in (
            {"id": "mst1-2024-25", "name": "MST-1", "date": "2025-03", "session": "2024-25"},
            {"id": "mst1-2024-25", "name": "MST-1", "date": 2025, "session": "2024-25"},  # never a crash on the sort
            {"id": "mst1-2024-25", "name": "MST-1", "date": None, "session": "2024-25"},
        ):
            with self.subTest(second=second), self.assertRaisesRegex(ValueError, "one test and year is one exam"):
                check_exams(manifest(exams=[{"id": "mst1", "name": "MST-1", "date": None, "session": "2024-25"}, second], files=[]))
        # Another year, another test, a paper set in another semester, or no year printed: all their own exams.
        m = manifest(
            exams=[
                {"id": "mst1", "name": "MST-1", "date": None, "session": "2024-25"},
                {"id": "mst1-2023-24", "name": "MST-1", "date": None, "session": "2023-24"},
                {"id": "mst2", "name": "MST-2", "date": None, "session": "2024-25"},
                {"id": "mst1-2024-25-sem5", "name": "MST-1", "date": None, "session": "2024-25", "set_in_semester": 5},
                {"id": "mst1-undated", "name": "MST-1", "date": None, "session": None},
                {"id": "mst1-undated-2", "name": "MST-1", "date": None, "session": None},
            ],
            files=[],
        )
        m["course"] = {"semester": 4}
        check_exams(m)
        self.assertEqual(len(exam_order(m)), 6)

    def test_a_paper_set_in_another_semester_keeps_its_own_sitting(self):
        # Semester 4 holds Python papers set in Semester 5 in 2025-26 (the syllabus moved the subject),
        # next to its own 2025-26 sitting of early 2026: the ids never meet.
        m = manifest(
            exams=[
                {"id": "mst2", "name": "MST-2", "date": "2025", "session": "2024-25"},
                {"id": "end-2025-26", "name": "End Sem", "date": "2026-05"},
                {"id": "mst2-2025-26", "name": "MST-2", "date": "2026-03"},
                {"id": "end-2025-26-sem5", "name": "End Sem", "date": "2025-12", "set_in_semester": 5},
                {"id": "mst2-2025-26-sem5", "name": "MST-2", "date": "2025-10", "set_in_semester": 5},
            ],
            files=[],
        )
        m["course"] = {"semester": 4}
        check_exams(m)
        self.assertEqual(m["exams"][3]["session"], "2025-26")
        self.assertEqual(exam_kind("mst2-2025-26-sem5"), "mst2")
        # Within 2025-26, Semester 5 (July to December) sat before this Semester 4 (January to June).
        self.assertEqual(exam_order(m), {"mst2": 0, "mst2-2025-26-sem5": 1, "end-2025-26-sem5": 2, "mst2-2025-26": 3, "end-2025-26": 4})
        for bad in (
            {"id": "mst2-2025-26", "name": "MST-2", "date": "2025-10", "set_in_semester": 5},  # the id must say the semester
            {"id": "mst2-2025-26-sem5", "name": "MST-2", "date": "2025-10"},  # ...and the semester must be given
            {"id": "mst2-2025-26-sem4", "name": "MST-2", "date": "2025-10", "set_in_semester": 4},  # not this semester
            {"id": "mst2-2025-26-sem5", "name": "MST-2", "date": "2025-10", "set_in_semester": "5"},
            {"id": "mst2-2024-25-sem5", "name": "MST-2", "date": "2025-10", "set_in_semester": 5},  # the session is the date's
            {"id": "mst2-undated", "name": "MST-2", "date": None, "set_in_semester": 5},  # needs its year
            {"id": "mst2-2025-26-sem6", "name": "MST-2", "date": "2026-03", "set_in_semester": 6},  # same half of the year as 4
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                m = manifest(exams=[bad], files=[])
                m["course"] = {"semester": 4}
                check_exams(m)


class Papers(unittest.TestCase):
    def test_a_skipped_page_is_not_read(self):
        m = manifest(
            files=[
                {
                    "file": "a.pdf",
                    "exam": "end",
                    "pages": [
                        {"page": 1, "subject": "physics-1"},
                        {"page": 2, "skip": "in the Semester 4 manifest"},
                        {"page": 3, "subject": "physics-1"},
                    ],
                }
            ]
        )
        self.assertEqual([[p.page for p in paper.pages] for paper in papers(m)], [[1], [3]])

    def test_a_continued_page_joins_the_paper_before_it(self):
        m = manifest(
            files=[
                {
                    "file": "a.pdf",
                    "exam": "end",
                    "pages": [
                        {"page": 1, "subject": "physics-1"},
                        {"page": 2, "subject": "physics-1", "continues_previous": True},
                        {"page": 3, "subject": "physics-1"},
                    ],
                }
            ]
        )
        self.assertEqual([[p.page for p in paper.pages] for paper in papers(m)], [[1, 2], [3]])


class Matching(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize("PHYSICS-I"), "physics 1")
        self.assertEqual(normalize("Data & Society"), "data and society")

    def test_subjects_match_by_name_and_alias_never_by_code(self):
        m = manifest()
        self.assertEqual(match_subject(m, "PHYSICS - I"), "physics-1")
        self.assertEqual(match_subject(m, "Applied physics"), "physics-1")
        self.assertEqual(match_subject(m, "B.Tech Fundamental Of Programming Language (CS101)"), "fundamentals-of-programming")
        self.assertIsNone(match_subject(m, "Environmental Science"))
        self.assertIsNone(match_subject(m, None))

    def test_exam_titles(self):
        self.assertEqual(match_exam("Mid Semester -1 Test"), "mst1")
        self.assertEqual(match_exam("TEST-II"), "mst2")
        self.assertEqual(match_exam("Internal Exam -III"), "mst3")
        self.assertEqual(match_exam("Second Mid-Term Exam"), "mst2")
        self.assertEqual(match_exam("First Class Test"), "mst1")
        self.assertEqual(match_exam("2nd Term exam"), "mst2")
        self.assertEqual(match_exam("UT-1 Examination"), "mst1")
        self.assertEqual(match_exam("Internal -1"), "mst1")
        self.assertEqual(match_exam("TestI"), "mst1")  # the number glued to the word
        self.assertEqual(match_exam("TESTII"), "mst2")
        self.assertEqual(match_exam("MSTIII"), "mst3")
        self.assertIsNone(match_exam("Testing"))
        # An internal test is a mid-semester test, however the number is written.
        for title, kind in [("Internal Test 1", "mst1"), ("II Internal Test", "mst2"), ("IInd Internal Test", "mst2"),
                            ("I Internal", "mst1"), ("IIIrd Internal", "mst3"), ("Internal Test No. 2", "mst2"),
                            ("InternalTestII", "mst2"), ("Second Internal Examination", "mst2"), ("2nd Internal", "mst2")]:
            self.assertEqual(match_exam(title), kind, title)
        self.assertIsNone(match_exam("Internal Test"))  # no number: held back "no test number"
        self.assertIsNone(match_exam("3 Semester Examination"))
        self.assertEqual(match_exam("Semester II Internal Test I"), "mst1")  # II is the semester
        self.assertEqual(match_exam("INTERNAL TEST - 2nd"), "mst2")
        self.assertEqual(match_exam("3rd Semester Class Test 1"), "mst1")
        self.assertEqual(match_exam("End Semester Examination"), "end")
        self.assertIsNone(match_exam("Quiz"))


if __name__ == "__main__":
    unittest.main()
