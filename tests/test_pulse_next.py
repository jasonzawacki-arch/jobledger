"""Issue #447: the Pulse's Follow-ups due panel when nothing is due.

With at least one open job and nothing due, the panel leads with a calm "Nothing due today." and,
when something is coming, names it on a second line: "Next: <company>, follow-up <day>" or
"Next: <company>, interview <day>". That is the engine's own pulse.next — the earliest upcoming
follow-up or interview (Tracker._next_up in jobledger/service.py and nextUp in src/engine/local.ts,
kept together by tests/test_engine_parity.py). With nothing ahead the panel says the day is clear
and stops; with no open jobs at all it keeps the plainer line from #369. A job due today is due,
not "next". The wording is calm: no exclamation mark, no streak or guilt copy.

Skipped when Playwright or the built UI is missing, like tests/test_ui.py."""
import datetime as dt, json, os, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DIST = Path(__file__).resolve().parent.parent / "dist" / "index.html"
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

from tests.test_api import Server


@unittest.skipUnless(sync_playwright and DIST.exists(), "needs playwright and `npm run build`")
class PulseEmptyState(unittest.TestCase):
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
        ctx = self.browser.new_context(viewport={"width": 1280, "height": 900})
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.s.base + "/")
        pg.wait_for_selector(".board")
        return pg

    def add(self, company, **fields):
        """A job on the board, exactly as the app's own Add form would post it."""
        st, raw = self.s.call("POST", "/api/jobs", {"company": company, "title": "Analyst", **fields})
        self.assertEqual(st, 201, raw)
        return json.loads(raw)["id"]

    def panel(self, pg):
        pg.click("[data-view=pulse]")
        pg.wait_for_selector(".tiles")
        return pg.inner_text("section:has(h3:text('Follow-ups due'))")

    def day_label(self, pg, iso):
        """A day as the Next line writes it: the browser's own locale, in the browser's own zone."""
        return pg.evaluate("""(iso) => {
          const [y, m, d] = iso.split('-').map(Number);
          return new Date(y, m - 1, d).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
        }""", iso)

    def test_a_due_follow_up_is_listed_not_the_empty_state(self):
        # The boundary the empty state must not swallow: a follow-up due today is due and is listed
        # with its Open action, so there is no "Nothing due today." line and nothing to call "next".
        today = dt.date.today().isoformat()
        self.add("Due Co", stage=1, follow_up_on=today)
        panel = self.panel(self.page())
        self.assertIn("Due Co", panel)
        self.assertNotIn("Nothing due today.", panel)
        self.assertNotIn("Next:", panel)
        self.assertEqual(self.errors, [])

    def test_nothing_due_names_the_next_follow_up(self):
        # One open job, its follow-up ten days out: nothing is due, so the day reads clear and the
        # panel says what is coming and when.
        later = (dt.date.today() + dt.timedelta(days=10)).isoformat()
        self.add("Later Co", stage=1, follow_up_on=later)
        pg = self.page()
        panel = self.panel(pg)
        self.assertIn("Nothing due today.", panel)
        self.assertIn("Next: Later Co, follow-up " + self.day_label(pg, later), panel)
        self.assertNotIn("!", panel)  # calm wording: no exclamation mark
        self.assertEqual(self.errors, [])

    def test_nothing_due_with_nothing_ahead_says_only_that(self):
        # A Saved job with no follow-up date and no interview: the day is clear and nothing is named.
        self.add("Quiet Co")
        pg = self.page()
        panel = self.panel(pg)
        self.assertIn("Nothing due today.", panel)
        self.assertNotIn("Next:", panel)
        self.assertNotIn("!", panel)
        self.assertEqual(self.errors, [])

    def test_the_sooner_interview_is_named_over_a_later_follow_up(self):
        # An interview two days out beats a follow-up ten days out, and reads as an interview.
        today = dt.date.today()
        interview_on = (today + dt.timedelta(days=2)).isoformat()
        self.add("Follow Co", stage=1, follow_up_on=(today + dt.timedelta(days=10)).isoformat())
        jid = self.add("Interview Co", stage=1)
        st, raw = self.s.call("POST", "/api/jobs/%d/interviews" % jid,
                              {"starts_at": interview_on + "T14:30", "minutes": 45, "label": "Phone screen"})
        self.assertEqual(st, 201, raw)
        pg = self.page()
        panel = self.panel(pg)
        self.assertIn("Nothing due today.", panel)
        self.assertIn("Next: Interview Co, interview " + self.day_label(pg, interview_on), panel)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
