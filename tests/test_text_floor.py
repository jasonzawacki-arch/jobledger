"""Issue #1200: the phone text floor — labels at least 12px, hints at least 13px (DESIGN.md section 2, SPEC U-3).

The static half reads src/style.css and fails on any px font-size under 12, naming the rule that
broke it. The browser half checks the Pulse weekly chart and the job timeline at 360px in light and
dark: their labels are at least 12px, neither chart's labels overlap or truncate, and (with
JL_SHOTS set) it saves the screenshots the PR carries.
"""
import os
import re
import unittest
from pathlib import Path

from tests._browser import browser_required, sync_playwright
from tests.test_api import Server

ROOT = Path(__file__).resolve().parents[1]
CSS_PATH = ROOT / "src" / "style.css"
DIST = ROOT / "dist" / "index.html"
SHOTS = os.environ.get("JL_SHOTS")

FLOOR_PX = 12
# Selectors allowed below the floor: icon glyphs only. Empty today — no icon glyph sets a font-size.
ICON_GLYPH_ALLOW = set()

COMMENT = re.compile(r"/\*.*?\*/", re.S)
# Innermost rule blocks: a selector, then a body with no braces. A @media wrapper is never the
# innermost block, so the rules inside it are the ones read, with their own selectors.
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
FONT_SIZE_PX = re.compile(r"(?<![\w-])font-size\s*:\s*(\d+(?:\.\d+)?)px")
FONT_SHORTHAND_PX = re.compile(r"(?<![\w-])font\s*:\s*[^;]*?(\d+(?:\.\d+)?)px")


def small_font_sizes(css, floor=FLOOR_PX, allow=ICON_GLYPH_ALLOW):
    """(selector, px) for every rule whose font-size is under `floor`, in source order."""
    found = []
    for selector, body in RULE.findall(COMMENT.sub("", css)):
        name = " ".join(selector.split())
        if name in allow:
            continue
        for pattern in (FONT_SIZE_PX, FONT_SHORTHAND_PX):
            for px in pattern.findall(body):
                if float(px) < floor:
                    found.append((name, float(px)))
    return found


def failure_message(found):
    return "; ".join(
        "src/style.css rule %r sets font-size %gpx, below the %dpx label floor (DESIGN.md section 2, SPEC U-3)"
        % (name, px, FLOOR_PX)
        for name, px in found
    )


class SmallTextFloorCSS(unittest.TestCase):
    def test_no_px_font_size_under_the_floor(self):
        found = small_font_sizes(CSS_PATH.read_text(encoding="utf-8"))
        self.assertEqual(found, [], failure_message(found))

    def test_the_check_names_the_rule_that_broke_it(self):
        # The check itself is tested: a sub-floor rule is caught and named, inside a media block,
        # an allow-listed icon glyph is not, and a shorthand is read as a font size.
        css = """
        .ok { font-size: 12px; }
        @media (max-width: 560px) { .bad-label { font-size: 10.5px; } }
        /* .commented { font-size: 9px; } */
        .glyph { font-size: 9px; }
        .short { font: 600 11px/1.2 sans-serif; }
        """
        self.assertEqual(small_font_sizes(css), [(".bad-label", 10.5), (".glyph", 9.0), (".short", 11.0)])
        self.assertEqual(small_font_sizes(css, allow={".glyph"}), [(".bad-label", 10.5), (".short", 11.0)])
        message = failure_message(small_font_sizes(css))
        self.assertIn("'.bad-label'", message)
        self.assertIn("10.5px", message)


def _measure_js():
    """Font size, box and overlap facts for the chart labels and timeline kinds the PR names."""
    return """() => {
      const px = (el) => parseFloat(getComputedStyle(el).fontSize);
      const weekly = [...document.querySelectorAll('.wk small')].map((el) => ({
        text: el.textContent, size: px(el), fits: el.scrollWidth <= el.clientWidth,
        box: el.getBoundingClientRect().toJSON(),
      }));
      let overlap = false;
      for (let i = 1; i < weekly.length; i++) {
        if (weekly[i].box.left < weekly[i - 1].box.right) overlap = true;
      }
      const kinds = [...document.querySelectorAll('.tl .kind')].map((el) => ({ text: el.textContent, size: px(el) }));
      const mono = [...document.querySelectorAll('.tl .mono')].map((el) => px(el));
      return { weekly, overlap, kinds, mono };
    }"""


@browser_required(DIST)
class SmallTextFloorBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.s = Server()
        self.errors = []

    def tearDown(self):
        self.s.stop()

    def page(self, w, h, scheme):
        ctx = self.browser.new_context(viewport={"width": w, "height": h}, color_scheme=scheme)
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.s.base + "/")
        pg.wait_for_selector(".board")
        return pg, ctx

    def seed_week_and_note(self):
        # Two weeks of Applied events, so the Pulse chart has bars and labels, and a job with a
        # note so the timeline shows a `.kind` label.
        import datetime as dt
        now = dt.date.today()
        jobs, events = [], []
        for i in range(8):
            day = now - dt.timedelta(days=7 * i)
            stamp = int(dt.datetime.combine(day, dt.time(12), dt.timezone.utc).timestamp())
            jobs.append({"id": i + 1, "company": "Week %d Co" % i, "title": "Analyst", "location": "", "pay": "", "url": "",
                         "posted_on": "", "description": "", "stage": 1, "max_stage": 1, "closed_reason": None,
                         "follow_up_on": None, "stage_changed_at": stamp, "created_at": stamp, "updated_at": stamp, "source": ""})
            events.append({"id": i + 1, "job_id": i + 1, "at": stamp, "kind": "created", "text": "Applied."})
        events.append({"id": 99, "job_id": 1, "at": events[0]["at"], "kind": "note", "text": "Called them"})
        self.s.call("POST", "/api/restore", {"app": "jobledger", "version": 1, "jobs": jobs, "events": events})

    def check_scheme(self, scheme):
        pg, ctx = self.page(360, 740, scheme)
        self.seed_week_and_note()
        pg.click("[data-view=pulse]")
        pg.wait_for_selector(".wk small")
        pulse = pg.evaluate(_measure_js())
        self.assertTrue(pulse["weekly"], "the weekly chart draws labels")
        for label in pulse["weekly"]:
            self.assertGreaterEqual(label["size"], FLOOR_PX, "weekly label %r is under 12px in %s" % (label["text"], scheme))
            self.assertTrue(label["fits"], "weekly label %r is truncated at 360px in %s" % (label["text"], scheme))
        self.assertFalse(pulse["overlap"], "weekly chart labels overlap at 360px in %s" % scheme)
        if SHOTS:
            pg.screenshot(path=f"{SHOTS}/text-floor-pulse-360-{scheme}.png", full_page=True)

        pg.click("[data-view=board]")
        pg.click("[data-open='1']")
        pg.wait_for_selector(".tl .kind")
        job = pg.evaluate(_measure_js())
        self.assertTrue(job["kinds"], "the timeline shows a note kind label")
        for kind in job["kinds"]:
            self.assertGreaterEqual(kind["size"], FLOOR_PX, "timeline kind %r is under 12px in %s" % (kind["text"], scheme))
        for size in job["mono"]:
            self.assertGreaterEqual(size, FLOOR_PX, "timeline mono label is under 12px in %s" % scheme)
        if SHOTS:
            pg.screenshot(path=f"{SHOTS}/text-floor-timeline-360-{scheme}.png", full_page=True)
        self.assertEqual(self.errors, [])
        ctx.close()

    def test_pulse_and_timeline_at_360px_light(self):
        self.check_scheme("light")

    def test_pulse_and_timeline_at_360px_dark(self):
        self.check_scheme("dark")


if __name__ == "__main__":
    unittest.main()
