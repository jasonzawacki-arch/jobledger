"""The follow-up reminder's next morning is a calendar day, not 24 hours (Issue #554).

On the night the clocks change, adding 24 hours to 09:00 lands at 08:00 or 10:00 local. The Python
twin (_next_morning) adds a calendar day and stays at 09:00, so the phone engine must use a calendar
day too: new Date(y, m, d + 1, 9, 0). This test drives both engines at 10:00 local on the day before
each 2026 change and checks the .ics start and the Google link name the same 09:00 local instant.
"""
import datetime as dt, os, re, shutil, unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
import sys
sys.path.insert(0, str(ROOT))
from jobledger.db import Database  # noqa: E402
from jobledger.service import Tracker  # noqa: E402
from tests.test_engine_parity import run_engine  # noqa: E402

NODE = shutil.which("node")
NY = ZoneInfo("America/New_York")


@unittest.skipUnless(NODE, "needs node")
class DstReminderParity(unittest.TestCase):
    CASES = [
        # (clock, overdue follow-up date, the 09:00 it must move to)
        (dt.datetime(2026, 3, 7, 10, 0, tzinfo=NY), "2026-03-01", dt.datetime(2026, 3, 8, 9, 0, tzinfo=NY)),
        (dt.datetime(2026, 10, 31, 10, 0, tzinfo=NY), "2026-10-24", dt.datetime(2026, 11, 1, 9, 0, tzinfo=NY)),
    ]

    def _engine(self, clock, follow):
        job = {
            "id": 1, "company": "Acme", "title": "Analyst", "location": "", "pay": "", "url": "",
            "posted_on": "", "description": "", "source": "", "stage": 1, "max_stage": 1,
            "closed_reason": None, "follow_up_on": follow, "stage_changed_at": clock,
            "created_at": clock, "updated_at": clock,
        }
        script = (
            "(() => { const { Engine } = __engine;"
            "const data = { app: 'jobledger', version: 1, jobs: [" + repr(job).replace("None", "null").replace("'", '"') + "],"
            "events: [], contacts: [], prep: [], interviews: [], resume: '' };"
            "const e = new Engine(data, { now: () => " + repr(clock) + " });"
            "console.log(JSON.stringify({ ics: e.calendar(null), link: e.getJob(1).calendar_link })); })();"
        )
        return run_engine(script, env={**os.environ, "TZ": "America/New_York"})

    def test_both_engines_move_an_overdue_reminder_to_calendar_day_at_nine(self):
        for clock, follow, expected in self.CASES:
            with self.subTest(clock=clock.isoformat()):
                db = Database()
                self.addCleanup(db.close)
                t = Tracker(db, lambda: clock.timestamp(), tz=NY)
                job = t.add_job({"company": "Acme", "title": "Analyst", "stage": 1, "follow_up_on": follow})
                python_ics = t.calendar(None)
                python_link = t.get_job(job["id"])["calendar_link"]

                engine = self._engine(clock.timestamp(), follow)
                self.assertEqual(engine["ics"], python_ics)
                self.assertEqual(engine["link"], python_link)

                stamps = [dt.datetime.strptime(x, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
                          for x in re.findall(r"DTSTART:(\d{8}T\d{6}Z)", python_ics)]
                self.assertEqual(len(stamps), 1)
                self.assertEqual(stamps[0].astimezone(NY), expected)
                self.assertEqual(stamps[0].astimezone(NY).strftime("%H:%M"), "09:00")

                dates = parse_qs(urlparse(python_link).query)["dates"][0]
                link_start = dt.datetime.strptime(dates.split("/")[0], "%Y%m%dT%H%M%S").replace(tzinfo=NY)
                self.assertEqual(link_start, expected)
                self.assertEqual(link_start.strftime("%H:%M"), "09:00")


if __name__ == "__main__":
    unittest.main()
