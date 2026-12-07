"""Browser test for Issue #473: Pulse holds its weekly chart and percentages below three applied jobs.

The same harness as tests/test_ui.py (a real browser against a real server), kept in its own small
module so the counting panels have a focused test of their own: response rate, median days to reply
and the by-source Rate column show the counts and say the number is too early to read from one or
two applications, and the engine's own figures render as before once three jobs have been applied
to. Skipped when Playwright or the built UI is missing, exactly like tests/test_ui.py.
"""
import os, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DIST = Path(__file__).resolve().parent.parent / "dist" / "index.html"
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

from tests.test_api import Server


@unittest.skipUnless(sync_playwright and DIST.exists(), "needs playwright and `npm run build`")
class PulseEarly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close(); cls.pw.stop()

    def setUp(self):
        self.s = Server()
        self.errors = []

    def tearDown(self):
        self.s.stop()

    def page(self):
        ctx = self.browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.s.base + "/")
        pg.wait_for_selector(".board")
        return pg

    def pulse(self, pg):
        pg.click("[data-view=pulse]")
        pg.wait_for_selector(".tiles")

    def tile(self, pg, name):
        """A tile's whole text, found by its own label ("Heard back", "Days to a reply")."""
        return pg.inner_text(".tile:has(.mono:text('%s'))" % name)

    def tile_value(self, pg, name):
        return pg.inner_text(".tile:has(.mono:text('%s')) .v" % name)

    def rates(self, pg):
        """The by-source table's Rate column, one entry per row."""
        return pg.eval_on_selector_all(".srct tbody tr td:last-child", "els => els.map((e) => e.textContent.trim())")

    def test_pulse_early_counts_show_and_percentages_wait_for_three(self):
        import datetime as dt
        pg = self.page()
        now = dt.date.today()
        monday = now - dt.timedelta(days=now.weekday())
        applied_at = int(dt.datetime.combine(monday, dt.time(12), dt.timezone.utc).timestamp())

        def summary(n, replied):
            """A backup of n applications made this week; the first `replied` reached a screen two days later."""
            jobs, events = [], []
            for i in range(1, n + 1):
                heard = i <= replied
                stage = 2 if heard else 1
                jobs.append({"id": i, "company": "Apply Co %d" % i, "title": "Analyst", "location": "", "pay": "", "url": "",
                             "posted_on": "", "description": "", "stage": stage, "max_stage": stage, "closed_reason": None,
                             "follow_up_on": None, "source": "Referral", "created_at": applied_at, "updated_at": applied_at,
                             "stage_changed_at": applied_at + (2 * 86400 if heard else 0)})
                events.append({"id": i, "job_id": i, "at": applied_at, "kind": "created", "text": "Applied."})
                if heard:
                    events.append({"id": 100 + i, "job_id": i, "at": applied_at + 2 * 86400, "kind": "stage",
                                   "text": "Moved from Applied to Screen."})
            return {"app": "jobledger", "version": 1, "jobs": jobs, "events": events}

        def restore(n, replied):
            self.assertEqual(self.s.call("POST", "/api/restore", summary(n, replied))[0], 200)
            pg.reload()
            pg.wait_for_selector(".board")

        # 1 applied, 1 heard back: a rate of 100% from one data point reads as a promise
        restore(1, 1)
        self.pulse(pg)
        self.assertEqual(self.tile_value(pg, "Heard back"), "–")
        self.assertIn("1 of 1 heard back", self.tile(pg, "Heard back"))
        self.assertIn("Too early to read", self.tile(pg, "Heard back"))
        self.assertEqual(self.tile_value(pg, "Days to a reply"), "–")
        self.assertIn("1 of 1 heard back", self.tile(pg, "Days to a reply"))
        self.assertIn("Too early to read", self.tile(pg, "Days to a reply"))
        self.assertEqual(self.rates(pg), ["Too early to read"])
        self.assertNotIn("%", pg.inner_text(".srct"))
        weekly = pg.locator(".panel:has(h3:text('Applications per week'))")
        self.assertIn("No data yet", weekly.inner_text())
        self.assertEqual(weekly.locator(".wk").count(), 0)

        # 2 applied, 1 heard back: still a single data point
        restore(2, 1)
        self.pulse(pg)
        self.assertEqual(self.tile_value(pg, "Heard back"), "–")
        self.assertIn("1 of 2 heard back", self.tile(pg, "Heard back"))
        self.assertIn("Too early to read", self.tile(pg, "Days to a reply"))
        self.assertEqual(self.rates(pg), ["Too early to read"])
        self.assertIn("No data yet", weekly.inner_text())
        self.assertEqual(weekly.locator(".wk").count(), 0)

        # 3 applied, 1 heard back: the engine's own figures appear as before
        restore(3, 1)
        self.pulse(pg)
        self.assertEqual(self.tile_value(pg, "Heard back"), "33%")
        self.assertIn("1 of 3 applications", self.tile(pg, "Heard back"))
        self.assertEqual(self.tile_value(pg, "Days to a reply"), "2")
        self.assertIn("median, applied to first answer", self.tile(pg, "Days to a reply"))
        self.assertEqual(self.rates(pg), ["33%"])
        self.assertNotIn("Too early to read", pg.inner_text("body"))
        self.assertEqual(weekly.locator(".wk").count(), 8)
        self.assertEqual(weekly.locator(".wk:last-child b").inner_text(), "3")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
