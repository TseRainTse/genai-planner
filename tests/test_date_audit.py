"""Offline tests for the missed-date check (date_audit.py). Run with the project's Python and -I.

All snapshots are fictional and live in the system temp folder.
"""

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(ROOT))
SPEC = importlib.util.spec_from_file_location("date_audit", ROOT / "date_audit.py")
audit = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = audit
SPEC.loader.exec_module(audit)

TODAY = date(2030, 11, 21)
NOW = datetime(2030, 11, 21, 12, 0, tzinfo=timezone.utc)

COURSE_PAGE = """### Short Tests
We will have 3 short tests.
The dates for these tests are as follows:
- Tue, 19.11.2030, 6:30 - 7:30 PM, Rooms TBA
- Tue, 14.01.2031, 6:30 - 7:30 PM, Rooms TBA
- Tue, 28.01.2031, 6:30 - 7:30 PM, Rooms TBA
Registration for the tests is mandatory.
Remark: The lecture on Thu, 05.12.2030 (Dies Academicus) will take place.
- in the last week of the lecture period (05/06.02.2031) there is an optional question time to prepare for the exam.
5. When will the assignments and project presentations be held?
Mid-term presentations: week of 09.12.2030
"""


class DatesTest(unittest.TestCase):
    def test_dates_in_common_formats(self):
        cases = {
            "Tue, 12.01.2031, 6:30 PM": [date(2031, 1, 12)],
            "Optional bonus test 3: December 10th": [date(2030, 12, 10)],
            "Optional bonus test 4: January 14th": [date(2031, 1, 14)],  # nearest year
            "planned on 23rd of November, 18:00": [date(2030, 11, 23)],
            "Registration: March 17, 2031 - March 31, 2031": [date(2031, 3, 17), date(2031, 3, 31)],
            "am 5. Dezember 2030": [date(2030, 12, 5)],
            "deadline 2030-12-02": [date(2030, 12, 2)],
            "weeks of 18.01.2031 and 25.01.2031": [date(2031, 1, 18), date(2031, 1, 25)],
            "Theorem 5.17 and version 4.5": [],
            "you may 3 times": [],
            "it is due 12:30": [],
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(audit.dates_in(text, TODAY), expected)

    def test_leads_use_the_list_intro_but_not_a_neighbouring_line(self):
        found = {(l["date"], l["week_of"]) for l in audit.leads(COURSE_PAGE, TODAY)}
        self.assertIn((date(2031, 1, 14), False), found)          # "these tests" introduces the list
        self.assertIn((date(2031, 1, 28), False), found)
        self.assertIn((date(2030, 12, 9), True), found)           # week of …
        self.assertIn((date(2031, 2, 6), False), found)           # "exam" in the line itself; not a "week of"
        self.assertNotIn(date(2030, 12, 5), {d for d, _ in found})  # a lecture next to "tests" text
        lead = next(l for l in audit.leads(COURSE_PAGE, TODAY) if l["date"] == date(2031, 1, 14))
        self.assertTrue(lead["text"].startswith("The dates for these tests are as follows: … - Tue, 14.01.2031"))


class AuditTest(unittest.TestCase):
    def setUp(self):
        saved_mkdir = os.mkdir
        with patch("tempfile._os.mkdir", side_effect=lambda path, mode=0o777, **kwargs:
                   saved_mkdir(path, 0o777, **kwargs)):
            self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        old = self.root / "检查" / "2030-11-20_233000_000000"
        old.mkdir(parents=True)
        (old / "receipt.json").write_text(json.dumps({"pages": []}), encoding="utf-8")
        self.run = self.root / "检查" / "2030-11-21_170000_000000"
        self.run.mkdir()
        (self.root / "检查" / "2030-11-21_233000_000000").mkdir()  # still running: no receipt
        (self.root / "检查" / "artemis-forum-2030-11-30").mkdir()   # not a collect run
        page = self.run / "moodle-900001-page.json"
        page.write_text(json.dumps({"title": "Course", "text": COURSE_PAGE, "links": []}), encoding="utf-8")
        posts = self.run / "artemis-901-channel-5-posts-0.json"
        posts.write_text(json.dumps({"posts": [
            {"title": "Short Test 2", "content": "The second short test is planned on 16th of December, 18:00.",
             "author_role": "INSTRUCTOR", "url": "https://artemis.tum.de/courses/901/communication?postId=1",
             "answers": [{"content": "Is there an exam on 20th of December?", "author_role": "STUDENT"}]},
        ]}), encoding="utf-8")
        outside = self.root / "elsewhere.json"
        outside.write_text(json.dumps({"text": "Exam on 03.12.2030"}), encoding="utf-8")
        (self.run / "receipt.json").write_text(json.dumps({"pages": [
            {"course_key": "IMG0001", "course_id": 900001, "paths": [str(page), str(outside)]},
            {"course_key": "IMG0001", "course_id": 901, "source": "artemis", "paths": [str(posts)]},
        ]}), encoding="utf-8")
        self.grouped = {
            "a": {"course_key": "IMG0001", "kind": "exam", "due_at": "2031-01-14T17:30:00+00:00", "raw_due": None},
            "b": {"course_key": "IMG0001", "kind": "project", "due_at": None, "raw_due": "2030-12-09 那周（具体哪天待定）"},
            "c": {"course_key": "IMG0002", "kind": "exam", "due_at": "2031-01-28T17:30:00+00:00", "raw_due": None},  # other course
        }

    def check(self, **kwargs):
        return audit.audit(self.root, grouped=self.grouped, now=NOW, **kwargs)

    def test_latest_finished_run_and_only_uncovered_staff_dates(self):
        result = self.check()
        self.assertEqual(result["run"], "2030-11-21_170000_000000")
        found = [(c["date"], c["week_of"]) for c in result["candidates"]]
        self.assertEqual(found, [("2030-12-16", False), ("2031-01-28", False), ("2031-02-06", False)])
        artemis = result["candidates"][0]["sources"][0]
        self.assertEqual(artemis["url"], "https://artemis.tum.de/courses/901/communication?postId=1")
        page = result["candidates"][1]["sources"][0]
        self.assertEqual(page["url"], "https://www.moodle.tum.de/course/view.php?id=900001")

    def test_an_item_of_another_kind_on_that_day_does_not_cover_an_exam(self):
        # Codex review 2026-11-27: an assignment due on the day of a newly announced exam, or
        # anywhere in an announced exam week, used to hide the lead.
        self.grouped["a"]["kind"] = "assignment"
        self.grouped["b"]["kind"] = "assignment"
        found = [(c["date"], c["week_of"]) for c in self.check()["candidates"]]
        self.assertIn(("2031-01-14", False), found)
        self.assertIn(("2030-12-09", True), found)
        # Re-review 2026-11-27: a weekly quiz that day does not cover a short test or exam either.
        self.grouped["a"]["kind"] = "quiz"
        self.assertIn(("2031-01-14", False), [(c["date"], c["week_of"]) for c in self.check()["candidates"]])
        self.grouped["a"]["kind"] = "exam"
        self.assertNotIn(("2031-01-14", False), [(c["date"], c["week_of"]) for c in self.check()["candidates"]])

    def test_lead_categories(self):
        self.assertEqual(audit.categories("Exam registration deadline: 15.01."), ["exam", "registration"])
        self.assertEqual(audit.categories("Assignment 2 due on 3.12."), ["deadline"])
        self.assertEqual(audit.categories("Bonus test review deadline"), ["exam", "deadline"])
        self.assertEqual(audit.categories("Final presentations"), ["presentation"])
        today = audit.date(2030, 11, 21)
        intro = "The dates for these tests are as follows:\n- 12.01.2031\n"
        self.assertEqual(audit.leads(intro, today)[0]["kinds"], ["exam"])

    def test_what_covers_which_lead(self):
        day = {date(2031, 1, 15)}
        kinds = lambda text: audit.leads(text, audit.date(2030, 11, 21))[0]["kinds"]
        self.assertFalse(audit._covered(kinds("Final exam: 15.01.2031"), day, {date(2031, 1, 15): {"quiz"}}))
        self.assertFalse(audit._covered(kinds("Exam registration deadline: 15.01.2031"), day,
                                        {date(2031, 1, 15): {"assignment"}}))
        self.assertTrue(audit._covered(kinds("Exam registration deadline: 15.01.2031"), day,
                                       {date(2031, 1, 15): {"registration"}}))
        self.assertTrue(audit._covered(kinds("Assignment 3 due 15.01.2031"), day, {date(2031, 1, 15): {"assignment"}}))

    def test_dismissals_hide_a_date_and_are_checked(self):
        first = self.check()["candidates"]
        ident = next(c["id"] for c in first if c["date"] == "2031-02-06")
        with patch.object(audit, "audit", side_effect=lambda root, **kw: audit_original(root, grouped=self.grouped, now=NOW)):
            audit.dismiss(self.root, [ident], "答疑课，不是考核", now=NOW)
            with self.assertRaises(audit.AuditError):
                audit.dismiss(self.root, ["0123456789ab"], "x", now=NOW)
            with self.assertRaises(audit.AuditError):
                audit.dismiss(self.root, [first[0]["id"]], " ", now=NOW)
        stored = json.loads((self.root / audit.DISMISSED_FILE).read_text(encoding="utf-8"))
        self.assertEqual(stored["dismissed"][ident]["reason"], "答疑课，不是考核")
        self.assertNotIn("2031-02-06", [c["date"] for c in self.check()["candidates"]])

    def test_a_damaged_dismissal_file_is_never_overwritten(self):
        path = self.root / audit.DISMISSED_FILE
        path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(audit.AuditError):
            self.check()
        self.assertEqual(path.read_text(encoding="utf-8"), "{broken")

    def test_no_snapshots_yet(self):
        empty = self.root / "empty"
        empty.mkdir()
        self.assertEqual(audit.audit(empty, grouped={}, now=NOW)["candidates"], [])

    def test_reading_writes_nothing(self):
        before = {str(p): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.check()
        self.assertEqual(before, {str(p): p.read_bytes() for p in self.root.rglob("*") if p.is_file()})


audit_original = audit.audit

if __name__ == "__main__":
    unittest.main()
