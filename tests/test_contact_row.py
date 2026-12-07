"""Issue #596: a contact row says how long ago the last contact was, not a bare date, so reading
whether this recruiter is due a nudge no longer costs the person date arithmetic.

The words are a pure function of the stored day and the day the row is read on (`contactedAgo`),
so a fixed clock settles every span; one render test then asserts what the job view actually draws.
"""
import datetime as dt, json, shutil, subprocess, sys, unittest
from pathlib import Path

# `python3 tests/test_contact_row.py` puts tests/ (not the repo root) on sys.path; add the root so
# `from tests.test_ui import ...` resolves the same way it does under unittest discover.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.test_ui import UI, DIST
from tests._browser import browser_required

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def exact_day(d):
    """The exact day as the row's title spells it: '4 Dec 2026'. Fixed month names, so the words
    do not drift with the browser's locale."""
    return "%d %s %d" % (d.day, MONTHS[d.month - 1], d.year)


def day_words(d, today):
    """The day itself as the row writes it past 30 days, its year named only outside this one — the
    same rule the timeline follows (Issue #331)."""
    return "%d %s%s" % (d.day, MONTHS[d.month - 1], "" if d.year == today.year else " %d" % d.year)


@unittest.skipUnless(NODE, "needs node")
class ContactAge(unittest.TestCase):
    """The words themselves, from a fixed clock: 0, 1, 2, 30 and 31 days, a previous year, a day
    still ahead and a blank date."""

    def rows(self, *pairs):
        """`contactedAgo` run in node on each (stored day, today) pair, the same way
        tests/test_engine_parity.py drives the engine's pure helpers through tools/ts_eval.mjs."""
        out = subprocess.run(
            [NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/util.ts"), "contactedAgo"],
            input=json.dumps([list(p) for p in pairs]), capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)

    def test_each_span_reads_as_its_own_words(self):
        today = "2026-12-04"
        got = self.rows(
            ("2026-12-04", today),  # 0 days
            ("2026-12-03", today),  # 1
            ("2026-12-02", today),  # 2
            ("2026-11-04", today),  # 30 — the last day a count is used
            ("2026-11-03", today),  # 31 — the day itself, same year, so no year named
            ("2025-10-12", today),  # a previous year names its year, as the timeline does (#331)
            ("", today),            # blank shows nothing
        )
        self.assertEqual(got, [
            {"text": "Contacted today", "exact": "4 Dec 2026"},
            {"text": "Contacted yesterday", "exact": "3 Dec 2026"},
            {"text": "Contacted 2 days ago", "exact": "2 Dec 2026"},
            {"text": "Contacted 30 days ago", "exact": "4 Nov 2026"},
            {"text": "Last contacted 3 Nov", "exact": "3 Nov 2026"},
            {"text": "Last contacted 12 Oct 2025", "exact": "12 Oct 2025"},
            None,
        ])

    def test_a_day_still_ahead_reads_as_that_day_never_a_negative_count(self):
        got = self.rows(("2026-12-10", "2026-12-04"))
        self.assertEqual(got, [{"text": "Last contacted 10 Dec", "exact": "10 Dec 2026"}])

    def test_a_day_that_is_not_a_real_date_shows_nothing(self):
        # the calendar rolls 2026-02-30 over to 2 March; the row must not be handed a day it never was
        self.assertEqual(self.rows(("2026-02-30", "2026-12-04"), ("not a date", "2026-12-04")), [None, None])


@browser_required(DIST)
class ContactRow(unittest.TestCase):
    """The row as the job view actually draws it. It reuses tests/test_ui.py's browser harness (one
    Playwright setup for the run, not a second one) without inheriting its test methods."""

    # UI's class hooks are re-run against this class (`__func__`), so the browser lands on ContactRow
    # itself; reusing the bound UI.setUpClass stored it on UI and left ContactRow.browser unset.
    @classmethod
    def setUpClass(cls):
        UI.setUpClass.__func__(cls)

    @classmethod
    def tearDownClass(cls):
        UI.tearDownClass.__func__(cls)

    setUp = UI.setUp
    tearDown = UI.tearDown
    page = UI.page
    add = UI.add

    def test_the_row_says_how_long_ago_and_keeps_the_exact_day(self):
        pg = self.page()
        self.add(pg, "Age Co", "Analyst")
        pg.click(".card >> text=Age Co")
        pg.wait_for_selector("[data-contact-form]")
        today = dt.date.today()
        ahead = today + dt.timedelta(days=3)
        cases = [
            ("Today", today),
            ("Yesterday", today - dt.timedelta(days=1)),
            ("Two", today - dt.timedelta(days=2)),
            ("Thirty", today - dt.timedelta(days=30)),
            ("ThirtyOne", today - dt.timedelta(days=31)),
            ("LastYear", dt.date(today.year - 1, 10, 12)),
            ("Ahead", ahead),
        ]
        for name, day in cases:
            pg.fill("[data-contact-form] input[name=name]", name)
            pg.fill("[data-contact-form] input[name=last_contacted_on]", day.isoformat())
            pg.click("[data-contact-form] button")
            pg.wait_for_function(
                "(n) => [...document.querySelectorAll('[data-contact-row] b')].some((e) => e.textContent === n)",
                arg=name)
        # someone never contacted: the form's Last contacted field is left blank
        pg.fill("[data-contact-form] input[name=name]", "Blank")
        pg.click("[data-contact-form] button")
        pg.wait_for_function("() => document.querySelectorAll('[data-contact-row]').length === 8")
        rows = {r["name"]: r for r in pg.eval_on_selector_all(
            "[data-contact-row]",
            """els => els.map((e) => {
              const w = e.querySelector('[data-contact-when]');
              return { name: e.querySelector('b').textContent,
                       when: w ? w.textContent : null,
                       title: w ? w.getAttribute('title') : null,
                       size: w ? parseFloat(getComputedStyle(w).fontSize) : null,
                       row: e.textContent };
            })""")}
        self.assertEqual(rows["Today"]["when"], "Contacted today (%s)" % exact_day(today))
        self.assertEqual(rows["Yesterday"]["when"], "Contacted yesterday (%s)" % exact_day(today - dt.timedelta(days=1)))
        self.assertEqual(rows["Two"]["when"], "Contacted 2 days ago (%s)" % exact_day(today - dt.timedelta(days=2)))
        self.assertEqual(rows["Thirty"]["when"], "Contacted 30 days ago (%s)" % exact_day(today - dt.timedelta(days=30)))
        thirty_one = today - dt.timedelta(days=31)
        self.assertEqual(rows["ThirtyOne"]["when"], "Last contacted %s (%s)" % (day_words(thirty_one, today), exact_day(thirty_one)))
        self.assertEqual(rows["LastYear"]["when"], "Last contacted 12 Oct %d (12 Oct %d)" % (today.year - 1, today.year - 1))
        # a day still ahead (it should not exist after #542) reads as that day, never a negative count
        self.assertEqual(rows["Ahead"]["when"], "Last contacted %s (%s)" % (day_words(ahead, today), exact_day(ahead)))
        self.assertNotIn("-", rows["Ahead"]["when"])
        # never contacted: the row says nothing about contact
        self.assertIsNone(rows["Blank"]["when"])
        self.assertIn("no email", rows["Blank"]["row"])
        # the exact day survives on every title, and the words clear the 13px hint floor
        for name, day in cases:
            self.assertEqual(rows[name]["title"], exact_day(day), name)
            self.assertGreaterEqual(rows[name]["size"], 13, name)
        self.assertEqual(self.errors, [])

    def test_contact_form_keyboard_hints_and_enter_from_email_submits(self):
        # Issue #1069: the People form's fields tell the phone keyboard what to do, the same way the
        # job form does (Issue #444). Name and Role start capitalised and Enter reads as Next; Email
        # keeps an email keyboard with no capitals or spellcheck and Enter reads as Done.
        pg = self.page()
        self.add(pg, "Hints Co", "Analyst")
        pg.click(".card >> text=Hints Co")
        pg.wait_for_selector("[data-contact-form]")
        hints = pg.evaluate("""() => Object.fromEntries(['name', 'role', 'email'].map((n) => {
            const el = document.querySelector(`[data-contact-form] input[name=${n}]`);
            return [n, { cap: el.getAttribute('autocapitalize'), ac: el.getAttribute('autocomplete'),
                         enter: el.getAttribute('enterkeyhint'), mode: el.getAttribute('inputmode'),
                         spell: el.getAttribute('spellcheck') }];
        }))""")
        for n in ("name", "role"):
            self.assertEqual(hints[n], {"cap": "words", "ac": "off", "enter": "next", "mode": None, "spell": None}, n)
        self.assertEqual(hints["email"], {"cap": "none", "ac": "off", "enter": "done", "mode": "email", "spell": "false"})
        # Enter in the Email field submits the form, the same as the Add person button
        pg.fill("[data-contact-form] input[name=name]", "Enter Person")
        pg.fill("[data-contact-form] input[name=email]", "enter@example.com")
        pg.press("[data-contact-form] input[name=email]", "Enter")
        pg.wait_for_function(
            "() => [...document.querySelectorAll('[data-contact-row] b')].some((e) => e.textContent === 'Enter Person')")
        self.assertEqual(self.errors, [])
