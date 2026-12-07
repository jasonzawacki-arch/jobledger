"""Item #152: the board's Move menu and stage strip already keep closed jobs and the last stage out of
the stage-move paths. These tests read src/app.ts directly (like test_flat_surfaces.py), so they pin
the guards in place without Playwright or a built bundle.

The ReopenClearsStaleFollowUp case (Issue #472) covers the engine rule that a reopen drops a follow-up
date already gone by, on the Python service here; the phone engine (src/engine/local.ts) carries the
same rule and is checked by `npm run typecheck`.
"""
import datetime as dt
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jobledger.db import Database
from jobledger.service import DAY, Tracker

APP_PATH = Path(__file__).resolve().parent.parent / "src" / "app.ts"

T0 = 1_800_000_000.0  # 2027-01-15 08:00 UTC, the fixed start tests/test_service.py uses


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, days):
        self.t += days * DAY


class MoveGuards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = APP_PATH.read_text(encoding="utf-8")

    def test_closed_cards_get_no_move_menu_or_button(self):
        # card(j, false) is the closed-list call; only the draggable (open) branch renders movebtn/movemenu.
        self.assertIn("if (!draggable) return", self.src)
        self.assertIn("card(j, false)", self.src)
        self.assertIn("card(j, true)", self.src)

    def test_strip_counts_and_switches_only_open_jobs(self):
        # The strip is the board's column switch: its counts come from active(), never closed jobs.
        strip = re.search(r"function renderStrip\(\): void \{.*?\n\}", self.src, re.S)
        self.assertIsNotNone(strip)
        self.assertIn("active().filter((j) => j.stage === i).length", strip.group(0))

    def test_advance_is_hidden_for_closed_jobs_and_the_last_stage(self):
        self.assertIn("const advance = !j.closed_reason && j.stage < STAGES.length - 1", self.src)

    def test_one_tap_advance_refuses_closed_jobs_and_the_last_stage(self):
        self.assertIn("if (!S.detail.closed_reason && S.detail.stage < STAGES.length - 1)", self.src)


class ReopenClearsStaleFollowUp(unittest.TestCase):
    """Issue #472: reopening a closed job drops a follow-up date already before today, so the job does
    not come back overdue on Pulse and the board. A date for today or later is kept; a job with no
    date stays without one. The idle nudge then applies as for any open job in that stage. The phone
    engine (Engine.move in src/engine/local.ts) follows the same rule."""

    def make(self):
        clock = Clock()
        db = Database()
        self.addCleanup(db.close)
        return Tracker(db, clock, tz=dt.timezone.utc), clock

    def test_a_past_follow_up_is_cleared_and_the_nudge_takes_over(self):
        t, c = self.make()
        j = t.add_job({"company": "A", "title": "x", "stage": 1})
        t.update_job(j["id"], {"follow_up_on": "2027-01-02"})
        t.close(j["id"], "ghosted")
        got = t.reopen(j["id"])
        self.assertIsNone(got["follow_up_on"])
        self.assertEqual(got["stage"], 1)
        self.assertEqual(got["events"][0]["kind"], "reopened")
        self.assertEqual(got["events"][0]["text"], "Reopened at Applied. Old follow-up date (2 Jan) cleared.")
        # the idle nudge then applies as for any open job in that stage
        c.advance(10)
        g = t.get_job(j["id"])
        self.assertTrue(g["follow_up_due"])
        self.assertTrue(g["reminder_is_nudge"])

    def test_a_future_follow_up_is_kept(self):
        t, _ = self.make()
        j = t.add_job({"company": "A", "title": "x", "stage": 1})
        t.update_job(j["id"], {"follow_up_on": "2027-02-01"})
        t.close(j["id"], "ghosted")
        got = t.reopen(j["id"])
        self.assertEqual(got["follow_up_on"], "2027-02-01")
        self.assertEqual(got["events"][0]["kind"], "reopened")
        self.assertEqual(got["events"][0]["text"], "Reopened at Applied.")
        self.assertFalse(got["follow_up_due"])

    def test_no_follow_up_stays_unset(self):
        t, c = self.make()
        j = t.add_job({"company": "A", "title": "x", "stage": 1})
        t.close(j["id"], "ghosted")
        got = t.reopen(j["id"])
        self.assertIsNone(got["follow_up_on"])
        self.assertEqual(got["events"][0]["text"], "Reopened at Applied.")
        c.advance(10)
        g = t.get_job(j["id"])
        self.assertTrue(g["follow_up_due"])
        self.assertTrue(g["reminder_is_nudge"])

    def test_a_follow_up_dated_today_is_kept(self):
        # Only a date before today is cleared (Issue #472); one set for today is still today's intent.
        t, _ = self.make()
        j = t.add_job({"company": "A", "title": "x", "stage": 1})
        t.update_job(j["id"], {"follow_up_on": "2027-01-15"})
        t.close(j["id"], "ghosted")
        got = t.reopen(j["id"])
        self.assertEqual(got["follow_up_on"], "2027-01-15")
        self.assertEqual(got["events"][0]["text"], "Reopened at Applied.")


if __name__ == "__main__":
    unittest.main()
