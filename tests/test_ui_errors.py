"""Issue #72: every error path carries an actionable cause and a way forward.

The load-failure banner must name the cause in plain language and offer a Retry, and must not
render the first-run empty-state copy ("Nothing is on your board yet") on a load that hid data.
A failed save must keep the form open with the user's input intact and show the message inline.
Skipped when Playwright or the built UI is missing, like tests/test_ui.py.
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
class ErrorPaths(unittest.TestCase):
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

    def test_first_refresh_failure_shows_banner_with_retry(self):
        # Every /api/* request rejects: the first refresh() cannot complete, so the board must
        # not render the first-run copy ("Nothing is on your board yet"). Instead the load-
        # failure banner names the cause and Retry calls reload(), which clears it on success.
        ctx = self.browser.new_context(viewport={"width": 560, "height": 900})
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.route("**/api/**", lambda r: r.abort())
        pg.goto(self.s.base + "/")
        pg.wait_for_selector(".banner.load-error")
        self.assertEqual(pg.get_attribute(".banner.load-error", "role"), "alert")
        self.assertIn("Cannot reach the server", pg.inner_text(".banner.load-error"))
        self.assertTrue(pg.locator("[data-retry]").is_visible(), "Retry button missing")
        self.assertEqual(pg.locator("[data-first-run]").count(), 0, "first-run empty state shown on failure")
        self.assertEqual(pg.locator(".board").count(), 0)
        self.assertNotIn("Nothing is on your board yet", pg.content())
        # the server is reachable again: Retry calls reload(), the banner clears, the board renders
        pg.unroute("**/api/**")
        pg.click("[data-retry]")
        pg.wait_for_selector(".board")
        pg.wait_for_selector(".banner.load-error", state="detached")
        self.assertEqual(self.errors, [])
        ctx.close()

    def test_save_failure_keeps_form_and_input_inline(self):
        # A refused save must not close the form or blank its fields; the message shows inline
        # inside the still-open form (the toast alone is gone before the user can read it).
        ctx = self.browser.new_context(viewport={"width": 560, "height": 900})
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.s.base + "/")
        pg.wait_for_selector(".board")
        pg.click("[data-add]")
        pg.fill("input[name=company]", "Formco")
        pg.fill("input[name=title]", "Analyst")
        pg.fill("input[name=location]", "Arlington, VA")
        # only the POST is refused; the board's own reload after the submit can still answer
        pg.route("**/api/jobs", lambda r: r.abort() if r.request.method == "POST" else r.continue_())
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector("form[data-form=add] .err")
        self.assertTrue(pg.locator("form[data-form=add]").is_visible(), "form closed on a failed save")
        self.assertEqual(pg.input_value("input[name=company]"), "Formco")
        self.assertEqual(pg.input_value("input[name=title]"), "Analyst")
        self.assertEqual(pg.input_value("input[name=location]"), "Arlington, VA")
        self.assertIn("Cannot reach the server", pg.inner_text("form[data-form=add] .err"))
        pg.unroute("**/api/jobs")
        self.assertEqual(self.errors, [])
        ctx.close()


if __name__ == "__main__":
    unittest.main()
