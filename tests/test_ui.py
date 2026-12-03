"""Browser tests: drive the real UI against a real server. Skipped when Playwright or the built UI is missing."""
import json, os, sys, tempfile, unittest
from pathlib import Path

# `python3 tests/test_ui.py` puts tests/ (not the repo root) on sys.path; add the root so
# `from tests.test_api import Server` resolves the same way it does under unittest discover.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DIST = Path(__file__).resolve().parent.parent / "dist" / "index.html"
SHOTS = os.environ.get("JL_SHOTS")
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

from tests.test_api import Server


# Issue #75: the controls the shared :focus-visible rule must cover, as the selectors the
# stylesheet declares them with, so the assertion can name the element it landed on.
FOCUS_SELECTORS = [".cardbody", ".card", ".step", ".menui", ".movebtn", ".tab", ".strip div", ".linkbtn", ".update-dismiss", ".toast-undo"]
FOCUS_RING = """(sels) => {
  const el = document.activeElement;
  if (!el || el === document.body) return null;
  const cs = getComputedStyle(el);
  return {
    matches: sels.filter((s) => el.matches(s)),
    width: parseFloat(cs.outlineWidth) || 0,
    style: cs.outlineStyle,
    offset: parseFloat(cs.outlineOffset) || 0,
  };
}"""
BORDER = """(sel) => {
  const el = document.querySelector(sel);
  if (!el) return null;
  const cs = getComputedStyle(el);
  return [cs.borderTopStyle, parseFloat(cs.borderTopWidth) || 0];
}"""
# Issue #67: the box a control actually paints, as [width, height], for the 48px touch floor.
SIZE = """(sel) => {
  const el = document.querySelector(sel);
  if (!el) return null;
  const r = el.getBoundingClientRect();
  return [r.width, r.height];
}"""


def utc_stamp(pg, y, mo, d, h, mi):
    """What wall-clock time y-mo-d h:mi in the browser's zone is in UTC, as Google Calendar link dates."""
    import datetime as dt, zoneinfo
    tz = pg.evaluate("Intl.DateTimeFormat().resolvedOptions().timeZone")
    return dt.datetime(y, mo, d, h, mi, tzinfo=zoneinfo.ZoneInfo(tz)).astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


@unittest.skipUnless(sync_playwright and DIST.exists(), "needs playwright and `npm run build`")
class UI(unittest.TestCase):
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

    def page(self, w=1280, h=900, scheme="light", **media):
        ctx = self.browser.new_context(viewport={"width": w, "height": h}, color_scheme=scheme, accept_downloads=True, **media)
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.s.base + "/")
        pg.wait_for_selector(".board")
        return pg

    def listed(self, company):
        """The job as the board's own list endpoint returns it."""
        _, raw = self.s.call("GET", "/api/jobs")
        return next(x for x in json.loads(raw) if x["company"] == company)

    def add(self, pg, company, title, stage="Applied"):
        pg.click("[data-add]")
        pg.fill("input[name=company]", company); pg.fill("input[name=title]", title)
        pg.select_option("select[name=stage]", label=stage)
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        pg.click("[data-go=board]")

    def add_with_follow_up(self, pg, company, title, when):
        """A board job whose follow-up date is set from the job view, back on the board."""
        self.add(pg, company, title)
        pg.click(".card >> text=%s" % company)
        pg.wait_for_selector("[data-fu]")
        pg.fill("[data-fu]", when)
        pg.dispatch_event("[data-fu]", "change")
        pg.wait_for_selector("#toast >> text=Follow-up date set.")
        pg.click("[data-go=board]")

    def ring(self, pg):
        """The focus ring the focused element actually paints, or None if nothing is focused."""
        return pg.evaluate(FOCUS_RING, FOCUS_SELECTORS)

    def assert_ring(self, ring, selector):
        self.assertIsNotNone(ring, selector)
        self.assertIn(selector, ring["matches"])
        self.assertEqual(ring["style"], "solid", selector)
        self.assertGreaterEqual(ring["width"], 2, selector)
        self.assertGreaterEqual(ring["offset"], 2, selector)

    def assert_border(self, pg, floors, media):
        for sel, floor in floors.items():
            got = pg.evaluate(BORDER, sel)
            self.assertIsNotNone(got, sel)
            style, width = got
            self.assertEqual(style, "solid", "%s under %s" % (sel, media))
            self.assertGreaterEqual(width, floor, "%s under %s" % (sel, media))

    def assert_touch_targets(self, pg, selectors, where):
        """Issue #67: every named control paints at least 48x48 at a phone width."""
        for sel in selectors:
            box = pg.evaluate(SIZE, sel)
            self.assertIsNotNone(box, "%s missing on %s" % (sel, where))
            w, h = box
            self.assertGreaterEqual(h, 48, "%s height on %s" % (sel, where))
            self.assertGreaterEqual(w, 48, "%s width on %s" % (sel, where))

    def test_add_move_note_close_delete(self):
        pg = self.page()
        self.add(pg, "Acme Corp", "Data Analyst")
        self.assertEqual(pg.locator("[data-col='1'] .card").count(), 1)
        # open, move by stage track, add note
        pg.click(".card >> text=Acme Corp")
        pg.click("[data-stage='2']")
        pg.wait_for_selector(".tl >> text=Moved from Applied to Screen")
        pg.fill("textarea[name=text]", "Spoke with Dana, send portfolio")
        pg.click("[data-note-form] button")
        pg.wait_for_selector(".tl >> text=Spoke with Dana")
        self.assertIn("Moved from Applied to Screen", pg.inner_text(".tl"))
        # follow-up date
        pg.fill("[data-fu]", "2026-12-01")
        pg.wait_for_selector(".tl >> text=Follow-up set")
        # close
        pg.click("[data-close=ghosted]")
        pg.wait_for_selector(".banner")
        pg.click("[data-go=board]")
        self.assertEqual(pg.locator(".col .card").count(), 0)
        pg.click("[data-toggle-closed]")
        self.assertEqual(pg.locator(".closed-list .card").count(), 1)
        pg.click(".closed-list .card"); pg.click("[data-reopen]")
        pg.wait_for_selector(".banner", state="detached")
        # delete needs confirmation in the page
        pg.click("[data-delete]"); pg.click("[data-delete-no]")
        self.assertTrue(pg.locator("[data-delete]").is_visible())
        pg.click("[data-delete]"); pg.click("[data-delete-yes]")
        pg.wait_for_selector(".board")
        self.assertEqual(pg.locator(".card").count(), 0)
        self.assertEqual(self.errors, [])

    def test_delete_offers_undo_that_restores_the_whole_job(self):
        # Issue #186: a confirmed delete offers Undo for at least six seconds; the button sits in
        # the toast's live region (so it is announced) and is a real <button> (so it is reachable by
        # keyboard); pressing it restores the job under its own id with its events, contacts, prep
        # items and interviews still on it.
        pg = self.page()
        self.add(pg, "Undo Co", "Analyst")
        pg.click(".card >> text=Undo Co")
        pg.wait_for_selector("section:has(h3:text('People'))")
        pg.fill("[data-contact-form] input[name=name]", "Dana")
        pg.click("[data-contact-form] button")
        pg.wait_for_selector("text=Dana")
        pg.click("[data-prep-defaults]")
        pg.wait_for_selector("[data-prep]")
        pg.fill("[data-interview-form] input[name=starts_at]", "2031-05-06T14:30")
        pg.fill("[data-interview-form] input[name=label]", "Panel")
        pg.click("[data-interview-form] button[type=submit]")
        pg.wait_for_selector("text=Panel")
        pg.fill("textarea[name=text]", "Called Dana")
        pg.click("[data-note-form] button")
        pg.wait_for_selector(".tl >> text=Called Dana")
        jid = self.listed("Undo Co")["id"]
        pg.click("[data-delete]"); pg.click("[data-delete-yes]")
        pg.wait_for_selector(".board")
        self.assertEqual(pg.locator(".card").count(), 0)  # gone from the board entirely
        # Undo sits inside the toast's live region, is a real <button>, and is on the tab order
        btn = pg.locator("#toast [data-undo-delete]")
        self.assertEqual(btn.evaluate("e => e.tagName"), "BUTTON")
        self.assertEqual(btn.evaluate("e => e.type"), "button")
        self.assertEqual(pg.get_attribute("#toast", "role"), "status")
        self.assertEqual(pg.get_attribute("#toast", "aria-live"), "polite")
        self.assertEqual(pg.get_attribute("#toast", "aria-atomic"), "true")
        self.assertIn("Job deleted", pg.inner_text("#toast"))
        self.assertIn("Undo", pg.inner_text("#toast"))
        self.assertGreaterEqual(btn.evaluate("e => e.tabIndex"), 0)
        # keyboard path: focus the button, press Enter, the job comes back
        btn.focus()
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-undo-delete]')"))
        pg.keyboard.press("Enter")
        pg.wait_for_selector(".card >> text=Undo Co")
        # everything came back under the same id, with its people, prep, interview and note
        back = json.loads(self.s.call("GET", f"/api/jobs/{jid}")[1])
        self.assertEqual(back["id"], jid)
        self.assertEqual(back["company"], "Undo Co")
        self.assertEqual([e["text"] for e in back["events"]], ["Called Dana"])
        self.assertEqual([c["name"] for c in back["contacts"]], ["Dana"])
        self.assertGreater(len(back["prep"]), 3)
        self.assertEqual(back["interviews"][0]["label"], "Panel")
        self.assertIn("Restored", pg.inner_text("#toast"))
        self.assertEqual(self.errors, [])

    def test_delete_undo_stays_reachable_for_six_seconds(self):
        # Issue #186: the offer lasts at least six seconds. The implementation uses a 6.5s floor
        # (UNDO_MS in src/app.ts); 6100ms is comfortably past six, comfortably before the timer.
        pg = self.page()
        self.add(pg, "Slow Co", "Role")
        pg.click(".card >> text=Slow Co")
        pg.click("[data-delete]"); pg.click("[data-delete-yes]")
        pg.wait_for_selector("#toast [data-undo-delete]")
        pg.wait_for_timeout(6100)
        self.assertTrue(pg.locator("#toast [data-undo-delete]").is_visible(),
                        "Undo was gone before six seconds")
        self.assertEqual(self.errors, [])

    def test_delete_undo_times_out_and_nothing_is_restorable(self):
        # Issue #186: after the offer's timer nothing is restorable and nothing leaks into saved data.
        pg = self.page()
        self.add(pg, "Timeout Co", "Role")
        jid = self.listed("Timeout Co")["id"]
        pg.click(".card >> text=Timeout Co")
        pg.click("[data-delete]"); pg.click("[data-delete-yes]")
        pg.wait_for_selector("#toast [data-undo-delete]")
        pg.wait_for_timeout(7100)  # past UNDO_MS + slack
        self.assertEqual(pg.locator("#toast [data-undo-delete]").count(), 0)
        self.assertEqual(pg.locator("#toast.on").count(), 0)
        # the job is not in the saved data; the board never shows it, not even after reload
        self.assertEqual(self.s.call("GET", f"/api/jobs/{jid}")[0], 404)
        self.assertEqual(pg.locator(".card >> text=Timeout Co").count(), 0)
        pg.reload(); pg.wait_for_selector(".board")
        self.assertEqual(pg.locator(".card >> text=Timeout Co").count(), 0)
        # a second delete (or a stray press on the now-gone button) never restores it
        self.assertEqual(pg.evaluate("document.querySelectorAll('[data-undo-delete]').length"), 0)
        self.assertEqual(self.errors, [])
