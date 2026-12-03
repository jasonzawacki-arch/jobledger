"""The phone engine (src/engine/local.ts) and the Python service (jobledger/service.py) must agree on
what a stage value is: a whole number from 0 to 4. Anything else — a string, a float, a boolean, a
number past either end — is refused with the same words, whichever route carries it and whatever the
job's status. The TypeScript half is skipped when Node is not installed."""
import json, os, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_engine_parity.py` runs like `unittest discover`
from jobledger.db import Database  # noqa: E402
from jobledger.service import Tracker, ValidationError  # noqa: E402

NODE = shutil.which("node")
MESSAGE = "stage must be a number from 0 to 4"

BAD = [5, -1, 4.5, -0.5, 2.5, "2", "0", True, False, None, [], {}]
GOOD = [0, 1, 2, 3, 4]


def run_ts(fn, calls, env=None):
    """Run a module function on JSON input through tools/ts_eval.mjs, the same way the parity tests do."""
    out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/engine/local.ts"), fn],
                         input=json.dumps(calls), capture_output=True, text=True, timeout=120, cwd=ROOT, env=env)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


class StageRule(unittest.TestCase):
    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: 1_800_000_000.0)
        self.j = self.t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})

    def assert_refused(self, stage):
        # /api/jobs/:id/move ...
        with self.assertRaises(ValidationError, msg=stage) as ctx:
            self.t.move(self.j["id"], stage)
        self.assertEqual(str(ctx.exception), MESSAGE, stage)
        # ... and a PATCH {"stage": ...}.
        with self.assertRaises(ValidationError, msg=stage) as ctx:
            self.t.update_job(self.j["id"], {"stage": stage})
        self.assertEqual(str(ctx.exception), MESSAGE, stage)

    def test_a_stage_must_be_a_whole_number_from_0_to_4(self):
        for stage in BAD:
            self.assert_refused(stage)
        # A refused stage is refused whole: the job is exactly where it was, with no event logged.
        got = self.t.get_job(self.j["id"])
        self.assertEqual(got["stage"], 1)
        self.assertEqual([e["kind"] for e in got["events"]], ["created"])

    def test_the_ends_are_still_stages(self):
        self.assertEqual(self.t.move(self.j["id"], 4)["stage"], 4)
        self.assertEqual(self.t.move(self.j["id"], 0)["stage"], 0)
        self.assertEqual(self.t.update_job(self.j["id"], {"stage": 3})["stage"], 3)

    def test_a_closed_job_refuses_a_stage_the_rule_rejects(self):
        # POST /api/jobs/:id/move carries no closed-job guard of its own, so the stage rule has to hold
        # there too: a bad stage on a closed job must not reopen it, move it, or log anything.
        self.t.close(self.j["id"], "rejected")
        for stage in (5, -1, 2.5, "2"):
            with self.assertRaises(ValidationError, msg=stage) as ctx:
                self.t.move(self.j["id"], stage)
            self.assertEqual(str(ctx.exception), MESSAGE, stage)
        got = self.t.get_job(self.j["id"])
        self.assertEqual((got["stage"], got["closed_reason"]), (1, "rejected"))
        self.assertEqual([e["kind"] for e in got["events"]], ["closed", "created"])

    def test_a_valid_stage_reopens_a_closed_job(self):
        # Not a refusal, by design: the board hides Move on a closed card, and POST /reopen is exactly
        # this move at the job's own stage — refusing closed jobs here would break Reopen.
        self.t.close(self.j["id"], "rejected")
        got = self.t.move(self.j["id"], 2)
        self.assertIsNone(got["closed_reason"])
        self.assertEqual(got["stage"], 2)
        self.assertEqual([e["text"] for e in got["events"]], ["Reopened at Screen.", "Rejected.", "Applied."])


@unittest.skipUnless(NODE, "needs node")
class StageRuleParity(unittest.TestCase):
    def test_the_phone_engine_refuses_the_same_values_with_the_same_words(self):
        """Engine.move and Engine.updateJob throw exactly what stageError() names, so proving it here
        proves what /api/jobs/:id/move and a PATCH answer on the phone."""
        self.assertEqual(run_ts("stageError", [[v] for v in BAD + GOOD]), [MESSAGE] * len(BAD) + [None] * len(GOOD))


@unittest.skipUnless(NODE, "needs node")
class InterviewZoneNote(unittest.TestCase):
    """An interview's .ics DESCRIPTION now names the zone its floating local times belong to, so a
    reminder that moved after a trip has its cause on record. The zone is the tz the app sends with
    the download, else the device's own resolved zone — read from Intl, fixed here through TZ."""

    def test_the_note_states_the_zone_in_the_words_the_item_asks_for(self):
        self.assertEqual(run_ts("interviewZoneNote", [["America/New_York"], ["UTC"]]), [
            "Time shown in your phone's zone when exported: America/New_York",
            "Time shown in your phone's zone when exported: UTC",
        ])

    def test_the_zone_is_the_one_the_download_carries_and_else_the_device_zone(self):
        # A tz parameter wins: it is the zone the app showed the times in. Without one, the device's
        # own resolved zone is named — fixed here with the same TZ hook, not guessed from the caller.
        env = {**os.environ, "TZ": "Asia/Tokyo"}
        self.assertEqual(run_ts("calendarZone", [["Europe/Paris"], [""], [None]], env=env),
                         ["Europe/Paris", "Asia/Tokyo", "Asia/Tokyo"])


if __name__ == "__main__":
    unittest.main()
