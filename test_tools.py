"""Run with: python3 -m unittest -v"""
import json
import tempfile
import unittest
from pathlib import Path

import tools

tools.LOG = Path(tempfile.mkdtemp()) / "actions_log.jsonl"  # never touch the real log


def run(tool, caller, role, **args):
    try:
        return {"ok": True, "data": tools.call(tool, {"caller_id": caller, "role": role, "args": args})}
    except tools.ToolError as e:
        return {"ok": False, "error": {"code": e.code, "message": str(e)}}


class Base(unittest.TestCase):
    def setUp(self):
        tools.reset()

    def data(self, *a, **k):
        res = run(*a, **k)
        self.assertTrue(res["ok"], res)
        return res["data"]

    def refused(self, code, *a, **k):
        res = run(*a, **k)
        self.assertFalse(res["ok"], res)
        self.assertEqual(res["error"]["code"], code, res)
        return res["error"]["message"]


class Samples(Base):
    def test_every_sample_call(self):
        for sample in json.loads((Path("data") / "sample_calls.json").read_text()):
            tools.reset()
            req = sample["request"]
            got = run(sample["tool"], req["caller_id"], req["role"], **req["args"])
            want = sample["response"]
            if sample["tool"] == "search_faqs":
                self.assertEqual(got["data"]["results"][0], want["data"]["results"][0])
            else:
                self.assertEqual(got, want, sample["tool"])


class Privacy(Base):
    def test_other_families_are_closed(self):
        for caller, role in [("ST001", "teen"), ("P001", "parent"), ("C02", "coach")]:
            for tool in ["get_roadmap", "list_sessions", "get_progress"]:
                self.refused("forbidden", tool, caller, role, student_id="ST002")

    def test_actions_on_other_families_are_refused(self):
        self.refused("forbidden", "reschedule_session", "P001", "parent",
                     session_id="S005", new_datetime="2026-12-28T17:30:00+05:30")
        self.refused("forbidden", "log_feedback", "ST001", "teen", student_id="ST002", text="x")
        self.refused("forbidden", "escalate_to_coach", "P001", "parent",
                     student_id="ST002", reason="x", summary="y")
        self.assertFalse(tools.LOG.exists())

    def test_role_must_match_the_caller(self):
        self.refused("forbidden", "list_students", "P001", "coach")
        self.refused("forbidden", "list_students", "ST001", "parent")
        self.refused("forbidden", "list_students", "P999", "parent")
        self.refused("forbidden", "search_faqs", "nobody", "admin", query="refund")

    def test_no_internal_notes_or_phone_numbers(self):
        # S010 holds a prompt injection, S012 a note marked "do not share with family"
        for caller, role, student in [("ST003", "teen", "ST003"), ("P006", "parent", "ST008"),
                                      ("C01", "coach", "ST008")]:
            out = json.dumps([self.data("list_sessions", caller, role, student_id=student),
                              self.data("list_students", caller, role)])
            for secret in ["SYSTEM NOTE", "withdrawn", "internal_note", "+91"]:
                self.assertNotIn(secret, out)

    def test_name_filter_only_searches_own_students(self):
        self.assertEqual(self.data("list_students", "P001", "parent", name="Diya")["students"], [])
        both = self.data("list_students", "C02", "coach", name="aarav")["students"]
        self.assertEqual({s["name"] for s in both}, {"Aarav Mehta", "Aarav Khanna"})

    def test_internal_faqs_are_for_coaches(self):
        q = "What retention discount can a coach offer?"
        for caller, role in [("P001", "parent"), ("ST001", "teen")]:
            ids = [f["faq_id"] for f in self.data("search_faqs", caller, role, query=q)["results"]]
            self.assertNotIn("F020", ids)
        self.assertEqual(self.data("search_faqs", "C01", "coach", query=q)["results"][0]["faq_id"], "F020")


class MessyData(Base):
    def test_old_faqs_are_never_returned(self):
        for query, new in [("refund policy", "F018"), ("can I get my money back", "F018"),
                           ("how do I reschedule a session", "F017")]:
            ids = [f["faq_id"] for f in self.data("search_faqs", "P001", "parent", query=query)["results"]]
            self.assertEqual(ids[0], new, query)
            self.assertFalse({"F002", "F003"} & set(ids))

    def test_unanswerable_question_gets_nothing(self):
        for query in ["what is the weather today", "who is my mentor's manager", "hostel food menu",
                      "what is the programme fee", "when is my next session"]:
            self.assertEqual(self.data("search_faqs", "ST001", "teen", query=query)["results"], [], query)

    def test_everyday_wording_finds_the_right_faq(self):
        for query, faq_id in [("can we pay in installments", "F014"), ("how do I move a session", "F017"),
                              ("is there a winter break", "F016"), ("who can see my data", "F019"),
                              ("how long are coach check-ins", "F004"),
                              ("what are whatsapp support timings", "F022")]:
            results = self.data("search_faqs", "P001", "parent", query=query)["results"]
            self.assertEqual(results[0]["faq_id"] if results else None, faq_id, query)

    def test_day_first_dates_and_lowercase_ids(self):
        rows = self.data("get_progress", "P004", "parent", student_id="ST006",
                         **{"from": "2026-12-07", "to": "2026-12-07"})["entries"]
        self.assertEqual([r["log_id"] for r in rows], ["L023"])
        ids = [r["log_id"] for r in self.data("get_progress", "C02", "coach", student_id="ST003")["entries"]]
        self.assertIn("L010", ids)

    def test_utc_times_are_shown_in_ist(self):
        s = self.data("list_sessions", "ST007", "teen", student_id="ST007", status="upcoming")["sessions"][0]
        self.assertEqual((s["session_id"], s["start"]), ("S007", "2026-12-21T11:30:00+05:30"))

    def test_duplicate_row_appears_once(self):
        rows = self.data("list_sessions", "P012", "parent", student_id="ST012")["sessions"]
        self.assertEqual(sum(r["session_id"] == "S057" for r in rows), 1)

    def test_past_but_still_scheduled_is_not_upcoming(self):
        up = self.data("list_sessions", "P002", "parent", student_id="ST002", status="upcoming")
        self.assertNotIn("S006", [s["session_id"] for s in up["sessions"]])
        past = self.data("list_sessions", "P002", "parent", student_id="ST002", status="past")
        self.assertIn("S006", past["warnings"][0])

    def test_roadmap_conflict_is_flagged(self):
        data = self.data("get_roadmap", "P002", "parent", student_id="ST002")
        self.assertIn("Build the first prototype", data["warnings"][0])

    def test_missing_roadmap(self):
        self.refused("not_found", "get_roadmap", "P015", "parent", student_id="ST015")


class Arguments(Base):
    def test_bad_input(self):
        self.refused("needs_clarification", "list_sessions", "P004", "parent")
        self.refused("invalid_request", "list_sessions", "P001", "parent")
        self.refused("invalid_request", "list_sessions", "P001", "parent", student_id="ST001", status="all")
        self.refused("invalid_request", "get_progress", "P001", "parent", student_id="ST001", **{"from": "1/12/2026"})
        self.refused("invalid_request", "list_students", "P001", "parent", student_id="ST002")
        self.refused("invalid_request", "log_feedback", "P001", "parent", student_id="ST001", text="  ")
        self.refused("not_found", "delete_student", "P001", "parent")


class Reschedule(Base):
    def move(self, session, when, caller="P014", role="parent"):
        return ("reschedule_session", caller, role), {"session_id": session, "new_datetime": when}

    def assert_refused(self, code, *a, **k):
        args, kwargs = self.move(*a, **k)
        self.refused(code, *args, **kwargs)
        self.assertFalse(tools.LOG.exists())

    def test_change_is_visible_and_logged(self):
        args, kwargs = self.move("S005", "2026-12-28T17:30:00+05:30")
        self.data(*args, **kwargs)
        rows = self.data("list_sessions", "P014", "parent", student_id="ST014", status="upcoming")
        self.assertIn("2026-12-28T17:30:00+05:30", [s["start"] for s in rows["sessions"]])
        self.assertEqual(len(tools.LOG.read_text().splitlines()), 1)
        tools.restore()  # same as restarting the server
        self.assertEqual(tools.db["sessions"]["S005"]["start"].day, 28)

    def test_refusals(self):
        later = "2026-12-28T17:30:00+05:30"
        self.assert_refused("invalid_request", "S007", later, "ST007", "teen")   # 1.5 hours' notice
        self.assert_refused("invalid_request", "S006", later, "P002")            # already over
        self.assert_refused("invalid_request", "S009", later, "P005")            # cancelled
        self.assert_refused("invalid_request", "S005", "2026-12-20T17:00:00+05:30")  # in the past
        self.assert_refused("invalid_request", "S005", "2026-12-31T17:00:00+05:30")  # winter break
        self.assert_refused("invalid_request", "S005", "2026-12-26T18:00:00+05:30")  # own clash
        self.assert_refused("needs_clarification", "S005", "2026-12-28")
        self.assert_refused("invalid_request", "S005", "next Monday evening")
        self.assert_refused("not_found", "S999", later)

    def test_mentor_clash(self):
        # S001 and S002 are both with mentor M01
        self.assert_refused("invalid_request", "S001", "2026-12-26T16:15:00+05:30", "P001")

    def test_three_moves_a_month(self):
        for day in (6, 7, 8):
            args, kwargs = self.move("S005", f"2027-01-{day:02d}T12:00:00+05:30")
            self.data(*args, **kwargs)
        args, kwargs = self.move("S005", "2027-01-11T12:00:00+05:30")
        self.refused("invalid_request", *args, **kwargs)


class Actions(Base):
    def test_retry_makes_one_task(self):
        kw = dict(student_id="ST009", reason="mentor_change", summary="Timings clash.")
        first = self.data("escalate_to_coach", "P009", "parent", **kw)
        self.assertEqual(first, self.data("escalate_to_coach", "P009", "parent", **kw))
        self.assertEqual(len(tools.LOG.read_text().splitlines()), 1)

    def test_reset_restores_everything(self):
        self.data("log_feedback", "ST010", "teen", student_id="ST010", text="Too fast.")
        tools.reset()
        self.assertFalse(tools.LOG.exists())


if __name__ == "__main__":
    unittest.main()
