"""Browser tests: drive the real UI against a real server. Skipped when Playwright or the built UI is missing."""
import datetime as dt, json, os, re, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

# `python3 tests/test_ui.py` puts tests/ (not the repo root) on sys.path; add the root so
# `from tests.test_api import Server` resolves the same way it does under unittest discover.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DIST = ROOT / "dist" / "index.html"
SHOTS = os.environ.get("JL_SHOTS")
# Issue #596: the contact row's "how long ago" words are a pure function of the stored day and
# the day the row is read on, so their boundaries can be proven without a browser — via the same
# tools/ts_eval harness tests/test_engine_parity.py uses to drive a TypeScript helper from Python.
NODE = shutil.which("node")
from tests._browser import browser_required, sync_playwright

from tests.test_api import Server


# Issue #75: the controls the shared :focus-visible rule must cover, as the selectors the
# stylesheet declares them with, so the assertion can name the element it landed on.
FOCUS_SELECTORS = [".cardbody", ".card", ".step", ".menui", ".movebtn", ".tab", ".strip div", ".linkbtn", ".update-dismiss"]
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
# Issue #512: the two theme-color metas as {media: content}. A browser picks a meta by the OS
# setting, not by data-theme, so the in-app pick rewrites both.
THEME_COLORS = """() => [...document.querySelectorAll('meta[name="theme-color"]')]
  .map((m) => ({media: m.getAttribute('media') || '', content: m.content}))"""


def utc_stamp(pg, y, mo, d, h, mi):
    """What wall-clock time y-mo-d h:mi in the browser's zone is in UTC, as Google Calendar link dates."""
    import datetime as dt, zoneinfo
    tz = pg.evaluate("Intl.DateTimeFormat().resolvedOptions().timeZone")
    return dt.datetime(y, mo, d, h, mi, tzinfo=zoneinfo.ZoneInfo(tz)).astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


class PrintStylesheet(unittest.TestCase):
    """Issue #1038: printing or Save as PDF from the job view must not carry the tab bar, the
    action buttons, forms, the toast or the update banner. Read from style.css, so no browser."""

    CSS = (ROOT / "src" / "style.css").read_text(encoding="utf-8")
    HIDDEN = [".tabs", ".btn", "button", "form", ".toast", ".update-banner"]
    COLOUR_LITERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(")

    def print_block(self):
        m = re.search(r"(?ms)^@media print \{\n(.*?)^\}", self.CSS)
        if not m:
            self.fail("src/style.css has no @media print block")
        return re.sub(r"/\*.*?\*/", "", m.group(1), flags=re.S)

    def test_print_block_hides_tabs_buttons_forms_toast_and_banner(self):
        hidden = set()
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", self.print_block()):
            if re.search(r"display\s*:\s*none", body):
                hidden.update(s.strip() for s in selectors.split(","))
        for selector in self.HIDDEN:
            self.assertIn(selector, hidden, "the print block does not hide %s" % selector)

    def test_print_block_uses_tokens_not_colour_literals(self):
        self.assertIsNone(self.COLOUR_LITERAL.search(self.print_block()))

    def test_print_block_keeps_a_timeline_row_on_one_page(self):
        self.assertRegex(self.print_block(), r"\.tl li \{[^}]*break-inside:\s*avoid")


@unittest.skipUnless(NODE, "needs node")
class ContactedAgoHelper(unittest.TestCase):
    """Issue #596: the words a contact row shows are a pure function of the stored day and the
    day the row is read on, so a fixed clock pins every boundary of the rule without a browser —
    today, yesterday, the 2-to-30-day window, the switch to the date beyond it, the year on a
    previous-year day, a future day, and a blank one."""

    CASES = [
        ["2026-12-04", "2026-12-04"],  # 0 days
        ["2026-12-03", "2026-12-04"],  # 1 day
        ["2026-12-02", "2026-12-04"],  # 2 days
        ["2026-11-04", "2026-12-04"],  # 30 days — still a count
        ["2026-11-03", "2026-12-04"],  # 31 days — the date instead
        ["2025-10-12", "2026-12-04"],  # a previous-year day names its year
        ["2026-12-10", "2026-12-04"],  # a future day is the date, never a negative count
        ["", "2026-12-04"],            # a blank day says nothing
    ]

    def _call(self, cases):
        out = subprocess.run(
            [NODE, str(ROOT / "tools" / "ts_eval.mjs"), str(ROOT / "src" / "util.ts"), "contactedAgo"],
            input=json.dumps(cases), capture_output=True, text=True, timeout=120, cwd=ROOT,
        )
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)

    def test_word_changes_at_every_boundary(self):
        got = self._call(self.CASES)
        self.assertEqual(got[0], {"text": "Contacted today", "exact": "4 Dec 2026"})
        self.assertEqual(got[1], {"text": "Contacted yesterday", "exact": "3 Dec 2026"})
        self.assertEqual(got[2], {"text": "Contacted 2 days ago", "exact": "2 Dec 2026"})
        self.assertEqual(got[3], {"text": "Contacted 30 days ago", "exact": "4 Nov 2026"})
        # past 30 days the row shows the day itself, naming a previous year (like Issue #331)
        self.assertEqual(got[4], {"text": "Last contacted 3 Nov", "exact": "3 Nov 2026"})
        self.assertEqual(got[5], {"text": "Last contacted 12 Oct 2025", "exact": "12 Oct 2025"})
        # a day still ahead reads as that day, never as a negative count
        self.assertEqual(got[6], {"text": "Last contacted 10 Dec", "exact": "10 Dec 2026"})
        # a blank or unreadable day gives null, and the row then says nothing about contact
        self.assertIsNone(got[7])

    def test_an_unreadable_day_is_blank_too(self):
        # 'asDay' refuses a day the calendar rolls over (2026-02-30) the same way it refuses a blank
        # one, so a bad stored value never produces words or arithmetic.
        got = self._call([["2026-02-30", "2026-12-04"], ["not a date", "2026-12-04"]])
        self.assertIsNone(got[0])
        self.assertIsNone(got[1])


@browser_required(DIST)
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

    def week_name(self, pg, day):
        """A week's own date as the chart's label writes it: isoDay, in the browser's own locale."""
        return pg.evaluate("""(iso) => {
          const [y, m, d] = iso.split('-').map(Number);
          return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
        }""", day.isoformat())

    def week_pairs(self, label):
        """Issue #346: the chart label split into (week, count) pairs, after its 'first to last' span."""
        span, colon, pairs = label.partition(": ")
        self.assertTrue(colon, label)
        self.assertTrue(span.startswith("Applications per week, "), label)
        self.assertIn(" to ", span, label)
        out = []
        for pair in pairs.split("; "):
            m = re.fullmatch(r"week of (.+), (\d+)", pair)
            self.assertIsNotNone(m, "not a named week: %r in %r" % (pair, label))
            out.append((m.group(1), int(m.group(2))))
        return out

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

    def theme_colors(self, pg):
        """Issue #512: the theme-color metas as {media: content}."""
        return {m["media"]: m["content"] for m in pg.evaluate(THEME_COLORS)}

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

    def test_job_deleted_behind_the_page_clears_the_view(self):
        # Issue #1192: the job view is open, the job is deleted through the API, then a reload runs.
        pg = self.page()
        self.add(pg, "Gone Co", "Analyst")
        pg.click(".card >> text=Gone Co")
        pg.wait_for_selector(".hero h2")
        self.assertEqual(self.s.call("DELETE", "/api/jobs/%d" % self.listed("Gone Co")["id"])[0], 204)
        pg.evaluate("window.dispatchEvent(new Event('jobledger:data'))")
        pg.wait_for_selector(".board")
        pg.wait_for_selector("#toast >> text=That job is gone.")
        self.assertEqual(pg.locator(".hero h2").count(), 0)
        self.assertNotIn("Gone Co", pg.inner_text(".board"))
        self.assertEqual(self.errors, [])

    def test_note_on_a_deleted_job_says_it_is_gone(self):
        # Issue #1192: a save on a stale job view answers a plain sentence, never a raw 404 error.
        pg = self.page()
        self.add(pg, "Gone Co", "Analyst")
        pg.click(".card >> text=Gone Co")
        pg.wait_for_selector(".hero h2")
        self.assertEqual(self.s.call("DELETE", "/api/jobs/%d" % self.listed("Gone Co")["id"])[0], 204)
        pg.fill("[data-note-form] textarea[name=text]", "Called them")
        pg.click("[data-note-form] button")
        pg.wait_for_selector("#toast >> text=That job is gone.")
        self.assertNotIn("Not found", pg.inner_text("#toast"))
        self.assertEqual(pg.locator(".hero h2").count(), 0)
        pg.wait_for_selector(".board")
        self.assertEqual(self.errors, [])

    def test_closed_job_reads_as_no_response_everywhere(self):
        # Issue #294: the stored key stays 'ghosted' (the data, and the one CSV status cell it is
        # written to), but every word the person reads — the close button, the card pill, the banner,
        # the timeline entry, the Pulse line — says 'No response'. Nothing rendered spells the key.
        # The phone engine writes the same history line (tests/test_engine_parity.py proves it); this
        # page is the same app over the Python service.
        pg = self.page()
        self.add(pg, "Silent Co", "Analyst")
        pg.click(".card >> text=Silent Co")
        pg.wait_for_selector("[data-close=ghosted]")
        self.assertEqual(pg.inner_text("[data-close=ghosted]"), "No response")
        pg.click("[data-close=ghosted]")
        pg.wait_for_selector(".banner")
        self.assertIn("No response. This job is off your board.", pg.inner_text(".banner"))
        self.assertIn("No response.", pg.inner_text(".tl"))
        self.assertNotIn("ghost", pg.inner_text("body").lower())
        pg.click("[data-go=board]")
        pg.click("[data-toggle-closed]")
        self.assertEqual(pg.inner_text(".closed-list .card .pill"), "No response")
        self.assertNotIn("ghost", pg.inner_text("body").lower())
        pg.click("[data-view=pulse]")
        pg.wait_for_selector(".tiles")
        self.assertIn("1 no response", pg.inner_text("section:has(h3:text('How far applications get'))"))
        self.assertNotIn("ghost", pg.inner_text("body").lower())
        pg.click("[data-view=data]")
        self.assertNotIn("ghost", pg.inner_text("body").lower())
        # the key itself still travels in the one place it is written: the CSV status cell
        with pg.expect_download() as dl:
            pg.click("[data-export-csv]")
        self.assertIn(",ghosted,", Path(dl.value.path()).read_text())
        self.assertEqual(self.errors, [])

    def test_old_close_events_read_as_no_response(self):
        # Issue #294: events stored before the copy changed keep the key in their text. The timeline
        # maps them as it draws, so old history reads like new history — display-time only, nothing
        # is migrated and the stored event keeps the words it was written with.
        import datetime as dt
        pg = self.page()
        stamp = int(dt.datetime(2026, 11, 1, 12, tzinfo=dt.timezone.utc).timestamp())
        job = {"id": 1, "company": "Legacy Co", "title": "Analyst", "location": "", "pay": "", "url": "",
               "posted_on": "", "description": "", "stage": 1, "max_stage": 1, "closed_reason": "ghosted",
               "follow_up_on": None, "stage_changed_at": stamp, "created_at": stamp, "updated_at": stamp, "source": ""}
        events = [{"id": 1, "job_id": 1, "at": stamp, "kind": "created", "text": "Applied."},
                  {"id": 2, "job_id": 1, "at": stamp + 60, "kind": "closed", "text": "No response. Marked as ghosted."}]
        self.assertEqual(self.s.call("POST", "/api/restore", {"app": "jobledger", "version": 1, "jobs": [job], "events": events})[0], 200)
        pg.reload(); pg.wait_for_selector(".board")
        pg.click("[data-toggle-closed]")
        pg.click(".closed-list .card")
        pg.wait_for_selector(".tl")
        self.assertIn("No response.", pg.inner_text(".tl"))
        self.assertNotIn("ghost", pg.inner_text("body").lower())
        # display-time only: the stored event still carries the words it was written with
        _, raw = self.s.call("GET", "/api/jobs/1")
        self.assertIn("No response. Marked as ghosted.", [e["text"] for e in json.loads(raw)["events"]])
        self.assertEqual(self.errors, [])

    def test_timeline_dates_name_the_year_outside_the_current_one(self):
        # Issue #331: a search that spans New Year puts events from two years in one timeline.
        # An entry from an earlier year names its year so it cannot read as this year's; a
        # current-year entry keeps "Dec 3" and gains nothing. Every entry carries its full date
        # on the element's title, so the short text is never the only copy of the date.
        import datetime as dt
        pg = self.page()
        year = dt.date.today().year
        last_year = dt.datetime(year - 1, 12, 3, 12, tzinfo=dt.timezone.utc)
        this_year = dt.datetime(year, 1, 5, 12, tzinfo=dt.timezone.utc)
        stamp = int(this_year.timestamp())
        job = {"id": 1, "company": "New Year Co", "title": "Analyst", "location": "", "pay": "", "url": "",
               "posted_on": "", "description": "", "stage": 1, "max_stage": 1, "closed_reason": None,
               "follow_up_on": None, "stage_changed_at": stamp, "created_at": stamp, "updated_at": stamp, "source": ""}
        events = [{"id": 1, "job_id": 1, "at": int(last_year.timestamp()), "kind": "created", "text": "Applied last year."},
                  {"id": 2, "job_id": 1, "at": stamp, "kind": "note", "text": "Checked in this year."}]
        self.assertEqual(self.s.call("POST", "/api/restore", {"app": "jobledger", "version": 1, "jobs": [job], "events": events})[0], 200)
        pg.reload(); pg.wait_for_selector(".board")
        pg.click(".card >> text=New Year Co")
        pg.wait_for_selector(".tl")
        rows = pg.eval_on_selector_all(".tl li", """els => els.map((e) => ({
          date: e.children[0].textContent.trim(),
          title: e.children[0].getAttribute('title'),
          text: e.textContent.trim(),
        }))""")
        old = next(r for r in rows if "Applied last year." in r["text"])
        new = next(r for r in rows if "Checked in this year." in r["text"])
        # the prior year is named in the text; this year's text stays month and day
        self.assertIn("Dec 3", old["date"])
        self.assertIn(str(year - 1), old["date"])
        self.assertIn("Jan 5", new["date"])
        self.assertNotIn(str(year), new["date"])
        # both carry the full date on the title, year included
        self.assertIn(str(year - 1), old["title"])
        self.assertIn(str(year), new["title"])
        self.assertEqual(self.errors, [])

    def test_resume_match_flow(self):
        pg = self.page()
        pg.click("[data-add]")
        pg.fill("input[name=company]", "Matchco"); pg.fill("input[name=title]", "Engineer")
        pg.fill("textarea[name=description]", "- Experience building Python APIs\n- Experience with Kubernetes in production")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        self.assertIn("Add your resume first", pg.inner_text(".panel >> text=matches your resume >> xpath=.."))
        pg.click("[data-view=data]")
        pg.fill("[data-resume-form] textarea", "- Built Python APIs with SQLite storage and tests")
        pg.click("[data-resume-form] button")
        pg.wait_for_selector(".toast.on")
        pg.click("[data-view=board]"); pg.click(".card >> text=Matchco")
        pg.wait_for_selector(".req")
        self.assertEqual(pg.locator(".req .pill.good").count(), 1)
        self.assertEqual(pg.locator(".req .pill.bad").count(), 1)
        self.assertIn("Built Python APIs", pg.inner_text(".req .why"))
        self.assertGreaterEqual(pg.locator(".req mark").count(), 1)
        self.assertEqual(self.errors, [])

    def test_resume_draft_survives_tab_switch_but_not_reload(self):
        pg = self.page()
        pg.click("[data-view=data]")
        draft = "- Draft resume text that has not been saved"
        pg.fill("[data-resume-form] textarea", draft)
        self.assertEqual(pg.locator("[data-resume-unsaved]").inner_text(), "Not saved yet")
        pg.click("[data-view=board]")
        pg.click("[data-view=data]")
        self.assertEqual(pg.locator("[data-resume-form] textarea").input_value(), draft)
        self.assertEqual(pg.locator("[data-resume-unsaved]").inner_text(), "Not saved yet")
        pg.reload()
        pg.wait_for_selector(".board")
        pg.click("[data-view=data]")
        self.assertEqual(pg.locator("[data-resume-form] textarea").input_value(), "")
        self.assertEqual(pg.locator("[data-resume-unsaved]").count(), 0)
        self.assertEqual(self.errors, [])

    def test_typing_resume_keeps_focus_and_every_keystroke(self):
        # Real keystrokes, not fill(): the first character must not re-render the page and drop focus.
        pg = self.page()
        pg.click("[data-view=data]")
        pg.click("[data-resume-form] textarea")
        pg.evaluate("() => { window.__ta = document.querySelector('[data-resume-form] textarea'); }")
        pg.keyboard.type("- Led a team of four")
        self.assertEqual(pg.evaluate("() => document.activeElement === window.__ta"), True)
        self.assertEqual(pg.evaluate("() => window.__ta === document.querySelector('[data-resume-form] textarea')"), True)
        self.assertEqual(pg.locator("[data-resume-form] textarea").input_value(), "- Led a team of four")
        self.assertEqual(pg.locator("[data-resume-unsaved]").inner_text(), "Not saved yet")
        self.assertEqual(self.errors, [])

    def test_contacts_prep_and_draft(self):
        pg = self.page()
        self.add(pg, "Peopleco", "Analyst")
        pg.click(".card >> text=Peopleco"); pg.wait_for_selector("[data-contact-form]")
        pg.fill("[data-contact-form] input[name=name]", "Dana Lee"); pg.fill("[data-contact-form] input[name=email]", "dana@example.com")
        pg.click("[data-contact-form] button")
        pg.wait_for_selector("text=dana@example.com")
        self.assertEqual(pg.locator("a[href='mailto:dana@example.com']").count(), 1)
        # Issue #596: stamping today puts "Contacted today" on the row.
        pg.click("[data-contacted]")
        pg.wait_for_selector("[data-contact-when]")
        self.assertIn("Contacted today", pg.inner_text("[data-contact-when]"))
        pg.click("[data-prep-defaults]"); pg.wait_for_selector("[data-prep]")
        n = pg.locator("[data-prep]").count(); self.assertGreater(n, 3)
        pg.check("[data-prep] >> nth=0")
        pg.wait_for_selector("h3:has-text('Interview prep') .mono:has-text('1/')")
        pg.fill("[data-prep-form] input", "Bring references"); pg.click("[data-prep-form] button")
        pg.wait_for_selector("text=Bring references")
        pg.click("[data-draft]")
        body = pg.input_value("[data-draft-body]")
        self.assertIn("Hi Dana", body); self.assertIn("Peopleco", pg.input_value("[data-draft-subject]"))
        self.assertIn("mailto:dana@example.com", pg.get_attribute("a:has-text('Open in email app')", "href"))
        pg.click("[data-draft-close]")
        self.assertEqual(self.errors, [])

    def test_contact_row_reads_how_long_ago_in_words(self):
        # Issue #596: a bare date makes the person do the arithmetic to know whether a recruiter is
        # due a nudge. The row now says how long ago in words — 'Contacted today', 'Contacted 2 days
        # ago', then the day itself ('Last contacted 12 Oct 2025') past 30 days — while the exact
        # day stays on the row's title and is folded into its accessible name. A blank date shows
        # nothing about contact, and the text holds the DESIGN floor of 13px.
        import datetime as dt
        pg = self.page()
        today = dt.date.today()
        two_days = (today - dt.timedelta(days=2)).isoformat()
        prior = dt.date(today.year - 1, 10, 12)
        self.add(pg, "Words Co", "Analyst")
        pg.click(".card >> text=Words Co"); pg.wait_for_selector("[data-contact-form]")

        def add_contact(name, when=None):
            pg.fill("[data-contact-form] input[name=name]", name)
            if when is not None:
                pg.fill("[data-contact-form] input[name=last_contacted_on]", when)
            pg.click("[data-contact-form] button[type=submit]")
            pg.wait_for_selector("[data-contact-row]:has-text('%s')" % name)

        add_contact("Blank Person")  # no last_contacted_on at all
        add_contact("Today Person", today.isoformat())
        add_contact("Two Days Person", two_days)
        add_contact("Prior Year Person", prior.isoformat())

        rows = pg.eval_on_selector_all("[data-contact-row]", """els => els.map((e) => {
          const b = e.querySelector('b');
          const w = e.querySelector('[data-contact-when]');
          return {
            name: b ? b.textContent.trim() : '',
            text: w ? w.textContent.trim() : '',
            title: w ? w.getAttribute('title') : null,
            fontSize: w ? parseFloat(getComputedStyle(w).fontSize) || 0 : 0,
          };
        })""")
        by = {r["name"]: r for r in rows}
        # today
        self.assertTrue(by["Today Person"]["text"].startswith("Contacted today"), by["Today Person"]["text"])
        self.assertIsNotNone(by["Today Person"]["title"], "exact date must ride on the title")
        self.assertIn("(%s)" % by["Today Person"]["title"], by["Today Person"]["text"], "exact date must reach the accessible name")
        self.assertGreaterEqual(by["Today Person"]["fontSize"], 13, "contact row text floor")
        # 2 days ago
        self.assertIn("Contacted 2 days ago", by["Two Days Person"]["text"])
        # past 30 days: the day itself, naming a previous year (as Issue #331 does)
        self.assertIn("Last contacted 12 Oct %d" % prior.year, by["Prior Year Person"]["text"])
        self.assertEqual(by["Prior Year Person"]["title"], "12 Oct %d" % prior.year)
        self.assertIn("(12 Oct %d)" % prior.year, by["Prior Year Person"]["text"])
        # a blank day shows nothing about contact
        self.assertEqual(by["Blank Person"]["text"], "")
        self.assertIsNone(by["Blank Person"]["title"])
        self.assertEqual(self.errors, [])

    def test_duplicate_contact_offers_open_without_saving(self):
        pg = self.page()
        self.add(pg, "Duplicateco", "Analyst")
        pg.click(".card >> text=Duplicateco"); pg.wait_for_selector("[data-contact-form]")
        pg.fill("[data-contact-form] input[name=name]", "Dana Ruiz")
        pg.fill("[data-contact-form] input[name=email]", "dana@example.com")
        pg.click("[data-contact-form] button")
        pg.wait_for_selector("text=Dana Ruiz")
        pg.fill("[data-contact-form] input[name=name]", "Dana")
        pg.fill("[data-contact-form] input[name=email]", "  DANA@EXAMPLE.COM  ")
        pg.click("[data-contact-form] button")
        pg.wait_for_selector("text=Already added: Dana Ruiz")
        self.assertEqual(pg.locator(".contact-duplicate").count(), 1)
        self.assertEqual(pg.locator("[data-contact-form] button").count(), 1)
        self.assertEqual(len(self.listed("Duplicateco")["contacts"]), 1)
        pg.click("[data-contact-open]")
        self.assertEqual(pg.locator("[data-contact-row]").count(), 1)
        self.assertEqual(pg.evaluate("document.activeElement.dataset.contactRow"), str(pg.locator("[data-contact-row]").get_attribute("data-contact-row")))
        self.assertEqual(self.errors, [])

    def test_csv_import(self):
        pg = self.page()
        f = Path(tempfile.mkdtemp()) / "jobs.csv"; f.write_text("company,title,stage\nCsvco,Analyst,Screen\nOther Inc,Engineer,\n")
        pg.click("[data-view=data]"); pg.set_input_files("[data-import-file]", str(f))
        pg.wait_for_selector(".toast.on")
        pg.click("[data-view=board]")
        self.assertEqual(pg.locator("[data-col='2'] .card >> text=Csvco").count(), 1)
        self.assertEqual(pg.locator("[data-col='0'] .card >> text=Other Inc").count(), 1)

    def test_import_hint_names_every_column_the_importer_reads(self):
        # Issue #184: the hint by the file picker is the only place someone preparing a spreadsheet
        # by hand can discover the columns, so it has to name every one the importer reads — in
        # plain words, not the header spelling. The expected columns come from the importer itself
        # (jobledger/service.py), never from a copy of the hint, so a column it gains fails here
        # until the hint names it too.
        from jobledger.service import EDITABLE, IMPORT_LABELS
        read = set(EDITABLE) | {"stage", "status", "follow_up_on"}
        self.assertEqual(set(IMPORT_LABELS), read, "the importer's error labels name every column it reads")
        plain = {
            "company": "company", "title": "title", "location": "location", "pay": "pay",
            "url": "posting link", "posted_on": "posted date", "applied_on": "date applied", "source": "where you found it",
            "description": "posting text", "stage": "current stage", "status": "status",
            "follow_up_on": "follow-up date",
        }
        self.assertEqual(set(plain), read, "the hint's columns and the importer's have drifted")
        pg = self.page(w=390, h=800)
        pg.click("[data-view=data]")
        hint = pg.locator("[data-import-hint]")
        self.assertEqual(hint.count(), 1)
        text = hint.inner_text()
        for column, words in plain.items():
            self.assertIn(words, text, "the hint never names " + column)
        self.assertNotIn("_", text, "the hint names columns in plain words, not header spellings")
        fs = float(pg.evaluate("getComputedStyle(document.querySelector('[data-import-hint]')).fontSize").replace("px", ""))
        self.assertGreaterEqual(fs, 13, "import hint")
        # the columns the hint points a hand-made sheet at really do import: source and description
        # (read but never named) land on the job, along with everything else it lists
        f = Path(tempfile.mkdtemp()) / "hinted.csv"
        f.write_text("company,title,location,pay,url,posted_on,source,description,stage,status,follow_up_on\n"
                     "Hinted Co,Analyst,Arlington VA,$90k,https://jobs.example/9,2026-11-01,Referral,"
                     "Paste the posting text here.,Screen,active,2026-12-01\n")
        pg.set_input_files("[data-import-file]", str(f))
        self.toast_text(pg, "Imported 1 job.")
        job = self.listed("Hinted Co")
        self.assertEqual(job["source"], "Referral")
        self.assertEqual(job["description"], "Paste the posting text here.")
        self.assertEqual(job["stage_name"], "Screen")
        self.assertEqual(job["follow_up_on"], "2026-12-01")
        self.assertEqual(job["location"], "Arlington VA")
        self.assertEqual(job["pay"], "$90k")
        self.assertEqual(job["url"], "https://jobs.example/9")
        self.assertEqual(job["posted_on"], "2026-11-01")
        self.assertEqual(self.errors, [])
        pg.context.close()

    def test_suggest_wording_with_user_key(self):
        self.s.stop()
        seen = []
        def fake(key, source, req):
            seen.append(key); return "Built a Python REST API backed by SQLite, with an audit log (side project)"
        self.s = Server(rewriter=fake)
        pg = self.page()
        pg.click("[data-add]")
        pg.fill("input[name=company]", "Aico"); pg.fill("input[name=title]", "Dev")
        pg.fill("textarea[name=description]", "- Experience building Python REST APIs")
        pg.click("form[data-form=add] button[type=submit]"); pg.wait_for_selector(".hero h2")
        pg.click("[data-view=data]")
        pg.fill("[data-resume-form] textarea", "- Built a Python REST API with SQLite storage and an audit log (side project)")
        pg.click("[data-resume-form] button"); pg.wait_for_selector(".toast.on")
        pg.click("[data-view=board]"); pg.click(".card >> text=Aico"); pg.wait_for_selector(".req")
        self.assertEqual(pg.locator("[data-suggest]").count(), 0)  # no key, no button
        pg.click("[data-view=data]")
        pg.fill("[data-key-form] input", "not-a-key"); pg.click("[data-key-form] button"); pg.wait_for_selector(".err, .toast.on")
        pg.fill("[data-key-form] input", "sk-ant-test123"); pg.click("[data-key-form] button")
        pg.click("[data-view=board]"); pg.click(".card >> text=Aico"); pg.wait_for_selector("[data-suggest]")
        pg.click("[data-suggest]")
        pg.wait_for_selector("[data-copy-suggestion]")
        self.assertEqual(seen, ["sk-ant-test123"])
        self.assertIn("your line", pg.inner_text(".req .sug").lower())
        self.assertGreaterEqual(pg.locator(".req .sug mark").count(), 1)
        self.assertEqual(self.errors, [])

    def test_installable_files_served(self):
        import urllib.request, json as _j
        m = _j.loads(urllib.request.urlopen(self.s.base + "/manifest.webmanifest").read())
        self.assertEqual(m["display"], "standalone")
        for icon in m["icons"]:
            from urllib.parse import urljoin
            r = urllib.request.urlopen(urljoin(self.s.base + "/manifest.webmanifest", icon["src"])); self.assertEqual(r.headers["Content-Type"], "image/png")
        sw = urllib.request.urlopen(self.s.base + "/sw.js"); self.assertIn("javascript", sw.headers["Content-Type"])
        self.assertNotIn("/api/", sw.read().decode().split("startsWith")[0])  # never caches data
        with self.assertRaises(Exception): urllib.request.urlopen(self.s.base + "/secret.txt")

    def test_search_filters_board_and_keeps_focus(self):
        pg = self.page()
        self.add(pg, "Acme Corp", "Data Analyst")
        self.add(pg, "Globex", "Product Manager", stage="Saved")
        pg.click(".card >> text=Globex")
        pg.fill("textarea[name=text]", "Recruiter Priya said next week")
        pg.click("[data-note-form] button"); pg.wait_for_selector(".tl >> text=Recruiter Priya")
        pg.click("[data-go=board]")
        box = pg.locator("[data-search]")
        box.click(); box.type("pri", delay=30)
        pg.wait_for_selector(".search-count >> text=1 job match")
        self.assertEqual(pg.locator(".board .card").count(), 1)
        self.assertIn("Globex", pg.inner_text(".board"))
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-search]')"))  # still typing
        box.type("x", delay=30)
        pg.wait_for_selector(".search-count >> text=Nothing matches")
        self.assertEqual(pg.locator(".board .card").count(), 0)
        pg.keyboard.press("Escape")
        pg.wait_for_function("document.querySelectorAll('.board .card').length === 2")
        self.assertEqual(pg.locator(".search-count").count(), 0)
        # closed jobs that match are shown
        pg.click(".card >> text=Acme Corp"); pg.click("[data-close=rejected]"); pg.click("[data-go=board]")
        pg.fill("[data-search]", "acme")
        pg.wait_for_selector(".closed-list .card >> text=Acme Corp")
        pg.click("[data-search-clear]")
        pg.wait_for_function("!document.querySelector('.search-count')")
        self.assertEqual(self.errors, [])

    def test_reminder_links_and_calendar_download(self):
        pg = self.page()
        self.add(pg, "Initech", "Analyst")
        pg.click(".card >> text=Initech")
        pg.wait_for_selector(".remind")
        self.assertIn("the nudge day", pg.inner_text(".remind"))
        href = pg.get_attribute("[data-gcal]", "href")
        self.assertTrue(href.startswith("https://calendar.google.com/calendar/render?action=TEMPLATE"))
        self.assertIn("&ctz=", href)  # pinned to the viewer's time zone
        self.assertEqual(pg.get_attribute("[data-gcal]", "target"), "_blank")
        with pg.expect_download() as dl:
            pg.click("[data-ics]")
        self.assertIn("BEGIN:VEVENT", Path(dl.value.path()).read_text())
        pg.fill("[data-fu]", "2031-03-04"); pg.dispatch_event("[data-fu]", "change")
        pg.wait_for_selector(".remind >> text=this date")
        self.assertIn("dates=" + utc_stamp(pg, 2031, 3, 4, 9, 0), pg.get_attribute("[data-gcal]", "href"))  # exact UTC time
        pg.click("[data-view=data]")
        with pg.expect_download() as dl:
            pg.click("[data-ics-all]")
        import datetime as dt, zoneinfo
        tz = pg.evaluate("Intl.DateTimeFormat().resolvedOptions().timeZone")
        want = dt.datetime(2031, 3, 4, 9, 0, tzinfo=zoneinfo.ZoneInfo(tz)).astimezone(dt.timezone.utc)
        self.assertIn(f"DTSTART:{want:%Y%m%dT%H%M%SZ}", Path(dl.value.path()).read_text())  # 9:00 AM where the viewer is
        self.assertEqual(self.errors, [])

    def test_fill_from_link_keeps_typed_fields(self):
        self.s.stop()
        self.s = Server(read_posting=lambda url: {"source": "posting", "fields": {
            "company": "Initech", "title": "Data Analyst", "location": "Arlington, VA", "pay": "$85k-100k/yr",
            "posted_on": "2026-10-01", "description": "- Strong SQL\n- Tableau", "url": url}})
        pg = self.page()
        pg.click("[data-add]")
        pg.fill("input[name=title]", "My own title")
        pg.fill("input[name=url]", "https://jobs.example/1")
        pg.click("[data-fill-link]")
        pg.wait_for_function("document.querySelector('input[name=company]').value === 'Initech'")
        self.assertEqual(pg.input_value("input[name=title]"), "My own title")  # typed text is never overwritten
        self.assertEqual(pg.input_value("input[name=pay]"), "$85k-100k/yr")
        self.assertEqual(pg.input_value("input[name=posted_on]"), "2026-10-01")
        self.assertIn("Tableau", pg.input_value("textarea[name=description]"))
        # Issue #112: the toast text lands on the next frame, so wait for it rather than reading it blind
        pg.wait_for_function("document.getElementById('toast').textContent.includes('kept what you typed for title')")
        pg.fill("input[name=source]", "Referral")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero >> text=via Referral")
        self.assertEqual(self.errors, [])

    def test_interviews_and_pulse(self):
        pg = self.page()
        self.add(pg, "Initech", "Analyst")
        pg.click(".card >> text=Initech")
        pg.fill("[data-interview-form] input[name=starts_at]", "2031-05-06T14:30")
        pg.select_option("[data-interview-form] select[name=minutes]", "45")
        pg.fill("[data-interview-form] input[name=label]", "Phone screen with Dana")
        pg.fill("[data-interview-form] input[name=place]", "https://meet.example/abc")
        pg.click("[data-interview-form] button[type=submit]")
        pg.wait_for_selector("text=Phone screen with Dana")
        panel = pg.inner_text("section:has(h3:text('Interviews'))")
        self.assertIn("45 min", panel)
        self.assertIn("2:30", panel)
        href = pg.get_attribute("section:has(h3:text('Interviews')) a.btn", "href")
        self.assertIn("dates=" + utc_stamp(pg, 2031, 5, 6, 14, 30) + "%2F" + utc_stamp(pg, 2031, 5, 6, 15, 15), href)
        self.assertIn("ctz=", href)
        self.assertIn("scheduled for", pg.inner_text(".tl"))
        pg.click("[data-go=board]")
        self.assertIn("2:30", pg.inner_text(".card:has-text('Initech') .pill"))  # card shows the next interview
        pg.click("[data-view=pulse]")
        pg.wait_for_selector("text=Applications per week")
        self.assertEqual(pg.locator(".weeks .wk").count(), 8)
        self.assertIn("Not set", pg.inner_text(".srct"))
        pg.click("[data-view=board]"); pg.click(".card >> text=Initech")
        pg.click("[data-del-interview]")
        pg.wait_for_selector("text=No interviews scheduled yet.")
        self.assertEqual(self.errors, [])

    def test_edit_interview_keeps_stored_length_and_moved_details(self):
        # Issue #467: a moved interview is edited in place, not removed and retyped — its timeline
        # entry survives and its calendar UID is never reset. The form is the same one Add uses,
        # prefilled with that interview's own values, and a length that is not one of the offered
        # steps (an import or the API leaves a 75-minute interview) stays selectable instead of
        # silently becoming 45.
        pg = self.page(w=390, h=844)
        self.add(pg, "Moved Co", "Analyst")
        job_id = self.listed("Moved Co")["id"]
        status, raw = self.s.call("POST", "/api/jobs/%d/interviews" % job_id,
                                  {"starts_at": "2031-05-06T14:30", "minutes": 75,
                                   "label": "Panel", "place": "https://meet.example/old"})
        self.assertEqual(status, 201)
        iid = json.loads(raw)["interviews"][0]["id"]
        pg.reload(); pg.wait_for_selector(".board")
        pg.click(".card >> text=Moved Co")
        pg.wait_for_selector("[data-edit-interview]")
        # the Add form still offers exactly the five steps it always did
        self.assertEqual(pg.locator("[data-interview-form] select[name=minutes] option").count(), 5)
        self.assert_touch_targets(pg, ["[data-edit-interview]"], "interview row")
        pg.click("[data-edit-interview]")
        form = pg.locator("[data-interview-edit]")
        form.wait_for()
        # prefilled from the stored interview, 75 minutes included as a sixth option
        self.assertEqual(form.locator("input[name=starts_at]").input_value(), "2031-05-06T14:30")
        self.assertEqual(form.locator("input[name=label]").input_value(), "Panel")
        self.assertEqual(form.locator("input[name=place]").input_value(), "https://meet.example/old")
        self.assertEqual(form.locator("select[name=minutes]").input_value(), "75")
        self.assertEqual(form.locator("select[name=minutes] option").count(), 6)
        # the row's own form stands in for the Add form, so exactly one form can be submitted
        self.assertEqual(pg.locator("[data-interview-form]").count(), 1)
        form.locator("input[name=starts_at]").fill("2031-05-07T09:15")
        form.locator("input[name=place]").fill("Room 4, 2nd floor")
        pg.evaluate("""() => { window.__vibes = [];
            Object.defineProperty(navigator, 'vibrate', {configurable: true, value: p => { window.__vibes.push(p); return true; }}); }""")
        form.locator("button[type=submit]").click()
        pg.wait_for_selector("#toast >> text=Interview updated.")
        self.assertEqual(pg.evaluate("window.__vibes"), [20])  # H-2: one confirm haptic on Save
        pg.wait_for_selector("[data-interview-edit]", state="detached")
        # focus hands back to that interview's Edit button, not to <body>
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-edit-interview]')"))
        _, raw = self.s.call("GET", "/api/jobs/%d" % job_id)
        stored = json.loads(raw)["interviews"]
        self.assertEqual(len(stored), 1)  # PATCH, not a delete and a re-add
        self.assertEqual(stored[0]["id"], iid)  # the calendar UID's interview is the same record
        self.assertEqual(stored[0]["starts_at"], "2031-05-07T09:15")
        self.assertEqual(stored[0]["place"], "Room 4, 2nd floor")
        self.assertEqual(stored[0]["minutes"], 75)
        self.assertIn("Interview moved to", pg.inner_text(".tl"))
        self.assertNotIn("removed", pg.inner_text(".tl").lower())
        # Cancel leaves the interview exactly as it was and closes the form
        pg.click("[data-edit-interview]")
        pg.wait_for_selector("[data-interview-edit]")
        pg.click("[data-cancel-interview]")
        pg.wait_for_selector("[data-interview-edit]", state="detached")
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-edit-interview]')"))
        _, raw = self.s.call("GET", "/api/jobs/%d" % job_id)
        self.assertEqual(json.loads(raw)["interviews"][0]["starts_at"], "2031-05-07T09:15")
        self.assertEqual(self.errors, [])

    def test_pulse_weekly_comparison_line(self):
        import datetime as dt
        pg = self.page()
        now = dt.date.today()
        monday = now - dt.timedelta(days=now.weekday())
        previous_monday = monday - dt.timedelta(days=7)
        # Create the jobs with controlled creation timestamps, which seed their Applied events.
        jobs, events = [], []
        for i, (company, date) in enumerate((("This Week Co", monday), ("Last Week Co", previous_monday)), 1):
            stamp = int(dt.datetime.combine(date, dt.time(12), dt.timezone.utc).timestamp())
            jobs.append({"id": i, "company": company, "title": "Analyst", "location": "", "pay": "", "url": "",
                         "posted_on": "", "description": "", "stage": 1, "max_stage": 1, "closed_reason": None,
                         "follow_up_on": None, "stage_changed_at": stamp, "created_at": stamp, "updated_at": stamp, "source": ""})
            events.append({"id": i, "job_id": i, "at": stamp, "kind": "created", "text": "Applied."})
        self.s.call("POST", "/api/restore", {"app": "jobledger", "version": 1, "jobs": jobs, "events": events})
        pg.click("[data-view=pulse]")
        pg.wait_for_selector(".weeks")
        self.assertIn("1 application this week, 1 last week.", pg.inner_text("section:has(h3:text('Applications per week'))"))
        self.assertEqual([n for _, n in self.week_pairs(pg.get_attribute(".weeks", "aria-label"))], [0, 0, 0, 0, 0, 0, 1, 1])
        # Keep the time phrase fixed when its count is zero or plural.
        jobs[1]["created_at"] = int(dt.datetime.combine(previous_monday - dt.timedelta(days=7), dt.time(12), dt.timezone.utc).timestamp())
        jobs[1]["stage_changed_at"] = jobs[1]["created_at"]
        events[1]["at"] = jobs[1]["created_at"]
        jobs.append({**jobs[1], "id": 3, "company": "Last Week Co 2"})
        events.append({**events[1], "id": 3, "job_id": 3})
        self.s.call("POST", "/api/restore", {"app": "jobledger", "version": 1, "jobs": jobs, "events": events})
        pg.reload()
        pg.click("[data-view=pulse]")
        panel = pg.inner_text("section:has(h3:text('Applications per week'))")
        self.assertIn("1 application this week, 0 last week.", panel)

        for index, job in enumerate(jobs[1:], 2):
            job["created_at"] = int(dt.datetime.combine(previous_monday, dt.time(12), dt.timezone.utc).timestamp())
            job["stage_changed_at"] = job["created_at"]
            events[index - 1]["at"] = job["created_at"]
        self.s.call("POST", "/api/restore", {"app": "jobledger", "version": 1, "jobs": jobs, "events": events})
        pg.reload()
        pg.click("[data-view=pulse]")
        self.assertIn("1 application this week, 2 last week.", pg.inner_text("section:has(h3:text('Applications per week'))"))
        self.assertEqual(self.errors, [])

    def test_pulse_week_chart_names_each_week(self):
        # Issue #346: the chart is one role=img, so its label has to name every week and its number —
        # a week with 0 applications included — instead of eight bare numbers. The last entry is the
        # current week, and the sentence above the chart keeps its wording.
        import datetime as dt
        pg = self.page()
        now = dt.date.today()
        monday = now - dt.timedelta(days=now.weekday())
        quiet_monday = monday - dt.timedelta(days=7)
        three_weeks_back = monday - dt.timedelta(days=21)
        # one application this week, one three weeks back: last week has 0 and must still be named
        jobs, events = [], []
        for i, (company, date) in enumerate((("This Week Co", monday), ("Three Weeks Co", three_weeks_back)), 1):
            stamp = int(dt.datetime.combine(date, dt.time(12), dt.timezone.utc).timestamp())
            jobs.append({"id": i, "company": company, "title": "Analyst", "location": "", "pay": "", "url": "",
                         "posted_on": "", "description": "", "stage": 1, "max_stage": 1, "closed_reason": None,
                         "follow_up_on": None, "stage_changed_at": stamp, "created_at": stamp, "updated_at": stamp, "source": ""})
            events.append({"id": i, "job_id": i, "at": stamp, "kind": "created", "text": "Applied."})
        self.s.call("POST", "/api/restore", {"app": "jobledger", "version": 1, "jobs": jobs, "events": events})
        pg.reload()
        pg.click("[data-view=pulse]")
        pg.wait_for_selector(".weeks")
        label = pg.get_attribute(".weeks", "aria-label")
        pairs = self.week_pairs(label)
        self.assertEqual(len(pairs), 8, label)
        # the named span runs from the first week in the history to the current one
        self.assertEqual(pairs[0][0], self.week_name(pg, monday - dt.timedelta(days=7 * 7)), label)
        self.assertEqual(pairs[-1][0], self.week_name(pg, monday), label)
        self.assertEqual(pairs[-1][1], 1, label)
        # a week with no applications is named with its 0, not skipped
        self.assertEqual(pairs[-2], (self.week_name(pg, quiet_monday), 0), label)
        self.assertEqual(pairs[-4], (self.week_name(pg, three_weeks_back), 1), label)
        # the sentence above the chart keeps its wording
        self.assertIn("1 application this week, 0 last week.", pg.inner_text("section:has(h3:text('Applications per week'))"))
        self.assertEqual(self.errors, [])

    def test_past_interview_one_tap_follow_up(self):
        import datetime as dt
        pg = self.page(w=390, h=844)
        self.add(pg, "Follow-up Co", "Analyst")
        pg.click(".card >> text=Follow-up Co")
        pg.fill("[data-interview-form] input[name=starts_at]", "2020-01-02T10:00")
        pg.click("[data-interview-form] button[type=submit]")
        button = pg.locator("[data-follow-up-tomorrow]")
        button.wait_for()
        box = button.bounding_box()
        self.assertGreaterEqual(box["width"], 48)
        self.assertGreaterEqual(box["height"], 48)
        tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
        button.click()
        pg.wait_for_selector("#toast >> text=Follow-up date set.")
        pg.wait_for_selector("[data-follow-up-tomorrow]", state="detached")
        self.assertEqual(self.listed("Follow-up Co")["follow_up_on"], tomorrow)

        pg.click("[data-go=board]")
        self.add(pg, "Future follow-up Co", "Analyst")
        pg.click(".card >> text=Future follow-up Co")
        pg.fill("[data-interview-form] input[name=starts_at]", "2020-01-02T10:00")
        pg.click("[data-interview-form] button[type=submit]")
        pg.fill("[data-fu]", tomorrow)
        pg.dispatch_event("[data-fu]", "change")
        pg.wait_for_selector("[data-follow-up-tomorrow]", state="detached")

        pg.click("[data-go=board]")
        self.add(pg, "Closed interview Co", "Analyst")
        pg.click(".card >> text=Closed interview Co")
        pg.fill("[data-interview-form] input[name=starts_at]", "2020-01-02T10:00")
        pg.click("[data-interview-form] button[type=submit]")
        pg.click("[data-close=ghosted]")
        pg.wait_for_selector(".banner")
        self.assertEqual(pg.locator("[data-follow-up-tomorrow]").count(), 0)
        self.assertEqual(self.errors, [])

    def test_pulse_tab_counts_due_follow_ups(self):
        # Issue #144: the Pulse tab carries the engine's own due count as a badge, so a due
        # follow-up is visible without opening the tab. The count is pulse.follow_ups_due's
        # length (due today or overdue); a future date never counts, 0 hides the badge, and the
        # tab's name spells the number out ('Pulse, 2 follow-ups due').
        pg = self.page()
        tab = "[data-view=pulse]"
        def badge():
            return pg.locator(tab + " .tabcount")
        # nothing due: no badge, and the tab keeps its plain name
        self.assertEqual(badge().count(), 0)
        self.assertIsNone(pg.get_attribute(tab, "aria-label"))
        today = pg.evaluate("(() => { const t = new Date();"
                            " return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`; })()")
        future = pg.evaluate("(() => { const t = new Date(); t.setDate(t.getDate() + 30);"
                             " return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`; })()")
        # a future follow-up is not due: still hidden
        self.add_with_follow_up(pg, "Future Co", "Analyst", future)
        self.assertEqual(badge().count(), 0)
        self.assertIsNone(pg.get_attribute(tab, "aria-label"))
        # due today: one, spelled out in the label
        self.add_with_follow_up(pg, "Today Co", "Analyst", today)
        self.assertEqual(badge().inner_text(), "1")
        self.assertEqual(pg.get_attribute(tab, "aria-label"), "Pulse, 1 follow-up due")
        # overdue: two, and the label counts both (the plural form)
        self.add_with_follow_up(pg, "Overdue Co", "Analyst", "2020-01-01")
        self.assertEqual(badge().inner_text(), "2")
        self.assertEqual(pg.get_attribute(tab, "aria-label"), "Pulse, 2 follow-ups due")
        # the visible badge is hidden from assistive tech: the tab's name already says the count
        self.assertEqual(badge().get_attribute("aria-hidden"), "true")
        # each stage strip tile's name carries the count it shows
        for tile in pg.locator("[data-jump]").all():
            stage, count = tile.locator("span").inner_text(), int(tile.locator("b").inner_text())
            self.assertEqual(tile.get_attribute("aria-label").lower(), f"{stage}, {count} job{'' if count == 1 else 's'}".lower())
        # the badge is the engine's due list, not a second calculation: /api/pulse and the Pulse
        # view's Follow-ups due panel both say the same number
        self.assertEqual(len(json.loads(self.s.call("GET", "/api/pulse")[1])["follow_ups_due"]), 2)
        pg.click(tab)
        pg.wait_for_selector("text=Applications per week")
        self.assertEqual(pg.locator("section:has(h3:text('Follow-ups due')) .fu").count(), 2)
        # clearing the overdue date drops it from the tab too
        pg.click("[data-view=board]")
        pg.click(".card >> text=Overdue Co")
        pg.wait_for_selector("[data-fu-clear]")
        pg.click("[data-fu-clear]")
        pg.wait_for_function("document.querySelector('[data-view=pulse]').getAttribute('aria-label') === 'Pulse, 1 follow-up due'")
        self.assertEqual(badge().inner_text(), "1")
        # and clearing the last one hides the badge again
        pg.click("[data-view=board]")
        pg.click(".card >> text=Today Co")
        pg.wait_for_selector("[data-fu-clear]")
        pg.click("[data-fu-clear]")
        pg.wait_for_function("!document.querySelector('[data-view=pulse]').hasAttribute('aria-label')")
        self.assertEqual(badge().count(), 0)
        self.assertEqual(self.errors, [])

    def test_offer_follow_up_reads_reply_due_on_card_and_pulse(self):
        # Issue #1042: an Offer's follow-up date is the day its reply is due, so its card and its Pulse
        # row say "Reply due today" on the day and "Reply due <Day> <n> <Mon>" otherwise. Other stages
        # keep the follow-up wording, and an Offer whose reply is due counts in the Pulse follow-ups due.
        pg = self.page()
        today = dt.date.today()
        later = today + dt.timedelta(days=30)
        later_label = f"Reply due {later:%a} {later.day} {later:%b}"
        self.add(pg, "Offer Co", "Analyst")  # Applied = stage 1
        pg.click(".card:has-text('Offer Co') [data-move]")
        pg.wait_for_selector(".movemenu")
        pg.click("[data-move-to='4']")
        pg.wait_for_selector("[data-col='4'] .card >> text=Offer Co")
        self.set_follow_up(pg, "Offer Co", today.isoformat())
        self.assertIn("Reply due today", pg.locator(".card", has_text="Offer Co").inner_text())
        self.add_with_follow_up(pg, "Applied Co", "Analyst", today.isoformat())
        self.assertIn("Follow-up due", pg.locator(".card", has_text="Applied Co").inner_text())
        self.assertNotIn("Reply due", pg.locator(".card", has_text="Applied Co").inner_text())
        pg.click("[data-view=pulse]")
        pg.wait_for_selector("text=Applications per week")
        rows = pg.locator("section:has(h3:text('Follow-ups due')) .fu")
        self.assertEqual(rows.count(), 2)
        self.assertIn("Reply due today", rows.filter(has_text="Offer Co").inner_text())
        self.assertIn("follow-up", rows.filter(has_text="Applied Co").inner_text())
        self.assertNotIn("Reply due", rows.filter(has_text="Applied Co").inner_text())
        # a reply date still ahead is not due, so it leaves the Pulse list but reads on the card
        pg.click("[data-view=board]")
        self.set_follow_up(pg, "Offer Co", later.isoformat())
        self.assertIn(later_label, pg.locator(".card", has_text="Offer Co").inner_text())
        self.assertEqual(self.errors, [])

    def set_follow_up(self, pg, company, when):
        pg.click(".card >> text=%s" % company)
        pg.wait_for_selector("[data-fu]")
        pg.fill("[data-fu]", when)
        pg.dispatch_event("[data-fu]", "change")
        pg.wait_for_selector("#toast >> text=Follow-up date set.")
        pg.click("[data-go=board]")

    def test_board_columns_lead_with_overdue_follow_ups(self):
        # Issue #238: the board is ordered by stage_changed_at, so a follow-up three weeks overdue
        # could sit below fresh cards. Each column now leads with the follow-ups due, most overdue
        # first, then the rest in the board's own order. Adding three jobs in the wrong date order and
        # one with no follow-up proves the leading order comes from the due dates, not from the order
        # the cards happened to be added in.
        pg = self.page()
        self.add_with_follow_up(pg, "Newest Due Co", "Analyst", "2020-09-01")
        self.add_with_follow_up(pg, "Oldest Due Co", "Analyst", "2020-01-01")
        self.add_with_follow_up(pg, "Middle Due Co", "Analyst", "2020-06-01")
        self.add(pg, "Fresh Co", "Analyst")  # no follow-up: not due, so it comes after them
        order = pg.eval_on_selector_all("[data-col='1'] .card b", "els => els.map((e) => e.textContent)")
        self.assertEqual(order, ["Oldest Due Co", "Middle Due Co", "Newest Due Co", "Fresh Co"])
        self.assertEqual(self.errors, [])

    def test_drag_and_drop(self):
        pg = self.page()
        self.add(pg, "Dragco", "Analyst")
        pg.drag_and_drop(".card >> text=Dragco", "[data-col='3']")
        pg.wait_for_selector("[data-col='3'] .card")
        self.assertEqual(pg.locator("[data-col='3'] .card").count(), 1)

    def test_validation_error_shown(self):
        pg = self.page()
        pg.click("[data-add]")
        pg.fill("input[name=company]", "X"); pg.fill("input[name=title]", "Y"); pg.fill("input[name=posted_on]", "2026-01-01")
        pg.evaluate("document.querySelector('input[name=url]').type='text'")
        pg.fill("input[name=url]", "ftp://nope")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".err")
        self.assertIn("http", pg.inner_text(".err"))

    def test_markup_in_text_is_escaped(self):
        pg = self.page()
        self.add(pg, "<img src=x onerror=window.__pwned=1>", "<b>t</b>")
        self.assertIsNone(pg.evaluate("window.__pwned"))
        self.assertIn("<img", pg.inner_text(".card"))

    def test_job_view_escapes_source(self):
        # Issue #103: the job view's "via" chip must escape the stored source like every other field.
        pg = self.page()
        pg.click("[data-add]")
        pg.fill("input[name=company]", "Src Co"); pg.fill("input[name=title]", "Analyst")
        pg.fill("input[name=source]", "<img src=x onerror=window.__pwned=1>")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        self.assertIsNone(pg.evaluate("window.__pwned"))
        self.assertEqual(pg.locator(".hero img").count(), 0)
        self.assertIn("<img", pg.inner_text(".hero .chips"))
        self.assertEqual(self.errors, [])
        pg.context.close()

    def test_pulse_and_backup_restore(self):
        pg = self.page()
        self.add(pg, "Alpha", "A"); self.add(pg, "Beta", "B")
        pg.click("[data-view=pulse]")
        pg.wait_for_selector(".tiles")
        self.assertIn("2", pg.inner_text(".tiles"))
        pg.click("[data-view=data]")
        with pg.expect_download() as dl:
            pg.click("[data-backup]")
        path = dl.value.path()
        pg.click("[data-view=board]")
        pg.click(".card >> text=Alpha"); pg.click("[data-delete]"); pg.click("[data-delete-yes]")
        pg.wait_for_selector(".board")
        self.assertEqual(pg.locator(".card").count(), 1)
        pg.click("[data-view=data]")
        pg.set_input_files("[data-restore-file]", path)
        pg.click("[data-restore-yes]")
        pg.wait_for_selector(".toast.on")
        pg.click("[data-view=board]")
        self.assertEqual(pg.locator(".card").count(), 2)
        pg.click("[data-view=data]")
        with pg.expect_download() as dl:
            pg.click("[data-export-csv]")
        self.assertTrue(Path(dl.value.path()).read_text().startswith("company"))

    def test_last_backup_line_and_reminder(self):
        # Issue #212: the Data tab tells the user when they last backed up, and nudges
        # calmly when the only copy on earth is missing or stale. Nothing shows with
        # no jobs (there is nothing to protect).
        pg = self.page()
        pg.click("[data-view=data]")
        pg.wait_for_selector("[data-backup]")
        self.assertEqual(pg.locator(".backup-when").count(), 0)
        self.assertEqual(pg.locator(".backup-remind").count(), 0)
        # a job on the board makes the reminder appear
        pg.click("[data-view=board]")  # [data-add] lives on the board, not the Data tab
        self.add(pg, "Backup Co", "Analyst")
        pg.click("[data-view=data]")
        pg.wait_for_selector(".backup-remind")
        self.assertIn("keep your job search safe", pg.inner_text(".backup-remind"))
        # the nudge is a plain hint: no warn/danger colour class that implies an alarm
        self.assertEqual(pg.get_attribute(".backup-remind", "class"), "hint backup-remind")
        self.assertEqual(pg.locator(".backup-when").count(), 0)  # no date yet
        # a successful download records today and shows the date above the button
        with pg.expect_download() as dl:
            pg.click("[data-backup]")
        pg.wait_for_selector(".backup-when")
        today = pg.evaluate("(() => { const t = new Date();"
                            " return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`; })()")
        self.assertEqual(pg.evaluate("localStorage.getItem('jobledger.lastBackup')"), today)
        self.assertIn("Last backup:", pg.inner_text(".backup-when"))
        self.assertEqual(pg.locator(".backup-remind").count(), 0)  # fresh backup, no nudge
        # thirteen days: still fresh enough; no nudge, date still shown
        fresh = pg.evaluate("(() => { const t = new Date(); t.setDate(t.getDate() - 13);"
                            " return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`; })()")
        pg.evaluate("(v) => localStorage.setItem('jobledger.lastBackup', v)", fresh)
        pg.click("[data-view=board]"); pg.click("[data-view=data]")
        pg.wait_for_selector(".backup-when")
        self.assertEqual(pg.locator(".backup-remind").count(), 0)
        # fourteen days: stale, so the reminder is back
        stale = pg.evaluate("(() => { const t = new Date(); t.setDate(t.getDate() - 14);"
                             " return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`; })()")
        pg.evaluate("(v) => localStorage.setItem('jobledger.lastBackup', v)", stale)
        pg.click("[data-view=board]"); pg.click("[data-view=data]")
        pg.wait_for_selector(".backup-remind")
        self.assertIn("Last backup:", pg.inner_text(".backup-when"))
        # a value that is not a date we wrote is treated as "never backed up"
        pg.evaluate("localStorage.setItem('jobledger.lastBackup', 'not a date')")
        pg.click("[data-view=board]"); pg.click("[data-view=data]")
        pg.wait_for_selector(".backup-remind")
        self.assertEqual(pg.locator(".backup-when").count(), 0)
        self.assertEqual(self.errors, [])

    def test_backup_summary_line_and_copy(self):
        # Issue #474: after a backup the person has a file and a toast and nothing durable that says
        # what the file held. The Data tab keeps the job count, the people count and the file name
        # beside the last-backup date, and Copy summary puts that one plain line on the clipboard so
        # it can be pasted next to the file. Before the first backup the line says so and there is
        # nothing to copy. The copied line is exactly the line on screen, and it never carries a job,
        # a person, the resume or the API key.
        pg = self.page()
        pg.click("[data-view=data]")
        pg.wait_for_selector("[data-backup]")
        # before the first backup: one plain line, and no button to copy it
        self.assertEqual(pg.inner_text("[data-backup-facts]"), "No backup yet")
        self.assertEqual(pg.locator("[data-copy-backup]").count(), 0)
        # a job with a person on it, and a resume on file that must never reach the copied line
        pg.click("[data-view=board]")
        self.add(pg, "Summary Co", "Analyst")
        pg.click(".card >> text=Summary Co")
        pg.wait_for_selector("[data-contact-form]")
        pg.fill("[data-contact-form] input[name=name]", "Dana Lee")
        pg.click("[data-contact-form] button")
        pg.wait_for_selector("text=Dana Lee")
        pg.click("[data-go=board]")
        pg.click("[data-view=data]")
        pg.fill("[data-resume-form] textarea", "- Secret resume line")
        pg.click("[data-resume-form] button")
        pg.wait_for_selector("#toast >> text=Resume saved.")
        # after a backup the line names the date, the job count, the people count and the file
        with pg.expect_download() as dl:
            pg.click("[data-backup]")
        name = dl.value.suggested_filename
        self.assertRegex(name, r"^jobledger-backup-\d{4}-\d{2}-\d{2}-1job\.json$")
        pg.wait_for_selector("[data-copy-backup]")
        line = pg.inner_text("[data-backup-facts]")
        self.assertTrue(line.startswith("Last backup: "), line)
        self.assertIn("1 job", line)
        self.assertIn("1 person", line)
        self.assertIn(name, line)
        # the copy goes through the clipboard API: spy on it so the assertion is about what we wrote,
        # not about the test browser's clipboard permission, and prove it is the line on screen
        pg.evaluate("() => { window.__copied = null; navigator.clipboard.writeText = (t) => { window.__copied = t; return Promise.resolve(); }; }")
        pg.click("[data-copy-backup]")
        pg.wait_for_selector("#toast >> text=Summary copied.")
        copied = pg.evaluate("() => window.__copied")
        self.assertEqual(copied, line)
        for secret in ("Summary Co", "Analyst", "Dana", "Secret resume", "sk-ant"):
            self.assertNotIn(secret, copied)
        self.assertEqual(self.errors, [])

    def test_downloads_toast_their_result(self):
        # Issue #111: on a phone the tap alone gives no feedback, so both download handlers
        # have to confirm. A failed export must still show the server's error, not a success.
        pg = self.page()
        self.add(pg, "Toast Co", "Analyst")
        pg.click(".card >> text=Toast Co")
        pg.wait_for_selector("[data-ics]")
        with pg.expect_download() as dl:
            pg.click("[data-ics]")
        self.assertIn("BEGIN:VEVENT", Path(dl.value.path()).read_text())
        pg.wait_for_selector("#toast >> text=Calendar file downloaded.")
        pg.click("[data-view=data]")
        with pg.expect_download() as dl:
            pg.click("[data-export-csv]")
        pg.wait_for_selector("#toast >> text=Spreadsheet downloaded.")
        # the error path still wins: a failing export toasts the failure and never the success
        pg.route("**/api/export.csv", lambda route: route.fulfill(
            status=500, content_type="application/json", body='{"error":"Export failed."}'))
        pg.click("[data-export-csv]")
        pg.wait_for_selector("#toast >> text=Export failed.")
        self.assertNotIn("Spreadsheet downloaded.", pg.inner_text("#toast"))
        self.assertEqual(self.errors, [])

    def test_bad_backup_file_rejected(self):
        pg = self.page()
        pg.click("[data-view=data]")
        bad = Path(tempfile.mkdtemp()) / "x.json"; bad.write_text('{"hello": 1}')
        pg.set_input_files("[data-restore-file]", str(bad))
        pg.wait_for_selector(".err")
        self.assertEqual(pg.locator("[data-restore-yes]").count(), 0)

    def test_restore_confirm_names_the_backup_before_replacing(self):
        # Issue #488: with three similar backup files on a phone, the confirm step has to name
        # which one this is before a stray tap replaces everything. It reads the file's own
        # exported_at as the day it was saved ("Backup saved 3 Dec 2026"), says how many jobs
        # and contacts it brings, and says what it replaces. A file saved before the field
        # existed, or written with a value that is not a real time, is 'Backup of unknown
        # date' — never a guessed day. Cancel takes the focus, so nothing is replaced until
        # the second tap.
        pg = self.page()
        self.add(pg, "Current Co", "Analyst")
        pg.click("[data-view=data]")

        def pick(doc):
            f = Path(tempfile.mkdtemp()) / "backup.json"
            f.write_text(json.dumps(doc))
            pg.set_input_files("[data-restore-file]", str(f))
            pg.wait_for_selector("[data-restore-yes]")
            return pg.inner_text("[data-restore-summary]")

        # Local noon on 3 Dec 2026 in the browser's own zone: unambiguously that day everywhere.
        stamp = pg.evaluate("() => Math.floor(new Date(2026, 11, 3, 12).getTime() / 1000)")
        jobs = [{"id": i + 1, "company": "C%d" % (i + 1), "title": "Analyst"} for i in range(12)]
        contacts = [{"name": "Person %d" % i} for i in range(4)]
        summary = pick({"app": "jobledger", "version": 1, "exported_at": stamp, "jobs": jobs, "contacts": contacts})
        self.assertIn("Backup saved 3 Dec 2026: 12 jobs, 4 contacts. This replaces your current 1 job.", summary)
        # Cancel is the default focus, and nothing is replaced until the second tap
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-restore-no]')"))
        self.assertEqual([j["company"] for j in json.loads(self.s.call("GET", "/api/jobs")[1])], ["Current Co"])
        pg.click("[data-restore-no]")
        pg.wait_for_selector("[data-restore-yes]", state="detached")
        self.assertEqual([j["company"] for j in json.loads(self.s.call("GET", "/api/jobs")[1])], ["Current Co"])

        # A file without exported_at names no day, not a made-up one
        summary = pick({"app": "jobledger", "version": 1, "jobs": jobs[:1], "contacts": []})
        self.assertIn("Backup of unknown date: 1 job, 0 contacts. This replaces your current 1 job.", summary)
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-restore-no]')"))

        # A value that is not a Unix time in seconds is unknown too, never a guessed day
        summary = pick({"app": "jobledger", "version": 1, "exported_at": "2026-12-03", "jobs": jobs[:1]})
        self.assertTrue(summary.startswith("Backup of unknown date:"), summary)
        self.assertEqual(self.errors, [])

    def test_rejected_restore_keeps_confirm_and_resets_input(self):
        # Issue #110: a restore the server rejects (here: a backup with no events array) used
        # to disappear the confirm step with only a toast. The confirm must stay up with the
        # error shown in place. Separately, the file input has to reset after reading so
        # picking the very same file again fires change and re-opens the confirm.
        pg = self.page()
        bad = Path(tempfile.mkdtemp()) / "bad.json"
        bad.write_text('{"app": "jobledger", "jobs": [{"company": "X", "title": "Y"}]}')
        pg.click("[data-view=data]")
        pg.set_input_files("[data-restore-file]", str(bad))
        pg.wait_for_selector("[data-restore-yes]")
        # the value is cleared as soon as the file has been read
        self.assertEqual(pg.evaluate("document.querySelector('[data-restore-file]').value"), "")
        # re-picking the same file works, not just picking a different one
        pg.set_input_files("[data-restore-file]", str(bad))
        pg.wait_for_selector("[data-restore-yes]")
        self.assertEqual(pg.evaluate("document.querySelector('[data-restore-file]').value"), "")
        # Replace my data: the server rejects it, but the confirm panel must stay up with the
        # error shown in place so the user can just try again (or pick a different file)
        pg.click("[data-restore-yes]")
        pg.wait_for_selector(".err")
        self.assertTrue(pg.locator("[data-restore-yes]").is_visible(), "confirm panel must stay on failure")
        self.assertIn("backup", pg.inner_text(".err"))
        # cancelling afterwards still clears the panel (regression: the failure does not pin it)
        pg.click("[data-restore-no]")
        pg.wait_for_selector("[data-restore-yes]", state="detached")
        self.assertEqual(self.errors, [])

    def test_phone_width_has_no_sideways_page_scroll(self):
        pg = self.page(w=390, h=800)
        self.add(pg, "Phone Co", "Role")
        for v in ("board", "job", "pulse", "data"):
            pg.click(f"[data-view={v}]")
            self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth"), 391, v)
        self.assertEqual(self.errors, [])

    def test_dark_theme_applies(self):
        pg = self.page(scheme="dark")
        bg = pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()")
        self.assertEqual(bg, "#0c111b")
        pg.click("[data-view=data]"); pg.select_option("[data-theme]", "light")
        self.assertEqual(pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()"), "#e9edf4")

    def test_theme_color_metas_follow_the_theme(self):
        # Issue #512: a static indigo theme-color held the Android status bar and the installed-app
        # title bar light over a dark app. There are now two metas, one per OS setting, each the
        # flat --bg surface of its theme; the in-app pick rewrites both (a browser picks a meta by
        # the OS setting, not by data-theme), and System hands each meta its own theme back.
        pg = self.page(scheme="light")
        light_bg = pg.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--bg').trim()")
        dark_bg = pg.evaluate("""() => {
          const r = document.documentElement;
          r.setAttribute('data-theme', 'dark');
          const v = getComputedStyle(r).getPropertyValue('--bg').trim();
          r.removeAttribute('data-theme');
          return v;
        }""")
        self.assertNotEqual(light_bg, dark_bg, "the two themes must paint different surfaces")
        # both metas exist, each naming its own OS setting and that theme's flat surface
        self.assertEqual(self.theme_colors(pg),
                         {"(prefers-color-scheme: light)": light_bg,
                          "(prefers-color-scheme: dark)": dark_bg})
        self.assertEqual(len(pg.evaluate(THEME_COLORS)), 2, "exactly one meta per OS setting")
        # a manual pick rewrites the live content of both, whichever way it goes
        pg.click("[data-view=data]")
        pg.select_option("select[data-theme]", "dark")  # <html> carries data-theme too once a theme is picked
        self.assertEqual([m["content"] for m in pg.evaluate(THEME_COLORS)], [dark_bg, dark_bg])
        pg.select_option("select[data-theme]", "light")
        self.assertEqual([m["content"] for m in pg.evaluate(THEME_COLORS)], [light_bg, light_bg])
        # System removes data-theme and gives each meta its own theme's surface back
        pg.select_option("select[data-theme]", "system")
        self.assertEqual(pg.get_attribute("html", "data-theme"), None)
        self.assertEqual(self.theme_colors(pg),
                         {"(prefers-color-scheme: light)": light_bg,
                          "(prefers-color-scheme: dark)": dark_bg})
        self.assertEqual(self.errors, [])

    def test_token_gate(self):
        self.s.stop()
        self.s = Server(token="pw")
        ctx = self.browser.new_context()
        pg = ctx.new_page()
        pg.goto(self.s.base + "/")
        pg.wait_for_selector("[data-token-form]")
        pg.fill("input[name=token]", "pw"); pg.click("[data-token-form] button")
        pg.wait_for_selector(".board")

    def test_board_move_menu(self):
        # Req. 9: stage change from the board without opening the job — two taps on touch
        pg = self.page()
        self.assertIn("Drag a card", pg.locator("p.hint").first.inner_text())
        self.add(pg, "Acme Corp", "Data Analyst")  # Applied = stage 1
        pg.click("[data-move]")
        pg.wait_for_selector(".movemenu")
        pg.click("[data-move-to='2']")
        pg.wait_for_selector("[data-col='2'] .card >> text=Acme Corp")
        self.assertEqual(pg.locator("[data-col='1'] .card").count(), 0)
        pg.wait_for_function("document.querySelector('.toast').textContent.includes('Moved to Screen')")
        self.assertIn("Moved to Screen", pg.inner_text(".toast"))
        # toggle open, then Escape dismisses with the job unmoved
        pg.click("[data-move]")
        pg.wait_for_selector(".movemenu")
        pg.keyboard.press("Escape")
        pg.wait_for_selector(".movemenu", state="detached")
        self.assertEqual(pg.locator("[data-col='2'] .card").count(), 1)
        self.assertEqual(self.errors, [])

    def test_board_card_shortcuts(self):
        # Issue #46 (A-6): the two most frequent maintenance taps sit on the board card itself,
        # so neither costs opening the job. Contacted is hidden until the job has a person on it.
        pg = self.page()
        self.add(pg, "Shortcut Co", "Analyst")
        card = pg.locator(".card:has-text('Shortcut Co')")
        self.assertEqual(card.locator("[data-card-contacted]").count(), 0)
        self.assertEqual(card.locator("[data-card-fu]").count(), 1)
        self.assertIn("Shortcut Co", card.locator("[data-card-fu]").get_attribute("aria-label"))
        want = pg.evaluate("(() => { const t = new Date(); t.setDate(t.getDate() + 7);"
                           " return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`; })()")
        # keyboard reachable, and the tap does not open the job
        pg.focus(".card:has-text('Shortcut Co') [data-card-fu]")
        pg.keyboard.press("Enter")
        pg.wait_for_function("(w) => fetch('/api/jobs').then((r) => r.json())"
                             ".then((js) => js.some((x) => x.company === 'Shortcut Co' && x.follow_up_on === w))", arg=want)
        self.assertEqual(pg.locator(".board").count(), 1)  # still on the board
        pg.wait_for_function("document.querySelector('.toast').textContent.includes('Follow-up set for')")
        self.assertIn("Follow-up set for", pg.inner_text(".toast"))
        # a job with a person gets the Contacted action; the stamp goes to that first contact
        pg.click(".card >> text=Shortcut Co")
        pg.wait_for_selector("[data-contact-form]")
        pg.fill("[data-contact-form] input[name=name]", "Dana Lee")
        pg.click("[data-contact-form] button")
        pg.wait_for_selector("text=Dana Lee")
        pg.click("[data-go=board]")
        card = pg.locator(".card:has-text('Shortcut Co')")
        self.assertEqual(card.locator("[data-card-contacted]").count(), 1)
        self.assertIn("Dana Lee", card.locator("[data-card-contacted]").get_attribute("aria-label"))
        today = pg.evaluate("(() => { const t = new Date();"
                            " return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`; })()")
        pg.click(".card:has-text('Shortcut Co') [data-card-contacted]")
        pg.wait_for_function("(t) => fetch('/api/jobs').then((r) => r.json())"
                             ".then((js) => (js.find((x) => x.company === 'Shortcut Co').contacts[0] || {}).last_contacted_on === t)", arg=today)
        self.assertEqual(pg.locator(".board").count(), 1)
        pg.wait_for_function("document.querySelector('.toast').textContent.includes('Marked Dana Lee contacted today')")
        self.assertIn("Marked Dana Lee contacted today", pg.inner_text(".toast"))
        job = self.listed("Shortcut Co")
        self.assertEqual(job["follow_up_on"], want)
        self.assertEqual(job["contacts"][0]["last_contacted_on"], today)
        # the card's other affordances still work: the Move menu opens on the same card
        self.assertEqual(pg.locator("[data-move]").count(), 1)
        self.assertEqual(self.errors, [])

    def test_job_view_advance_button_and_stage_labels(self):
        # Issue #71: the job view offers the next stage in one tap, keeps the stage
        # buttons' aria-pressed, and never clips a stage name at phone width.
        pg = self.page(w=390, h=800)
        self.add(pg, "Advance Co", "Analyst")  # Applied = stage 1
        pg.click(".card >> text=Advance Co")
        pg.wait_for_selector(".hero")
        # the primary button names the stage one step ahead
        self.assertEqual(pg.locator("[data-advance]").count(), 1)
        self.assertIn("Move to Screen", pg.inner_text("[data-advance]"))
        # the stage track keeps aria-pressed on its buttons
        for i in range(5):
            self.assertEqual(pg.get_attribute(f"[data-stage='{i}']", "aria-pressed"),
                             "true" if i == 1 else "false")
        # at 390px no stage name clips: each step's content fits its box
        steps = pg.locator(".step")
        self.assertEqual(steps.count(), 5)
        for i in range(steps.count()):
            step = steps.nth(i)
            name = step.inner_text()
            self.assertLessEqual(step.evaluate("e => e.scrollWidth"), step.evaluate("e => e.clientWidth"), name)
        # one tap advances a stage and toasts
        pg.click("[data-advance]")
        pg.wait_for_selector("[data-stage='2'][aria-pressed='true']")
        pg.wait_for_function("document.querySelector('.toast').textContent.includes('Moved to Screen')")
        self.assertIn("Moved to Screen", pg.inner_text(".toast"))
        self.assertIn("Move to Interview", pg.inner_text("[data-advance]"))
        # a closed job hides the button entirely, at any stage
        pg.click("[data-close=ghosted]")
        pg.wait_for_selector(".banner")
        self.assertEqual(pg.locator("[data-advance]").count(), 0)
        pg.click("[data-reopen]")
        pg.wait_for_selector(".banner", state="detached")
        self.assertEqual(pg.locator("[data-advance]").count(), 1)
        # walking to Offer ends the offer to advance (there is no stage beyond it)
        pg.click("[data-advance]")
        pg.wait_for_selector("[data-stage='3'][aria-pressed='true']")
        pg.click("[data-advance]")
        pg.wait_for_selector("[data-stage='4'][aria-pressed='true']")
        self.assertEqual(pg.locator("[data-advance]").count(), 0)
        self.assertEqual(self.errors, [])
        pg.context.close()

    def test_job_view_next_line(self):
        # Issue #366 (SPEC W3): the job view opens on the one thing to do next — the next upcoming
        # interview, else the follow-up date ('Follow up now' once that day is here or past), else
        # nothing at all (the line is hidden). Closed jobs show no line. The words carry the meaning;
        # the line is plain text with the shared date formatters, never colour alone.
        import datetime as dt
        pg = self.page()
        # no interview, no follow-up date: the line is hidden rather than shown empty
        self.add(pg, "Quiet Co", "Analyst")
        pg.click(".card >> text=Quiet Co")
        pg.wait_for_selector(".hero h2")
        self.assertEqual(pg.locator("[data-next]").count(), 0)
        pg.click("[data-go=board]")
        # a future follow-up date reads its own date through the shared formatter, not a colour
        future = dt.date.today() + dt.timedelta(days=10)
        self.add_with_follow_up(pg, "Future Co", "Analyst", future.isoformat())
        pg.click(".card >> text=Future Co")
        pg.wait_for_selector("[data-next]")
        self.assertTrue(pg.locator("[data-next]").evaluate("el => !!(el.compareDocumentPosition(document.querySelector('.hero')) & Node.DOCUMENT_POSITION_FOLLOWING)"))
        self.assertIn("Follow up %s" % self.week_name(pg, future), pg.inner_text("[data-next]"))
        self.assertEqual(pg.locator("[data-next] .pill").count(), 0)  # text, not a colour-only chip
        pg.click("[data-go=board]")
        # an overdue follow-up switches the wording to 'Follow up now'
        self.add_with_follow_up(pg, "Overdue Co", "Analyst", "2020-01-01")
        pg.click(".card >> text=Overdue Co")
        pg.wait_for_selector("[data-next]")
        line = pg.inner_text("[data-next]")
        self.assertIn("Follow up now", line)
        self.assertNotIn("2020", line)
        pg.click("[data-go=board]")
        # the next upcoming interview wins over a follow-up date, and follows the shared formatter
        self.add(pg, "Interview Co", "Analyst")
        pg.click(".card >> text=Interview Co")
        pg.wait_for_selector("[data-interview-form]")
        pg.fill("[data-interview-form] input[name=starts_at]", "2031-05-06T14:30")
        pg.fill("[data-interview-form] input[name=label]", "Phone screen")
        pg.click("[data-interview-form] button[type=submit]")
        pg.wait_for_selector("text=Phone screen")
        pg.fill("[data-fu]", future.isoformat())
        pg.dispatch_event("[data-fu]", "change")
        pg.wait_for_selector("#toast >> text=Follow-up date set.")
        line = pg.inner_text("[data-next]")
        self.assertIn("Interview", line)
        self.assertIn("2:30", line)  # whenLocal formats 14:30 as 2:30
        self.assertNotIn("Follow up", line)
        # a closed job is off the board and gets no line, even with a future follow-up date
        pg.click("[data-close=ghosted]")
        pg.wait_for_selector(".banner")
        self.assertEqual(pg.locator("[data-next]").count(), 0)
        self.assertEqual(self.errors, [])
        pg.context.close()

    def test_close_as_row_is_a_named_group_at_360px(self):
        # Item #1163: the "Close as:" row is a group named by its label, so the accessibility tree
        # announces what the three buttons do. Each button keeps its data-close hook and 48px height
        # at a 360px phone width, and the label's size comes from the .close-label class.
        pg = self.page(w=360, h=800)
        self.add(pg, "Group Co", "Analyst")
        pg.click(".card >> text=Group Co")
        pg.wait_for_selector(".hero")
        group = pg.get_by_role("group", name="Close as")
        self.assertEqual(group.count(), 1)
        buttons = group.get_by_role("button")
        self.assertEqual(buttons.count(), 3)
        self.assertEqual(pg.locator(".btns[role=group] [data-close]").count(), 3)
        for r in ["rejected", "withdrawn", "ghosted"]:
            box = pg.locator(f"[data-close={r}]").bounding_box()
            self.assertGreaterEqual(box["height"], 48, r)
        self.assertEqual(pg.locator(".close-label").inner_text(), "Close as:")
        self.assertEqual(pg.locator(".close-label").evaluate("e => getComputedStyle(e).fontSize"), "13px")
        self.assertEqual(self.errors, [])
        pg.context.close()

    def test_board_move_menu_keyboard_focus(self):
        # Issue #19: render() replaces the board DOM; opening/closing the Move
        # menu must not drop keyboard focus to <body>.
        pg = self.page()
        self.add(pg, "Acme Corp", "Data Analyst")  # Applied = stage 1, id is the only card
        pg.focus("[data-move]")
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-move]')"))
        move_id = pg.get_attribute("[data-move]", "data-move")
        pg.keyboard.press("Enter")
        pg.wait_for_selector(".movemenu")
        # Menu opens expanded and focus moves into it (first menu item), not to body.
        self.assertEqual(pg.get_attribute("[data-move]", "aria-expanded"), "true")
        self.assertFalse(pg.evaluate("document.activeElement === document.body"))
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-move-to]')"))
        self.assertEqual(pg.evaluate("document.activeElement.getAttribute('data-open')"), move_id)
        # Escape closes the menu and returns focus to the same card's Move button.
        pg.keyboard.press("Escape")
        pg.wait_for_selector(".movemenu", state="detached")
        self.assertEqual(pg.get_attribute("[data-move]", "aria-expanded"), "false")
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-move]')"))
        self.assertEqual(pg.evaluate("document.activeElement.getAttribute('data-move')"), move_id)
        # Selecting a stage from the keyboard also returns focus to that card's Move button.
        pg.keyboard.press("Enter")
        pg.wait_for_selector(".movemenu")
        pg.evaluate("document.querySelector(\"[data-move-to='2']\").focus()")
        pg.keyboard.press("Enter")
        pg.wait_for_selector("[data-col='2'] .card >> text=Acme Corp")
        pg.wait_for_selector(".movemenu", state="detached")
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-move]')"))
        self.assertEqual(pg.evaluate("document.activeElement.getAttribute('data-move')"), move_id)
        self.assertEqual(self.errors, [])

    def test_view_focus_and_tablist_keys(self):
        # Focus follows view changes into #view (once per change), the tablist works from the keyboard,
        # and closing the add/edit form returns focus to the control that opened it.
        pg = self.page()
        self.add(pg, "Acme Corp", "Data Analyst")
        pg.focus("[data-col='1'] .cardbody")
        pg.keyboard.press("Enter")  # open the job with the keyboard
        pg.wait_for_selector(".hero h2")
        self.assertTrue(pg.evaluate("document.getElementById('view').contains(document.activeElement)"))
        self.assertEqual(pg.get_attribute("#view", "role"), "tabpanel")
        self.assertEqual(pg.get_attribute("#view", "aria-labelledby"), "tab-job")
        self.assertEqual(pg.get_attribute("#tab-board", "aria-controls"), "view")
        self.assertEqual(pg.get_attribute("[data-view=job]", "tabindex"), "0")
        self.assertEqual(pg.get_attribute("[data-view=board]", "tabindex"), "-1")
        # Edit form: cancelling returns focus to Edit details.
        pg.focus("[data-edit]")
        pg.keyboard.press("Enter")
        pg.wait_for_selector("form[data-form=edit]")
        pg.focus("form[data-form=edit] [data-cancel-form]")
        pg.keyboard.press("Enter")
        pg.wait_for_selector("form[data-form=edit]", state="detached")
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-edit]')"))
        # Arrow keys, Home and End move focus between tabs; they wrap at both ends.
        pg.focus("[data-view=job]")
        pg.keyboard.press("ArrowRight")
        self.assertEqual(pg.evaluate("document.activeElement.dataset.view"), "pulse")
        pg.keyboard.press("End")
        self.assertEqual(pg.evaluate("document.activeElement.dataset.view"), "data")
        pg.keyboard.press("ArrowRight")
        self.assertEqual(pg.evaluate("document.activeElement.dataset.view"), "board")
        pg.keyboard.press("ArrowLeft")
        self.assertEqual(pg.evaluate("document.activeElement.dataset.view"), "data")
        pg.keyboard.press("Home")
        self.assertEqual(pg.evaluate("document.activeElement.dataset.view"), "board")
        # Activating a tab switches the view and moves focus into #view.
        pg.keyboard.press("Enter")
        pg.wait_for_selector(".board")
        self.assertTrue(pg.evaluate("document.getElementById('view').contains(document.activeElement)"))
        # Cancelling the add form returns focus to Add job.
        pg.click("[data-add]")
        pg.wait_for_selector("form[data-form=add]")
        pg.focus("form[data-form=add] [data-cancel-form]")
        pg.keyboard.press("Enter")
        pg.wait_for_selector("form[data-form=add]", state="detached")
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-add]')"))
        self.assertEqual(self.errors, [])

    def test_escape_closes_clean_add_and_edit_forms_and_returns_focus(self):
        # Issue #413: Escape closes an open Add job or Edit details form when no field is dirty,
        # and focus goes back to the button that opened it. A dirty form stays open with its text.
        pg = self.page()
        self.add(pg, "Esc Co", "Analyst")
        pg.click("[data-col='1'] .cardbody")
        pg.wait_for_selector(".hero h2")
        pg.click("[data-go=board]")

        pg.click("[data-add]")
        pg.wait_for_selector("form[data-form=add]")
        # The opening action leaves focus on #view, an ancestor of the form.
        pg.keyboard.press("Escape")
        pg.wait_for_selector("form[data-form=add]", state="detached")
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-add]')"))

        pg.click("[data-add]")
        pg.wait_for_selector("form[data-form=add]")
        pg.fill("form[data-form=add] input[name=company]", "Half typed")
        pg.focus("form[data-form=add] input[name=company]")
        pg.keyboard.press("Escape")
        self.assertTrue(pg.locator("form[data-form=add]").is_visible())
        self.assertEqual(pg.locator("form[data-form=add] input[name=company]").input_value(), "Half typed")
        pg.click("form[data-form=add] [data-cancel-form]")
        pg.wait_for_selector("form[data-form=add]", state="detached")

        pg.click("[data-col='1'] .cardbody")
        pg.wait_for_selector(".hero h2")
        pg.click("[data-edit]")
        pg.wait_for_selector("form[data-form=edit]")
        pg.focus("form[data-form=edit] input[name=title]")
        pg.keyboard.press("Escape")
        pg.wait_for_selector("form[data-form=edit]", state="detached")
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-edit]')"))

        pg.click("[data-edit]")
        pg.wait_for_selector("form[data-form=edit]")
        pg.fill("form[data-form=edit] input[name=title]", "Changed title")
        pg.focus("form[data-form=edit] input[name=title]")
        pg.keyboard.press("Escape")
        self.assertTrue(pg.locator("form[data-form=edit]").is_visible())
        self.assertEqual(pg.locator("form[data-form=edit] input[name=title]").input_value(), "Changed title")
        self.assertEqual(self.errors, [])

    def test_android_back_closes_clean_add_and_edit_forms(self):
        pg = self.page()
        self.add(pg, "Back Co", "Analyst")
        pg.click("[data-col='1'] .cardbody")
        pg.wait_for_selector(".hero h2")
        pg.click("[data-go=board]")

        pg.click("[data-add]")
        pg.wait_for_selector("form[data-form=add]")
        pg.evaluate("history.back()")
        pg.wait_for_selector("form[data-form=add]", state="detached")
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-add]')"))

        pg.click("[data-col='1'] .cardbody")
        pg.wait_for_selector(".hero h2")
        pg.click("[data-edit]")
        pg.wait_for_selector("form[data-form=edit]")
        pg.evaluate("history.back()")
        pg.wait_for_selector("form[data-form=edit]", state="detached")
        self.assertTrue(pg.evaluate("document.activeElement.matches('[data-edit]')"))
        self.assertEqual(self.errors, [])

    def test_focus_on_job_add_and_restore_confirm(self):
        # Opening these views replaces #view's contents; focus must remain in the
        # view or move to a meaningful control instead of falling back to <body>.
        pg = self.page()
        self.add(pg, "Focus Co", "Analyst")
        pg.click("[data-col='1'] .cardbody")
        pg.wait_for_selector(".hero h2")
        self.assertFalse(pg.evaluate("document.activeElement === document.body"))
        self.assertTrue(pg.evaluate("document.getElementById('view').contains(document.activeElement)"))

        pg.click("[data-go=board]")
        pg.click("[data-add]")
        pg.wait_for_selector("form[data-form=add]")
        self.assertFalse(pg.evaluate("document.activeElement === document.body"))
        self.assertTrue(pg.evaluate("document.getElementById('view').contains(document.activeElement)"))

        pg.click("[data-cancel-form]")
        pg.click("[data-view=data]")
        backup = Path(tempfile.mkdtemp()) / "backup.json"
        backup.write_text(json.dumps({"app": "jobledger", "jobs": [], "events": []}))
        pg.set_input_files("[data-restore-file]", str(backup))
        pg.wait_for_selector("[data-restore-yes]")
        self.assertFalse(pg.evaluate("document.activeElement === document.body"))
        self.assertTrue(pg.evaluate("document.getElementById('view').contains(document.activeElement)"))
        self.assertEqual(self.errors, [])

    def test_touch_board_hint(self):
        # Req. 9: on touch devices the board hint must not describe drag-and-drop
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.s.base + "/")
        pg.wait_for_selector(".board")
        hint = pg.locator("p.hint").first.inner_text()
        self.assertIn("Move button", hint)
        self.assertNotIn("Drag", hint)
        self.assertEqual(self.errors, [])
        ctx.close()

    def test_req12_phone_touch_sizing_and_board(self):
        # Req. 12 (U-1): primary controls reach >=44px touch height at phone widths only;
        # (U-2, as superseded by DESIGN W4 / #140): at phone widths the board shows one stage at a time,
        # switched from the stage strip (no sideways scroll); (U-3): the small-text floor (12px labels / 13px hints).
        pg = self.page(w=390, h=800)
        tab_h = pg.evaluate("document.querySelector('.tab').getBoundingClientRect().height")
        self.assertGreaterEqual(tab_h, 44, "tab")
        btn_h = pg.evaluate("document.querySelector('button.btn').getBoundingClientRect().height")
        self.assertGreaterEqual(btn_h, 44, "btn")
        strip_fs = float(pg.evaluate("getComputedStyle(document.querySelector('.strip span')).fontSize").replace("px", ""))
        self.assertGreaterEqual(strip_fs, 12, "strip label")
        hint_fs = float(pg.evaluate("getComputedStyle(document.querySelector('p.hint')).fontSize").replace("px", ""))
        self.assertGreaterEqual(hint_fs, 13, "hint")
        self.assertEqual(pg.locator(".board .col:visible").count(), 1)
        # strip as stage switch: tapping a stage shows its column and only that one
        pg.click("#strip div[data-jump='2']")
        self.assertEqual(pg.locator(".board .col:visible").get_attribute("aria-label"), "Screen")
        self.assertEqual(pg.evaluate("document.querySelector('.board').scrollLeft"), 0)
        # keyboard path on the same switch
        pg.focus("#strip div[data-jump='4']")
        pg.keyboard.press("Enter")
        self.assertEqual(pg.locator(".board .col:visible").get_attribute("aria-label"), "Offer")
        # #422: the Pulse tab's due badge gets the same 12px floor; an overdue follow-up makes it show
        self.add_with_follow_up(pg, "Due Co", "Role", "2020-01-01")
        badge_fs = float(pg.evaluate("getComputedStyle(document.querySelector('[data-view=pulse] .tabcount')).fontSize").replace("px", ""))
        self.assertGreaterEqual(badge_fs, 12, "tab count")
        fit = pg.evaluate("(() => { const t = document.querySelector('[data-view=pulse]').getBoundingClientRect();"
                          " const b = document.querySelector('[data-view=pulse] .tabcount').getBoundingClientRect();"
                          " return [t.height, b.left >= t.left, b.right <= t.right, b.top >= t.top, b.bottom <= t.bottom]; })()")
        self.assertGreaterEqual(fit[0], 48, "pulse tab height")
        self.assertEqual(fit[1:], [True, True, True, True], "tab count fits inside the Pulse tab")
        # job view: stage steps reach the touch target too
        self.add(pg, "Phone Co", "Role")
        pg.click(".cardbody")
        pg.wait_for_selector(".hero")
        step_h = pg.evaluate("document.querySelector('.step').getBoundingClientRect().height")
        self.assertGreaterEqual(step_h, 44, "step")
        step_fs = float(pg.evaluate("getComputedStyle(document.querySelector('.step')).fontSize").replace("px", ""))
        self.assertGreaterEqual(step_fs, 12, "step label")
        # desktop widths are untouched: 34px-ish buttons and the wide board layout
        pg2 = self.page(w=1280, h=900)
        btn_h2 = pg2.evaluate("document.querySelector('button.btn').getBoundingClientRect().height")
        self.assertLess(btn_h2, 44, "desktop button stays small")
        badge_fs2 = float(pg2.evaluate("getComputedStyle(document.querySelector('[data-view=pulse] .tabcount')).fontSize").replace("px", ""))
        self.assertEqual(badge_fs2, 11.5, "desktop tab count unchanged")
        snap2 = pg2.evaluate("getComputedStyle(document.querySelector('.board')).scrollSnapType")
        self.assertEqual(snap2, "none")
        self.assertEqual(self.errors, [])

    def test_issue67_phone_touch_targets_are_48px(self):
        # Issue #67: every control the item names paints at least 48x48 at a phone width, on a
        # populated board, a job view and the Data tab; the prep row is one 48px target with a
        # >=24px box inside it; and none of it leaks into the desktop layout.
        pg = self.page(w=390, h=800)
        self.add(pg, "Target Co", "Analyst")
        # a populated search adds the Clear search .linkbtn; the Move menu adds .menui
        pg.fill("[data-search]", "Target")
        pg.wait_for_selector(".search-count")
        pg.click("[data-move]")
        pg.wait_for_selector(".movemenu")
        # the update prompt and the Drive sync pill only render on their own triggers (an
        # update check, a lapsed sync grant); inject one of each so the CSS that ships is what
        # this test measures — the same way the 360px toolbar test injects .pro-hint.
        pg.evaluate("""() => {
          const b = document.createElement('div');
          b.className = 'banner update-banner';
          b.innerHTML = '<button class="update-dismiss" type="button">\u00d7</button>';
          document.body.prepend(b);
          const g = document.createElement('button');
          g.id = 'gsc'; g.textContent = 'Sync now';
          document.body.appendChild(g);
        }""")
        self.assert_touch_targets(pg, [".tab", ".toolbar .btn", ".movebtn", ".menui", ".linkbtn",
                                       ".strip div[data-jump]", ".update-dismiss", "#gsc",
                                       "[data-search]"], "board")
        # job view: the back button and the stage steps
        pg.keyboard.press("Escape")
        pg.wait_for_selector(".movemenu", state="detached")
        pg.click(".cardbody")
        pg.wait_for_selector(".hero")
        pg.click("[data-prep-defaults]")
        pg.wait_for_selector("[data-prep]")
        self.assert_touch_targets(pg, [".back", ".step", ".hero .btn", "select[name=minutes]"], "job")
        row = pg.evaluate(SIZE, ".prep-row")
        self.assertGreaterEqual(row[1], 48, "prep row height")
        box = pg.evaluate(SIZE, ".prep-row input[type=checkbox]")
        self.assertGreaterEqual(box[0], 24, "prep checkbox width")
        self.assertGreaterEqual(box[1], 24, "prep checkbox height")
        # the label wraps the whole row, so a tap on the text toggles the box
        pg.click(".prep-row span")
        pg.wait_for_selector("[data-prep]:checked")
        # Data tab: its buttons, the theme select and the resume textarea
        pg.click("[data-view=data]")
        pg.wait_for_selector("[data-resume-form]")
        self.assert_touch_targets(pg, ["[data-backup]", "select[data-theme]",
                                       "[data-resume-form] textarea"], "data")
        # desktop (>560px) is unchanged: the same controls keep their compact size
        pg2 = self.page(w=1280, h=900)
        self.add(pg2, "Desktop Co", "Analyst")
        for sel in (".tab", ".toolbar .btn", ".movebtn"):
            self.assertLess(pg2.evaluate(SIZE, sel)[1], 48, "desktop %s height" % sel)
        pg2.click(".cardbody")
        pg2.wait_for_selector(".hero")
        pg2.click("[data-prep-defaults]")
        pg2.wait_for_selector("[data-prep]")
        self.assertLess(pg2.evaluate(SIZE, ".prep-row")[1], 48, "desktop prep row stays inline")
        self.assertLess(pg2.evaluate(SIZE, ".prep-row input[type=checkbox]")[0], 48, "desktop checkbox keeps its native size")
        self.assertEqual(self.errors, [])

    def test_tab_through_board_shows_focus_ring(self):
        # Issue #75: tabbing through the board must paint a real ring on every listed control
        # it lands on — card body and Move button included, not just bare <button>/<a> — and
        # the ring has to be the 2px accent ring at a 2px offset, not the UA default.
        pg = self.page()
        self.add(pg, "Acme Corp", "Data Analyst")
        pg.evaluate("document.activeElement.blur()")
        seen = {}
        for _ in range(30):
            pg.keyboard.press("Tab")
            ring = self.ring(pg)
            if not ring:
                continue
            self.assertGreater(ring["width"], 0, "focused element paints no ring")
            for sel in ring["matches"]:
                seen[sel] = ring
        for sel in (".tab", ".cardbody", ".movebtn"):
            self.assertIn(sel, seen, "tabbing never reached " + sel)
            self.assert_ring(seen[sel], sel)
        # the Move menu opened from the keyboard rings its items too
        pg.focus("[data-move]")
        pg.keyboard.press("Enter")
        pg.wait_for_selector(".movemenu")
        pg.keyboard.press("Tab")
        self.assert_ring(self.ring(pg), ".menui")
        pg.keyboard.press("Escape")
        pg.wait_for_selector(".movemenu", state="detached")
        # job view: the stage track's steps. A programmatic focus() after a mouse click keeps
        # Chromium in pointer modality, so :focus-visible never matches there — Tab is the
        # only honest way to land on the step with the keyboard ring the stylesheet promises.
        pg.click(".cardbody")
        pg.wait_for_selector(".hero")
        step_ring = None
        for _ in range(40):
            pg.keyboard.press("Tab")
            ring = self.ring(pg)
            if ring and ".step" in ring["matches"]:
                step_ring = ring
                break
        self.assertIsNotNone(step_ring, "tabbing never reached .step")
        self.assert_ring(step_ring, ".step")
        self.assertEqual(self.errors, [])

    def test_forced_colors_and_prefers_contrast_borders(self):
        # Issue #75: the glass edges are translucent and vanish when the OS forces colors or
        # the user asks for more contrast, so every surface needs a solid, measurable border.
        cases = (
            ({"forced_colors": "active"}, {".card": 1, ".col": 1, ".btn": 1, "input": 1, ".panel": 1, ".step": 1, ".pill": 1}),
            ({"contrast": "more"}, {".card": 2, ".col": 2, ".btn": 2, "input": 2, ".panel": 2, ".step": 1, ".pill": 1}),
        )
        for media, floors in cases:
            try:
                pg = self.page(**media)
            except TypeError:  # this Playwright predates emulation for this media feature
                self.skipTest("playwright cannot emulate %s" % ", ".join(media))
            pg.click("[data-add]")
            pg.fill("input[name=company]", "Contrast Co"); pg.fill("input[name=title]", "Analyst")
            pg.fill("textarea[name=description]", "- Experience with SQL")
            pg.click("form[data-form=add] button[type=submit]")
            pg.wait_for_selector(".hero h2")
            # a resume match gives the job view real .pill elements to measure
            pg.click("[data-view=data]")
            pg.fill("[data-resume-form] textarea", "- Built SQL reports")
            pg.click("[data-resume-form] button")
            pg.wait_for_selector(".toast.on")
            pg.click("[data-view=board]")
            self.assert_border(pg, {s: f for s, f in floors.items() if s in (".card", ".col", ".btn", "input")}, media)
            pg.click(".cardbody")
            pg.wait_for_selector(".req")
            self.assert_border(pg, {s: f for s, f in floors.items() if s in (".panel", ".step", ".pill")}, media)
            pg.context.close()
        self.assertEqual(self.errors, [])

    def test_phone_toolbar_at_360px(self):
        # Issue #76: at 360px the search takes its own row, Add job is full-width with a
        # 48px target, and a Play-build-style Free tier counter sits on its own line.
        # The Play build is the only place .pro-hint renders; inject one so the layout
        # we ship is what this test measures regardless of build variant.
        pg = self.page(w=360, h=740)
        self.add(pg, "Toolbar Co", "Role")
        pg.evaluate(
            "() => { const s = document.createElement('span'); s.className = 'hint mono pro-hint';"
            " s.setAttribute('role', 'status'); s.textContent = 'Free tier: 1/20 applications';"
            " document.querySelector('.toolbar').appendChild(s); }"
        )
        toolbar_overflow = pg.evaluate(
            "document.querySelector('.toolbar').scrollWidth - document.querySelector('.toolbar').clientWidth"
        )
        self.assertLessEqual(toolbar_overflow, 0, "toolbar has no horizontal overflow at 360px")
        # scoped to the toolbar: an empty Saved column renders a second data-add button (Issue #73)
        for sel in ("[data-search]", ".toolbar [data-add]", ".pro-hint"):
            self.assertTrue(pg.locator(sel).is_visible(), sel)
        # search on its own row: its bottom is at or above the Add button's top
        search_rect = pg.evaluate("JSON.parse(JSON.stringify(document.querySelector('.search').getBoundingClientRect()))")
        add_rect = pg.evaluate("JSON.parse(JSON.stringify(document.querySelector('[data-add]').getBoundingClientRect()))")
        hint_rect = pg.evaluate("JSON.parse(JSON.stringify(document.querySelector('.pro-hint').getBoundingClientRect()))")
        self.assertGreaterEqual(add_rect["top"], search_rect["bottom"] - 0.5, "Add button wraps below search")
        self.assertGreaterEqual(hint_rect["top"], add_rect["bottom"] - 0.5, "Free tier counter wraps below Add")
        # Add job is full-width (spans the toolbar) with a >=48px target
        tb_rect = pg.evaluate("JSON.parse(JSON.stringify(document.querySelector('.toolbar').getBoundingClientRect()))")
        self.assertAlmostEqual(add_rect["left"], tb_rect["left"], delta=2)
        self.assertAlmostEqual(add_rect["right"], tb_rect["right"], delta=2)
        self.assertGreaterEqual(add_rect["height"], 48, "Add job is a 48px target")
        self.assertEqual(self.errors, [])
        pg.context.close()

    def test_w3_strip_and_due_badge_above_the_fold_at_360x740(self):
        # DESIGN W3 (glance test): the pipeline reads in two seconds, so on the cover screen the
        # stage strip and the due badge end above the fold at 360x740 with 12 jobs and one follow-up
        # due. Nothing in the default state may push them below 740: the board hint sits under the
        # strip (it cannot push it), no banner is up by default, and an update banner that does
        # appear sits above the view and must still leave the strip above the fold.
        for i in range(12):
            body = {"company": "Fold Co %d" % i, "title": "Role", "stage": i % 2}  # a new job starts at Saved or Applied
            if i == 0:
                body["follow_up_on"] = "2020-01-01"  # overdue, so it counts as due
            _, raw = self.s.call("POST", "/api/jobs", body)
            self.s.call("POST", "/api/jobs/%d/move" % json.loads(raw)["id"], {"stage": i % 5})
        pg = self.page(w=360, h=740)

        def bottom(sel):
            return pg.evaluate("(s) => { const e = document.querySelector(s); return e ? e.getBoundingClientRect().bottom : Infinity; }", sel)

        badge = "[data-view=pulse] .tabcount"
        self.assertEqual(pg.locator(".board-hint").count(), 1, "the hint is up in the default state")
        self.assertEqual(pg.locator(".banner").count(), 0, "no banner in the default state")
        self.assertEqual(pg.inner_text(badge), "1")
        self.assertLessEqual(bottom(".strip"), 740, "stage strip ends below the fold")
        self.assertLessEqual(bottom(badge), 740, "due badge ends below the fold")
        # the update banner is inserted above #view (app.ts renderUpdateBanner); it must not push
        # the strip or the badge below the fold
        pg.evaluate("""() => {
          const b = document.createElement('div');
          b.className = 'banner update-banner';
          b.innerHTML = '<span>Update available</span><button class="update-dismiss" type="button">×</button>';
          document.querySelector('.wrap').insertBefore(b, document.getElementById('view'));
        }""")
        self.assertLessEqual(bottom(".strip"), 740, "update banner pushes the strip below the fold")
        self.assertLessEqual(bottom(badge), 740, "update banner pushes the due badge below the fold")
        # opening a card retires the board hint, and the strip stays where it was
        pg.click(".cardbody")
        pg.wait_for_selector(".hero")
        pg.click("[data-go=board]")
        self.assertEqual(pg.locator(".board-hint").count(), 0)
        self.assertLessEqual(bottom(".strip"), 740)
        self.assertEqual(self.errors, [])
        pg.context.close()

    def test_phone_toolbar_at_390px(self):
        # Issue #76: same stacking rules hold at 390px, without injecting the Play-build-only counter.
        pg = self.page(w=390, h=800)
        self.add(pg, "Toolbar Co", "Role")
        toolbar_overflow = pg.evaluate(
            "document.querySelector('.toolbar').scrollWidth - document.querySelector('.toolbar').clientWidth"
        )
        self.assertLessEqual(toolbar_overflow, 0, "toolbar has no horizontal overflow at 390px")
        self.assertTrue(pg.locator("[data-search]").is_visible())
        self.assertTrue(pg.locator(".toolbar [data-add]").is_visible())
        search_rect = pg.evaluate("JSON.parse(JSON.stringify(document.querySelector('.search').getBoundingClientRect()))")
        add_rect = pg.evaluate("JSON.parse(JSON.stringify(document.querySelector('[data-add]').getBoundingClientRect()))")
        self.assertGreaterEqual(add_rect["top"], search_rect["bottom"] - 0.5, "Add button wraps below search")
        self.assertGreaterEqual(add_rect["height"], 48, "Add job is a 48px target")
        self.assertEqual(self.errors, [])
        pg.context.close()

    def test_board_hint_collapses_after_first_open(self):
        # Issue #76: the how-to hint shows until the first card is opened or moved, then
        # collapses; the collapsed state survives a reload via localStorage.
        pg = self.page(w=390, h=800)
        self.assertEqual(pg.locator("p.hint.board-hint").count(), 1)
        self.add(pg, "Acme Corp", "Analyst")
        # adding a job (even through its auto-open) does NOT itself collapse the hint
        self.assertEqual(pg.locator("p.hint.board-hint").count(), 1)
        pg.click(".card >> text=Acme Corp")   # explicit card open
        pg.click("[data-go=board]")
        self.assertEqual(pg.locator("p.hint.board-hint").count(), 0)
        pg.reload(); pg.wait_for_selector(".board")
        self.assertEqual(pg.locator("p.hint.board-hint").count(), 0)
        self.assertEqual(self.errors, [])
        pg.context.close()

    def test_board_hint_collapses_after_first_move(self):
        # Issue #76: a move from the board (Move menu) also retires the hint.
        pg = self.page(w=390, h=800)
        self.assertEqual(pg.locator("p.hint.board-hint").count(), 1)
        self.add(pg, "Moveco", "Analyst")
        self.assertEqual(pg.locator("p.hint.board-hint").count(), 1)
        pg.click("[data-move]")          # opens the move menu, no hint change
        pg.wait_for_selector(".movemenu")
        pg.click("[data-move-to='2']")   # moveTo() → hint collapses
        # at phone width only the selected stage shows (DESIGN W4, #140): the moved card is attached, not visible
        pg.wait_for_selector("[data-col='2'] .card >> text=Moveco", state="attached")
        self.assertEqual(pg.locator("p.hint.board-hint").count(), 0)
        self.assertEqual(self.errors, [])
        pg.context.close()

    def test_empty_board_states(self):
        # Issue #73: the first-run board offers the Add job form and says where the data lives;
        # a board holding only Saved jobs still tells every other column how a job gets in.
        pg = self.page()
        first = pg.locator("[data-first-run]")
        self.assertEqual(first.count(), 1)
        self.assertIn("Add your first job", first.locator("button[data-add]").inner_text())
        self.assertNotRegex(first.inner_text(), r"(?i)\bAI\b")  # DESIGN.md section 2: no product jargon
        self.assertIn("Add job", pg.inner_text("[data-col='0'] .empty"))
        for i in (1, 2, 3, 4):
            self.assertIn("Drop a job here", pg.inner_text(f"[data-col='{i}'] .empty"))
        # the empty state's button opens the very same Add job form as the toolbar's
        first.locator("button[data-add]").click()
        pg.wait_for_selector("form[data-form=add]")
        pg.fill("input[name=company]", "Saved Co")
        pg.fill("input[name=title]", "Analyst")
        pg.select_option("select[name=stage]", label="Saved")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        pg.click("[data-go=board]")
        # first run is over: the block is gone, the one card sits in Saved, the rest still explain themselves
        self.assertEqual(pg.locator("[data-first-run]").count(), 0)
        self.assertEqual(pg.locator(".board .card").count(), 1)
        self.assertEqual(pg.locator("[data-col='0'] .card").count(), 1)
        self.assertEqual(pg.locator("[data-col='0'] .empty").count(), 0)
        for i in (1, 2, 3, 4):
            self.assertIn("Drop a job here", pg.inner_text(f"[data-col='{i}'] .empty"))
        # touch: there is no drag, so the columns name the Move button on the card instead
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        tp = ctx.new_page()
        tp.on("pageerror", lambda e: self.errors.append(str(e)))
        tp.goto(self.s.base + "/")
        tp.wait_for_selector(".board")
        for i in (1, 2, 3, 4):
            self.assertIn("Move a job here from its Move button", tp.inner_text(f"[data-col='{i}'] .empty"))
        self.assertEqual(self.errors, [])
        ctx.close()

    def test_add_form_remembers_starting_stage_and_source(self):
        pg = self.page()
        pg.click("[data-add]")
        pg.fill("input[name=company]", "First Co")
        pg.fill("input[name=title]", "Analyst")
        pg.fill("input[name=source]", "Referral")
        pg.select_option("select[name=stage]", label="Saved")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        pg.click("[data-go=board]")
        pg.click("[data-add]")
        self.assertEqual(pg.input_value("input[name=company]"), "")
        self.assertEqual(pg.input_value("input[name=title]"), "")
        self.assertEqual(pg.input_value("input[name=url]"), "")
        self.assertEqual(pg.input_value("input[name=source]"), "Referral")
        self.assertEqual(pg.input_value("select[name=stage]"), "0")
        pg.context.close()

    def test_add_form_remembers_applied_stage(self):
        # Review of #280: a stage-1 ('Applied') add must be remembered, not fall back to Saved.
        pg = self.page()
        pg.click("[data-add]")
        pg.fill("input[name=company]", "Applied Co")
        pg.fill("input[name=title]", "Analyst")
        pg.select_option("select[name=stage]", label="Applied")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        pg.click("[data-go=board]")
        pg.click("[data-add]")
        self.assertEqual(pg.input_value("select[name=stage]"), "1")
        pg.context.close()

    def test_add_form_storage_failure_does_not_block_add(self):
        pg = self.page()
        pg.evaluate("Object.defineProperty(Storage.prototype, 'setItem', { configurable: true, value() { throw new Error('storage denied'); } })")
        pg.click("[data-add]")
        pg.fill("input[name=company]", "Storage Co")
        pg.fill("input[name=title]", "Analyst")
        pg.fill("input[name=source]", "Referral")
        pg.select_option("select[name=stage]", label="Saved")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        self.assertEqual(self.listed("Storage Co")["stage"], 0)
        pg.context.close()

    def toast_text(self, pg, want):
        """Wait for the toast region to carry exactly want (Issue #112 sets it a frame after the call)."""
        pg.wait_for_function("(w) => document.getElementById('toast').textContent === w", arg=want)

    def test_repeated_toast_is_announced_again(self):
        # Issue #112: a role=status live region is announced only when its content changes, so
        # two identical messages in a row ('Resume saved.' twice) were silent the second time.
        # toast() clears the region and refills it on the next frame, making every call a change.
        pg = self.page()
        pg.click("[data-view=data]")
        pg.fill("[data-resume-form] textarea", "- Built Python APIs")
        pg.click("[data-resume-form] button")
        self.toast_text(pg, "Resume saved.")
        pg.evaluate("""() => {
          window.__toastSeen = [];
          const el = document.getElementById('toast');
          new MutationObserver(() => window.__toastSeen.push(el.textContent))
            .observe(el, {childList: true, characterData: true, subtree: true});
        }""")
        pg.fill("[data-resume-form] textarea", "- Built Python APIs")
        pg.click("[data-resume-form] button")
        pg.wait_for_function("() => (window.__toastSeen || []).includes('Resume saved.')")
        seen = pg.evaluate("() => window.__toastSeen")
        self.assertIn("", seen, "the live region was never cleared between two identical messages")
        self.assertEqual([t for t in seen if t][-1], "Resume saved.")  # and refilled after the clear
        self.assertLess(seen.index(""), seen.index("Resume saved."), "cleared before the text went back in")
        self.assertEqual(self.errors, [])

    def test_an_empty_toast_is_never_shown(self):
        # Review of #133: toast() added .on before the frame that set the text, so the padded box
        # showed empty for a frame (and a '.toast.on' wait returned before the text arrived, which
        # failed test_play in CI). The observer runs before the next frame, so any .on with no text
        # seen here is that empty state.
        pg = self.page()
        pg.click("[data-view=data]")
        pg.evaluate("""() => {
          window.__emptyShown = 0;
          const el = document.getElementById('toast');
          new MutationObserver(() => {
            if (el.classList.contains('on') && !el.textContent) window.__emptyShown++;
          }).observe(el, {attributes: true, childList: true, characterData: true, subtree: true});
        }""")
        pg.fill("[data-resume-form] textarea", "- Built Python APIs")
        pg.click("[data-resume-form] button")
        self.toast_text(pg, "Resume saved.")
        self.assertEqual(pg.evaluate("window.__emptyShown"), 0, "the toast was shown with no text in it")
        self.assertEqual(self.errors, [])

    def test_toast_timer_is_not_shortened_by_an_earlier_message(self):
        # Issue #112: each call arms its own dismiss timer, and an earlier one must not cut the
        # newer message short. The first message's deadline is 2200ms after it is shown. The second
        # arrives after 1000ms of that, so the check at 2300ms after the first is past the first
        # deadline and before the second's, and it waits on the page clock rather than a fixed sleep.
        pg = self.page()
        pg.click("[data-view=data]")
        pg.evaluate("""() => {
          window.__shown = 0;
          const el = document.getElementById('toast');
          new MutationObserver(() => { if (el.textContent) window.__shown++; })
            .observe(el, {childList: true, characterData: true, subtree: true});
        }""")
        pg.fill("[data-resume-form] textarea", "- Built Python APIs")
        pg.click("[data-resume-form] button")
        pg.wait_for_function("() => window.__shown >= 1")
        first = pg.evaluate("performance.now()")  # at or after the first message was shown
        pg.wait_for_function("(t) => performance.now() >= t", arg=first + 1000)
        pg.fill("[data-resume-form] textarea", "- Built Python APIs with tests")
        pg.click("[data-resume-form] button")
        pg.wait_for_function("() => window.__shown >= 2")
        pg.wait_for_function("(t) => performance.now() >= t", arg=first + 2300)
        self.assertTrue(pg.evaluate("document.getElementById('toast').classList.contains('on')"),
                        "an earlier message's timer cut the newer one short")
        self.assertEqual(pg.inner_text("#toast"), "Resume saved.")
        self.assertEqual(self.errors, [])

    def test_action_toasts_last_longer_and_hold_while_touched(self):
        # Issue #446: a toast with a button stays 6 s and a delete toast 8 s, so the button can be
        # reached. Its dismiss timer pauses while the pointer is on it or pressing it, or focus is
        # inside it, and resumes with the time left. The page clock is faked before the app loads and
        # paused, so the durations are exact (run_for) rather than slept.
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844})
        ctx.clock.install()
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.s.base + "/")
        pg.wait_for_selector(".board")
        pg.clock.pause_at(pg.evaluate("Date.now()") + 1000)
        on = lambda: pg.evaluate("document.getElementById('toast').classList.contains('on')")
        def show(msg, kind=None):
            pg.evaluate("([m, k]) => window.__jlToast(m, k)", [msg, kind])
            pg.clock.run_for(16)  # the message lands on the next animation frame
        def aim(x_frac=0.5, y_frac=0.5):
            box = pg.locator("#toast").bounding_box()
            return box["x"] + box["width"] * x_frac, box["y"] + box["height"] * y_frac
        def leave():
            pg.mouse.move(0, 0)

        show("Saved.")  # a plain toast keeps its 2.2 s
        pg.clock.run_for(2000); self.assertTrue(on(), "a plain toast left before 2.2 s")
        pg.clock.run_for(500); self.assertFalse(on(), "a plain toast outlived 2.2 s")

        show("Undo me", "button")
        pg.clock.run_for(5000); self.assertTrue(on(), "a button toast left before 6 s")
        pg.clock.run_for(1500); self.assertFalse(on(), "a button toast outlived 6 s")

        show("Job deleted.", "delete")
        pg.clock.run_for(7000); self.assertTrue(on(), "a delete toast left before 8 s")
        pg.clock.run_for(1500); self.assertFalse(on(), "a delete toast outlived 8 s")

        show("Undo me", "button")
        pg.clock.run_for(2000)
        pg.mouse.move(*aim())  # hover pauses the timer with about 4 s left
        pg.clock.run_for(10000); self.assertTrue(on(), "hover did not pause the timer")
        leave()
        pg.clock.run_for(3000); self.assertTrue(on(), "the timer did not resume after the pointer left")
        pg.clock.run_for(2000); self.assertFalse(on(), "the resumed timer ran past its time left")

        show("Undo me", "button")
        pg.clock.run_for(1000)
        pg.mouse.move(*aim())
        pg.mouse.down()  # pointerdown holds it while the pointer stays on the toast
        pg.clock.run_for(10000); self.assertTrue(on(), "pointerdown did not pause the timer")
        pg.mouse.up()
        leave()
        pg.clock.run_for(4000); self.assertTrue(on(), "the timer did not resume after the press ended")
        pg.clock.run_for(2000); self.assertFalse(on(), "the press-resumed timer ran past its time left")

        show("Undo me", "button")
        pg.evaluate("() => { const el = document.getElementById('toast'); el.tabIndex = -1; el.focus(); }")
        pg.clock.run_for(10000); self.assertTrue(on(), "focus did not pause the timer")
        pg.evaluate("() => document.getElementById('toast').blur()")
        pg.clock.run_for(5000); self.assertTrue(on(), "the timer did not resume after focus left")
        pg.clock.run_for(1500); self.assertFalse(on(), "the focus-resumed timer ran past its time left")
        self.assertEqual(self.errors, [])
        ctx.close()

    @unittest.skipUnless(SHOTS, "set JL_SHOTS=dir to save screenshots")
    def test_screenshots(self):
        from jobledger.__main__ import load_demo
        load_demo(self.s.app.state.tracker)
        for name, w, h, sch in (("desktop-light", 1280, 900, "light"), ("desktop-dark", 1280, 900, "dark"), ("phone-dark", 390, 844, "dark"), ("phone-375-light", 375, 812, "light"), ("phone-375-dark", 375, 812, "dark")):
            pg = self.page(w, h, sch)
            pg.screenshot(path=f"{SHOTS}/{name}-board.png")
            pg.click("[data-open='1']"); pg.wait_for_selector(".hero")
            pg.screenshot(path=f"{SHOTS}/{name}-job.png", full_page=True)
            pg.click("[data-view=pulse]")
            pg.screenshot(path=f"{SHOTS}/{name}-pulse.png", full_page=True)


if __name__ == "__main__":
    unittest.main()
