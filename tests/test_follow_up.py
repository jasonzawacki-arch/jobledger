"""Issue #969: the board card's 'Follow up' shortcut counts one week ahead and never lands on a
weekend.

The rule is a pure function in src/util.ts (followUpDay), so it is table-tested through
tools/ts_eval.mjs for all seven weekdays — the weekday a week lands on is the whole point of the
change, so every one of them has to be covered. Skipped when Node is not installed.
"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
UTIL = ROOT / "src" / "util.ts"
APP = ROOT / "src" / "app.ts"

# The week of Mon 2026-12-07 to Sun 2026-12-13, one entry per weekday: what the board's button
# sets when it is pressed that day. A week after a Saturday or a Sunday is a weekend day again, so
# those two move forward to the Monday.
WEEKDAYS = [
    ("Mon", "2026-12-07", "2026-12-14"),
    ("Tue", "2026-12-08", "2026-12-15"),
    ("Wed", "2026-12-09", "2026-12-16"),
    ("Thu", "2026-12-10", "2026-12-17"),
    ("Fri", "2026-12-11", "2026-12-18"),
    ("Sat", "2026-12-12", "2026-12-21"),
    ("Sun", "2026-12-13", "2026-12-21"),
]


def ts(fn, calls):
    """Run fn from src/util.ts on each argument list, the way test_matcher_parity.py runs the matcher."""
    out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(UTIL), fn],
                         input=json.dumps(calls), capture_output=True, text=True, timeout=120, cwd=ROOT)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


@unittest.skipUnless(NODE, "needs node")
class FollowUpDay(unittest.TestCase):
    def test_the_table_covers_all_seven_weekdays(self):
        self.assertEqual([name for name, _today, _want in WEEKDAYS],
                         ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])

    def test_a_week_ahead_never_lands_on_a_weekend(self):
        got = ts("followUpDay", [[today] for _name, today, _want in WEEKDAYS])
        for (name, today, want), result in zip(WEEKDAYS, got):
            self.assertEqual(result, want, "%s (%s)" % (name, today))

    def test_a_week_that_crosses_new_year_moves_to_the_monday(self):
        # A week after Sat 2026-12-26 is Sat 2027-01-02, so the follow-up lands on Mon 2027-01-04.
        self.assertEqual(ts("followUpDay", [["2026-12-26"]]), ["2027-01-04"])

    def test_a_leap_day_that_is_a_weekday_is_kept(self):
        # A week after Tue 2028-02-22 is Tue 2028-02-29, a real day, so nothing moves.
        self.assertEqual(ts("followUpDay", [["2028-02-22"]]), ["2028-02-29"])

    def test_a_value_that_is_not_a_real_day_is_passed_through(self):
        # Nothing is guessed for a day the calendar does not have; the engine refuses it as before.
        self.assertEqual(ts("followUpDay", [["2026-02-30"], [""]]), ["2026-02-30", ""])

    def test_the_toast_line_names_every_weekday(self):
        want = ["Mon, 7 Dec 2026", "Tue, 8 Dec 2026", "Wed, 9 Dec 2026", "Thu, 10 Dec 2026",
                "Fri, 11 Dec 2026", "Sat, 12 Dec 2026", "Sun, 13 Dec 2026"]
        self.assertEqual(ts("weekdayDate", [[today] for _name, today, _want in WEEKDAYS]), want)

    def test_a_moved_follow_up_reads_as_the_monday_it_landed_on(self):
        self.assertEqual(ts("weekdayDate", [["2026-12-21"]]), ["Mon, 21 Dec 2026"])
        self.assertEqual(ts("weekdayDate", [["2026-02-30"]]), ["2026-02-30"])


class TheBoardShortcut(unittest.TestCase):
    """The two places the rule meets the app: the card button shifts the day and names it in the
    toast, and a date typed into the follow-up field is saved exactly as typed."""

    def test_the_card_button_uses_the_weekday_rule_and_names_the_day(self):
        body = re.search(r"if \(d\.cardFu !== undefined\) \{(.*?)\n  \}", APP.read_text(), re.S)
        self.assertIsNotNone(body, "src/app.ts no longer handles the board's Follow up button")
        self.assertIn("followUpDay(todayIso())", body.group(1))
        self.assertIn("weekdayDate(", body.group(1))

    def test_a_typed_date_is_saved_as_typed(self):
        src = APP.read_text()
        start = src.find("t.matches('[data-fu]')")
        self.assertGreaterEqual(start, 0, "src/app.ts no longer has the follow-up date field")
        typed = src[start:start + 300]
        self.assertIn("follow_up_on: t.value || null", typed)
        self.assertNotIn("followUpDay", typed)


if __name__ == "__main__":
    unittest.main()
