"""Issue #383: the card tile's initial is the first letter or digit, as one whole code point.

`tile()` in src/util.ts took `company.trim()[0]`. A name starting with an emoji or a rare-script
character split the surrogate pair and the tile showed a broken glyph box, and a leading punctuation
mark became the initial ('(stealth) Labs' showed '('). The initial is now the first letter or digit
of the trimmed name taken with `Array.from` (so it is never half a code point), upper-cased, and '?'
when the name has none. The tile's class and its per-id colours are untouched, so it looks the same.

The cases run against src/util.ts through tools/ts_eval.mjs, the way tests/test_engine_parity.py
drives the phone engine; that half is skipped when Node is not installed. The browser half drives
the built bundle the way tests/test_ui.py does, and is skipped without Playwright or a build."""
import json, os, re, shutil, subprocess, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # the repo root, as in tests/test_ui.py

from tests.test_api import Server  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist" / "index.html"
NODE = shutil.which("node")
from tests._browser import browser_required, sync_playwright

# company -> the one code point the tile shows. The six the item names, then the states on either
# side of them: no name at all, a symbol or punctuation with no letter behind it, a leading digit,
# and an astral *letter* (the initial itself is two UTF-16 code units and must never be cut in half).
CASES = [
    ("Acme", "A"),
    ("élan", "É"),
    ("🚀 Rocketry", "R"),
    ("(stealth) Labs", "S"),
    ("  ", "?"),
    ("日本電気", "日"),
    ("", "?"),
    ("🚀", "?"),
    ("- • —", "?"),
    ("42 Analytics", "4"),
    ("\U00010400cme", "\U00010400"),
]

# The whole span, so the check also pins the class and the colour pair: --tile-bg and --tile-fg
# share the hue HUES[id % 5] picks, and this change must not touch either (group 3 is the initial).
TILE = re.compile(
    r'^<span class="mono-tile" style="--tile-bg:(hsl\((\d+) 70% 92%\));'
    r'--tile-fg:hsl\(\2 55% 30%\)" aria-hidden="true">(.*)</span>$')


def tiles(pairs):
    """tile(company, id) for each (company, id), run from src/util.ts on the real TypeScript."""
    out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/util.ts"), "tile"],
                         input=json.dumps([list(p) for p in pairs]), capture_output=True, text=True, timeout=120, cwd=ROOT)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


@unittest.skipUnless(NODE, "needs node")
class TileInitial(unittest.TestCase):
    def test_the_initial_is_the_first_letter_or_digit_as_one_code_point(self):
        got = tiles([(company, i) for i, (company, _) in enumerate(CASES)])
        for (company, want), html in zip(CASES, got):
            with self.subTest(company=company):
                m = TILE.match(html)
                self.assertIsNotNone(m, html)
                self.assertEqual(m.group(3), want)
                self.assertEqual(len(m.group(3)), 1, "the initial is one code point, never half of one")

    def test_a_name_with_nothing_to_show_falls_back_to_the_question_mark(self):
        for html in tiles([(company, 1) for company in ("", "   ", "\t\n", "🚀", "( ) - •")]):
            self.assertRegex(html, r'aria-hidden="true">\?</span>$', html)

    def test_a_negative_or_fractional_id_still_gets_a_hue_from_the_list(self):
        # Issue #1019: HUES[id % 5] is undefined for -1, -5, 2.5 or -0.5, which read 'hsl(undefined ...)'
        # and dropped the tile colour. Only the hue's membership in the list is pinned here, not which one.
        hues = {222, 168, 28, 285, 340}
        ids = [-1, -5, 2.5, -0.5]
        for id_, html in zip(ids, tiles([("Acme", i) for i in ids])):
            with self.subTest(id=id_):
                self.assertNotIn("undefined", html)
                m = TILE.match(html)
                self.assertIsNotNone(m, html)
                self.assertIn(int(m.group(2)), hues)
                self.assertEqual(m.group(3), "A")

    def test_the_tile_keeps_its_colours_per_job_id(self):
        # Colour is HUES[id % 5] (unchanged by this item); walking past five ids proves the pair still
        # comes from the same single hue, and the initial is the only thing the change picks.
        hues = [222, 168, 28, 285, 340]
        for i, html in enumerate(tiles([("Acme", i) for i in range(10)])):
            with self.subTest(id=i):
                m = TILE.match(html)
                self.assertIsNotNone(m, html)
                self.assertEqual(int(m.group(2)), hues[i % 5])
                self.assertEqual(m.group(3), "A")


@browser_required(DIST)
class TileOnTheBoard(unittest.TestCase):
    """The built bundle, in a browser: a board card and the job view show the same whole initial."""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close(); cls.pw.stop()

    def test_board_card_and_job_view_tiles_show_the_whole_initial(self):
        s = Server()
        ctx = self.browser.new_context(viewport={"width": 1280, "height": 900})
        self.addCleanup(s.stop)
        self.addCleanup(ctx.close)
        pg = ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(s.base + "/")
        pg.wait_for_selector(".board")
        wants = [("(stealth) Labs", "S"), ("🚀 Rocketry", "R"), ("élan", "É"), ("日本電気", "日")]
        for company, want in wants:
            pg.click(".toolbar [data-add]")
            pg.fill("input[name=company]", company)
            pg.fill("input[name=title]", "Analyst")
            pg.click("form[data-form=add] button[type=submit]")
            pg.wait_for_selector(".hero h2")
            self.assertEqual(pg.inner_text(".hero .mono-tile"), want, company)  # the job view's tile
            pg.click("[data-go=board]")
        got = dict(pg.evaluate(
            "() => [...document.querySelectorAll('.board .card')]"
            ".map((c) => [c.querySelector('b').textContent, c.querySelector('.mono-tile').textContent])"))
        self.assertEqual(got, dict(wants))
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
