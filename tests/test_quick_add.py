"""Issue #68: the add form is a two-field quick add. It opens focused on Company, keeps Company, Title,
Posting link and the submit visible while the rest sits under a collapsed More details disclosure,
and a Company + Title submit with Enter lands the job on the board in four interactions.
Skipped when Playwright or the built UI is missing (same guard as tests/test_ui.py)."""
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
class QuickAdd(unittest.TestCase):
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

    def page(self, w=390, h=800):
        ctx = self.browser.new_context(viewport={"width": w, "height": h})
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.s.base + "/")
        pg.wait_for_selector(".board")
        return pg

    def more(self, pg):
        """Open the add form's More details disclosure (it starts collapsed on add)."""
        pg.evaluate("document.querySelectorAll('form[data-form] details.more').forEach((d) => { d.open = true; })")

    def test_quick_add_is_two_fields_and_four_interactions(self):
        pg = self.page(w=390, h=800)
        # interaction 1: open the form
        pg.click(".toolbar [data-add]")
        pg.wait_for_selector("form[data-form=add]")
        # Company, Title, Posting link and Add job are visible; the extra fields sit behind collapsed More details
        for sel in ("input[name=company]", "input[name=title]", "input[name=url]", "form[data-form=add] button[type=submit]"):
            self.assertTrue(pg.locator(sel).is_visible(), sel)
        details = pg.locator("form[data-form=add] details.more")
        self.assertIn("More details", details.locator("summary").inner_text())
        self.assertFalse(details.evaluate("el => el.open"), "More details starts collapsed on add")
        for sel in ("input[name=location]", "input[name=pay]", "input[name=posted_on]", "input[name=source]",
                    "select[name=stage]", "textarea[name=description]"):
            self.assertFalse(pg.locator(sel).is_visible(), sel + " is hidden under More details")
        # Company is focused as soon as the form opens, so the phone keyboard opens on the first field
        self.assertTrue(pg.evaluate("document.activeElement.matches('input[name=company]')"))
        # the inputs carry the keyboard hints and autocomplete=off the acceptance asks for
        self.assertEqual(pg.get_attribute("input[name=company]", "enterkeyhint"), "next")
        self.assertEqual(pg.get_attribute("input[name=title]", "enterkeyhint"), "done")
        for sel in ("input[name=company]", "input[name=title]", "input[name=url]"):
            self.assertEqual(pg.get_attribute(sel, "autocomplete"), "off")
        # interactions 2 and 3: type the two required fields; interaction 4: Enter in Title submits
        pg.fill("input[name=company]", "Quick Co")
        pg.fill("input[name=title]", "Analyst")
        pg.focus("input[name=title]")
        pg.keyboard.press("Enter")
        # the job is on the board already — no stage picked, so it lands in Saved (column 0)
        pg.wait_for_selector("[data-col='0'] .card >> text=Quick Co")
        self.assertEqual(pg.locator("[data-col='0'] .card").count(), 1)
        self.assertEqual(self.errors, [])

    def test_edit_form_opens_details_and_focuses_company(self):
        pg = self.page()
        pg.click(".toolbar [data-add]")
        pg.fill("input[name=company]", "Edit Co"); pg.fill("input[name=title]", "Role")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector("[data-col='0'] .card >> text=Edit Co")
        pg.click(".card >> text=Edit Co")
        pg.click("[data-edit]")
        pg.wait_for_selector("form[data-form=edit]")
        # on edit the extra fields are already open and Company takes focus
        self.assertTrue(pg.locator("form[data-form=edit] details.more").evaluate("el => el.open"))
        self.assertTrue(pg.evaluate("document.activeElement.matches('form[data-form=edit] input[name=company]')"))
        self.assertEqual(self.errors, [])

    def test_error_focuses_first_invalid_field(self):
        pg = self.page()
        pg.click(".toolbar [data-add]")
        self.more(pg)
        pg.fill("input[name=company]", "X"); pg.fill("input[name=title]", "Y")
        # a bad posting link is refused by the rules with a message naming url; the field must get focus
        pg.evaluate("document.querySelector('input[name=url]').type='text'")
        pg.fill("input[name=url]", "ftp://nope")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".err")
        self.assertEqual(pg.get_attribute(".err", "role"), "alert")
        self.assertTrue(pg.evaluate("document.activeElement.matches('input[name=url]')"))
        self.assertEqual(self.errors, [])

    def test_error_in_a_details_field_reveals_them(self):
        # a refused field that lives under More details opens the disclosure before focusing it. The
        # server rejects a pay string past the 80-character limit; the message names the field so the
        # invalid-field focus helper can restore the collapsed form to it.
        pg = self.page()
        pg.click(".toolbar [data-add]")
        self.more(pg)
        pg.fill("input[name=company]", "Longpay Co"); pg.fill("input[name=title]", "Analyst")
        pg.evaluate("document.querySelector('input[name=pay]').value = 'x'.repeat(120)")
        pg.evaluate("document.querySelector('form[data-form=add] details.more').open = false")
        pg.evaluate("document.querySelector('form[data-form=add]').requestSubmit()")
        pg.wait_for_selector(".err")
        self.assertIn("pay", pg.inner_text(".err"))
        self.assertTrue(pg.locator("form[data-form=add] details.more").evaluate("el => el.open"))
        self.assertTrue(pg.evaluate("document.activeElement.matches('input[name=pay]')"))
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
