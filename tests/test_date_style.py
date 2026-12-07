"""Issue #1081: every date a screen shows reads one way, whatever the phone's locale.

The timeline, the next line, the contact row and the follow-up wording all go through one helper
(`dayLabel` in src/util.ts), so a fixed day and a day in another year read the same words in an
en-US browser and a de-DE browser. The browser's locale is set on the context, so the guard
fails if any screen falls back to the locale's own date format.
"""
import datetime as dt, sys, unittest
from pathlib import Path

# `python3 tests/test_date_style.py` puts tests/ (not the repo root) on sys.path; add the root so
# `from tests.test_ui import ...` resolves the same way it does under unittest discover.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests import test_ui as ui
from tests.test_ui import DIST, sync_playwright, day_label  # the module, not UI, so unittest does not collect UI twice


@unittest.skipUnless(sync_playwright and DIST.exists(), "needs playwright and `npm run build`")
class DateStyle(unittest.TestCase):
    """One job with a day in this year, a day in another year, a future follow-up and a contact last
    contacted in the other year, opened in en-US and de-DE. The clock is the real one, so the
    expected words are built from the same day the app reads the dates on."""

    @classmethod
    def setUpClass(cls):
        # ui.UI.setUpClass is bound to UI, so run its function on this class: it sets cls.browser here
        ui.UI.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        ui.UI.tearDownClass.__func__(cls)

    setUp = ui.UI.setUp
    tearDown = ui.UI.tearDown
    page = ui.UI.page

    def words(self, locale):
        """What the job view shows for the seeded job, in the browser set to `locale`."""
        pg = self.page(locale=locale)
        self.assertTrue(pg.evaluate("navigator.language").startswith(locale.split("-")[0]), locale)
        pg.click(".card >> text=Dated Co")
        pg.wait_for_selector("[data-contact-when]")
        pg.wait_for_selector("[data-next]")
        out = {
            "timeline": pg.eval_on_selector_all(".tl li", "els => els.map((e) => e.children[0].textContent.trim())"),
            "contact": pg.inner_text("[data-contact-when]"),
            "contact_title": pg.get_attribute("[data-contact-when]", "title"),
            "next": pg.inner_text("[data-next]"),
        }
        pg.close()
        return out

    def test_en_us_and_de_de_read_the_same_words(self):
        today = dt.date.today()
        this_year = dt.date(today.year, 12, 4)        # a day in the current year
        other_year = dt.date(today.year - 1, 10, 12)  # a day in another year
        follow_up = today + dt.timedelta(days=10)     # still ahead, so the line reads 'Follow up <day>'
        stamp = lambda d: int(dt.datetime(d.year, d.month, d.day, 12, tzinfo=dt.timezone.utc).timestamp())
        job = {"id": 1, "company": "Dated Co", "title": "Analyst", "location": "", "pay": "", "url": "",
               "posted_on": "", "description": "", "stage": 1, "max_stage": 1, "closed_reason": None,
               "follow_up_on": follow_up.isoformat(), "stage_changed_at": stamp(this_year),
               "created_at": stamp(other_year), "updated_at": stamp(this_year), "source": ""}
        events = [{"id": 1, "job_id": 1, "at": stamp(other_year), "kind": "created", "text": "Applied."},
                  {"id": 2, "job_id": 1, "at": stamp(this_year), "kind": "note", "text": "Checked in."}]
        self.assertEqual(self.s.call("POST", "/api/restore", {"app": "jobledger", "version": 1, "jobs": [job], "events": events})[0], 200)
        self.assertEqual(self.s.call("POST", "/api/jobs/1/contacts", {"name": "Pat", "last_contacted_on": other_year.isoformat()})[0], 201)

        en, de = self.words("en-US"), self.words("de-DE")

        # the same words in both locales, and the words the one style gives for these days
        self.assertEqual(en, de)
        self.assertEqual(en["timeline"], [day_label(this_year, today), day_label(other_year, today)])
        self.assertIn("Last contacted %s" % day_label(other_year, today), en["contact"])
        self.assertIn("(%s)" % day_label(other_year, today, always_year=True), en["contact"])
        self.assertEqual(en["contact_title"], day_label(other_year, today, always_year=True))
        self.assertIn("Follow up %s" % day_label(follow_up, today), en["next"])
        # no locale's own month or day names leak through (de-DE would write '4. Dez. 2026')
        for line in en.values():
            self.assertNotIn("Dez", str(line))
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
