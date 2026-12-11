"""The phone engine's updateJob (src/engine/local.ts) must write a follow-up event and touch updated_at only
when the follow-up date actually changes. Re-saving the same date, or clearing a date that is already
empty, adds nothing: events count as job activity in view(), so they would reset idle_days. The engine is
driven through tools/ts_engine.mjs with a fixed clock, so updated_at is exact."""
import json, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
STORED_AT = 1_700_000_000  # when the job was last touched
NOW = 1_700_100_000        # the clock when the PATCH arrives


def job(jid, *, follow_up_on=None):
    return {
        "id": jid, "company": "Acme Corp", "title": "Data Analyst", "location": "Boston", "pay": "", "url": "",
        "posted_on": "", "description": "", "source": "", "stage": 1, "max_stage": 1, "closed_reason": None,
        "follow_up_on": follow_up_on, "stage_changed_at": STORED_AT, "created_at": STORED_AT, "updated_at": STORED_AT,
    }


def data(*jobs):
    return {"app": "jobledger", "version": 1, "jobs": list(jobs), "events": [], "contacts": [], "prep": [],
            "interviews": [], "resume": ""}


def run_edits(start, calls):
    argv = [NODE, str(ROOT / "tools/ts_engine.mjs"), str(ROOT / "src/engine/local.ts")]
    out = subprocess.run(argv, input=json.dumps({"data": start, "now": NOW, "calls": calls}),
                         capture_output=True, text=True, timeout=120, cwd=ROOT)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def follow_events(result):
    return [e for e in result["data"]["events"] if e["kind"] == "follow_up"]


@unittest.skipUnless(NODE, "needs node")
class FollowUpOnlyWhenItChanges(unittest.TestCase):
    def test_the_same_date_adds_no_event_and_leaves_updated_at_alone(self):
        out = run_edits(data(job(1, follow_up_on="2026-12-10")),
                        [["updateJob", [1, {"follow_up_on": "2026-12-10"}]]])
        self.assertNotIn("error", out["results"][0])
        self.assertEqual(follow_events(out), [])
        self.assertEqual(out["data"]["jobs"][0]["updated_at"], STORED_AT)
        self.assertEqual(out["data"]["jobs"][0]["follow_up_on"], "2026-12-10")

    def test_a_changed_date_adds_exactly_one_event_with_the_current_wording(self):
        out = run_edits(data(job(1, follow_up_on="2026-12-10")),
                        [["updateJob", [1, {"follow_up_on": "2026-12-20"}]]])
        self.assertNotIn("error", out["results"][0])
        events = follow_events(out)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["text"], "Follow-up set for 2026-12-20.")
        self.assertEqual(events[0]["job_id"], 1)
        self.assertEqual(out["data"]["jobs"][0]["follow_up_on"], "2026-12-20")
        self.assertEqual(out["data"]["jobs"][0]["updated_at"], NOW)

    def test_clearing_a_date_adds_one_cleared_event(self):
        out = run_edits(data(job(1, follow_up_on="2026-12-10")),
                        [["updateJob", [1, {"follow_up_on": None}]]])
        events = follow_events(out)
        self.assertEqual([e["text"] for e in events], ["Follow-up date cleared."])
        self.assertIsNone(out["data"]["jobs"][0]["follow_up_on"])
        self.assertEqual(out["data"]["jobs"][0]["updated_at"], NOW)

    def test_null_to_null_adds_nothing(self):
        for empty in (None, ""):
            with self.subTest(empty=empty):
                out = run_edits(data(job(1)), [["updateJob", [1, {"follow_up_on": empty}]]])
                self.assertNotIn("error", out["results"][0])
                self.assertEqual(follow_events(out), [])
                self.assertEqual(out["data"]["jobs"][0]["updated_at"], STORED_AT)
                self.assertIsNone(out["data"]["jobs"][0]["follow_up_on"])

    def test_a_same_date_with_a_real_edit_still_saves_the_edit_without_a_follow_up_event(self):
        out = run_edits(data(job(1, follow_up_on="2026-12-10")),
                        [["updateJob", [1, {"follow_up_on": "2026-12-10", "company": "Globex"}]]])
        self.assertEqual(follow_events(out), [])
        self.assertEqual(out["data"]["jobs"][0]["company"], "Globex")
        self.assertEqual(out["data"]["jobs"][0]["updated_at"], NOW)


if __name__ == "__main__":
    unittest.main()
