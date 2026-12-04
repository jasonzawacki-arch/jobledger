"""Issue #76: the board toolbar reflows on a phone instead of clipping.

Static layout contract for src/style.css plus the render shape those rules act on in
src/app.ts. Written in the same no-browser spirit as tests/test_flat_surfaces.py: the
phone-width rules are read straight from the stylesheet, so this runs under
`python -m unittest` without Playwright or a built bundle.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS_PATH = ROOT / "src" / "style.css"
APP_PATH = ROOT / "src" / "app.ts"

# The two phone widths the item names; 360px is the narrowest supported screen.
PHONE_WIDTHS = (360, 390)


def media_blocks(css):
    """(max_width_px, body) for every `@media (max-width: Npx)` block, brace-matched."""
    blocks = []
    for m in re.finditer(r"@media\s*\(max-width:\s*(\d+)px\)\s*\{", css):
        depth, i = 1, m.end()
        while i < len(css) and depth:
            if css[i] == "{":
                depth += 1
            elif css[i] == "}":
                depth -= 1
            i += 1
        blocks.append((int(m.group(1)), css[m.end():i - 1]))
    return blocks


def decls(block, selector):
    """Declarations of the first rule whose selector matches exactly, or None."""
    m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", block)
    if not m:
        return None
    out = {}
    for part in m.group(1).split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip()] = v.strip()
    return out


class PhoneToolbar(unittest.TestCase):
    def setUp(self):
        self.css = CSS_PATH.read_text()
        self.app = APP_PATH.read_text()
        self.blocks = media_blocks(self.css)
        # The rules that apply at 560px and narrower all cover the 360/390 phone widths.
        self.phone = "\n".join(body for width, body in self.blocks if width >= min(PHONE_WIDTHS))

    def test_a_breakpoint_covers_the_named_phone_widths(self):
        for w in PHONE_WIDTHS:
            self.assertTrue(any(width >= w for width, _ in self.blocks),
                            "no max-width media block reaches %dpx, so the toolbar cannot reflow there" % w)

    def test_toolbar_wraps_at_phone_width(self):
        # Base .toolbar is nowrap; the phone rule must turn wrapping back on or the
        # search field is squeezed and the children overflow horizontally.
        d = decls(self.phone, ".toolbar")
        self.assertIsNotNone(d, "src/style.css has no phone-width .toolbar rule")
        self.assertEqual(d.get("flex-wrap"), "wrap",
                         "at 360px .toolbar must wrap so nothing overflows the row")

    def test_search_takes_its_own_full_row(self):
        d = decls(self.phone, ".toolbar .search")
        self.assertIsNotNone(d, "the phone toolbar does not give the search its own row")
        self.assertEqual(d.get("flex"), "1 1 100%")
        self.assertEqual(d.get("max-width"), "none")

    def test_add_button_is_full_width_on_a_48px_target(self):
        d = decls(self.phone, ".toolbar .btn.pri")
        self.assertIsNotNone(d, "the phone toolbar does not size the Add job button")
        self.assertEqual(d.get("flex"), "1 1 100%")
        self.assertEqual(d.get("min-height"), "48px",
                         "the Add job target must clear the 48dp phone floor")

    def test_phone_form_fields_have_a_48px_floor_without_resizing_textareas(self):
        required = (
            'input[type="text"]', 'input[type="date"]', 'input[type="datetime-local"]',
            'input[type="url"]', 'input[type="email"]', 'input[type="search"]', 'select',
        )
        rules = {}
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", self.phone):
            for item in selector.split(","):
                rules.setdefault(item.strip(), []).append(body)

        missing = [selector for selector in required if selector not in rules]
        self.assertFalse(missing, "phone form controls missing explicit selectors: %s" % missing)
        for selector in required:
            declarations = {}
            for body in rules[selector]:
                for part in body.split(";"):
                    if ":" in part:
                        key, value = part.split(":", 1)
                        declarations[key.strip()] = value.strip()
            self.assertEqual(declarations.get("min-height"), "48px",
                             "%s must have a 48px phone floor" % selector)
        textarea_rules = rules.get("textarea", [])
        self.assertFalse(any(re.search(r"(?:^|;)\s*min-height\s*:", body)
                             for body in textarea_rules),
                             "phone rules must leave textarea row height unchanged")

    def test_phone_text_controls_keep_sixteen_pixel_font_to_prevent_zoom(self):
        base = decls(self.css, "input, select, textarea")
        self.assertIsNotNone(base)
        self.assertEqual(base.get("font"), "inherit",
                         "form controls must inherit the 16px body font on phones")

    def test_free_tier_hint_sits_on_its_own_line(self):
        d = decls(self.phone, ".toolbar .hint")
        self.assertIsNotNone(d, "the Play build's Free tier counter has no phone rule")
        self.assertEqual(d.get("flex"), "1 1 100%")

    def test_app_renders_the_three_controls_in_the_toolbar_row(self):
        # The search, Add job, and the Play build's Free tier counter all live in one row;
        # the counter carries .hint so the phone rule above puts it on its own line.
        self.assertIn(
            '<div class="row toolbar">${search}<button class="btn pri" data-add>Add job</button>${proHint}</div>',
            self.app,
            "the board toolbar must render search, Add job, and the pro hint in one row",
        )
        self.assertIn('class="hint mono pro-hint"', self.app, "the Free tier counter must carry .hint")
        self.assertIn("Free tier:", self.app)

    def test_how_to_hint_is_gated_on_the_seen_flag(self):
        # Hidden once a card has been opened or moved, with the flag read through try/catch.
        self.assertIn("const howTo = hintSeen() ? '' :", self.app)
        self.assertIn("try { return localStorage.getItem(HINT_KEY) === '1'; } catch { return false; }", self.app)
        self.assertIn("try { localStorage.setItem(HINT_KEY, '1'); } catch { /* ignore */ }", self.app)

    def test_opening_and_moving_a_card_mark_the_hint_seen(self):
        self.assertIn("else if (d.open) { markHintSeen(); await open(Number(d.open)); return; }", self.app)
        self.assertIn("async function moveTo(id: number, stage: number): Promise<void> {\n  markHintSeen();", self.app)


if __name__ == "__main__":
    unittest.main()
