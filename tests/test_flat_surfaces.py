"""Issue #87: JobLedger follows the portfolio flat rule — flat colour tokens, no glass or blur.

Issue #136: the phone small-text floor (DESIGN §2 / SPEC U-3, Req. 12) is enforced here too.

These tests read src/style.css directly, so they run without Playwright or a built bundle.
"""
import re
import unittest
from pathlib import Path

CSS_PATH = Path(__file__).resolve().parent.parent / "src" / "style.css"

# Custom properties a rule may read that the markup sets on the element itself
# (src/util.ts writes the tile's two colours, src/app.ts the per-stage --c): they are
# not part of the stylesheet's token block.
LOCAL_TOKENS = {"--c", "--tile-bg", "--tile-fg"}
# Typeface tokens are theme-independent, so they are declared once on :root only.
FONT_TOKENS = {"--display", "--body", "--mono"}

# Text has to clear 4.5:1; every one of these pairs is a real foreground/background
# combination the app paints (mute hints on the page, accent links on panels, ...).
TEXT_PAIRS = [
    ("--ink", "--bg"), ("--ink", "--panel"), ("--ink", "--panel-2"), ("--ink", "--accent-soft"),
    ("--mute", "--bg"), ("--mute", "--panel"), ("--mute", "--panel-2"), ("--mute", "--accent-soft"),
    ("--accent", "--bg"), ("--accent", "--panel"), ("--accent", "--panel-2"), ("--accent", "--accent-soft"),
    ("--accent-ink", "--accent"), ("--bg", "--ink"),
    ("--good", "--good-soft"), ("--warn", "--warn-soft"), ("--bad", "--bad-soft"),
]
# Component boundaries (borders, progress tracks, stage dots) have to clear 3:1.
UI_PAIRS = [
    ("--line", "--bg"), ("--line", "--panel"), ("--line", "--panel-2"),
    ("--st0", "--panel"), ("--st1", "--panel"), ("--st2", "--panel"), ("--st3", "--panel"), ("--st4", "--panel"),
    ("--st0", "--panel-2"), ("--st1", "--panel-2"), ("--st2", "--panel-2"), ("--st3", "--panel-2"), ("--st4", "--panel-2"),
]

# Issue #136: the phone small-text floor. Each entry is (what the text is, the selectors an
# element carrying that text can match, the floor in px). The selectors are listed together
# because one element can carry several (the timeline's tag is `class="mono mute kind"`).
PHONE_TEXT = [
    ("stage strip label", [".strip span"], 12),
    ("stage track label", [".step"], 12),
    ("mono label", [".mono"], 12),
    ("timeline kind tag", [".mono", ".tl .kind"], 12),
    ("week strip label", [".wk small"], 12),
    ("hint", [".hint"], 13),
    ("hint that is also a label (Free tier counter)", [".hint", ".mono"], 13),
]
PHONE_MEDIA = "max-width:560px"
FONT_SIZE = re.compile(r"font-size\s*:\s*([\d.]+)px")

DECL = re.compile(r"(--[\w-]+)\s*:\s*([^;]+);")


def block(css, selector_re):
    """The declarations of the first block matching selector_re (group 1 is the block body)."""
    m = re.search(selector_re, css)
    if not m:
        raise AssertionError("src/style.css has no block matching %s" % selector_re)
    return dict((k, v.strip()) for k, v in DECL.findall(m.group(1)))


def luminance(hexcolor):
    h = hexcolor.lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        raise AssertionError("%r is not the 6-digit hex this test can measure" % hexcolor)

    def channel(i):
        c = int(h[i:i + 2], 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = channel(0), channel(2), channel(4)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def selector_weight(sel):
    """(ids, classes/attributes/pseudo-classes, elements) — enough of the cascade to rank these rules."""
    ids = len(re.findall(r"#[\w-]+", sel))
    classes = len(re.findall(r"\.[\w-]+|\[[^\]]*\]|:(?!:)[\w-]+", sel))
    elements = len(re.findall(r"(?:^|[\s>+~])([a-zA-Z][\w-]*)", sel))
    return (ids, classes, elements)


def flatten(css):
    """(applies_at_phone, selector, body) for every flat rule, in document order.

    Rules inside an @media block other than the phone one (dark theme, reduced motion, forced
    colours) are left out: none of them is in effect on a plain phone render.
    """
    out, stack, buf = [], [], []
    for tok in re.findall(r"[{}]|[^{}]+", css):
        if tok == "{":
            stack.append("".join(buf).strip())
            buf = []
        elif tok == "}":
            prelude = stack.pop() if stack else ""
            body = "".join(buf).strip()
            buf = []
            if prelude and not prelude.startswith("@"):
                media = [re.sub(r"\s+", "", p) for p in stack]
                if all(PHONE_MEDIA in m for m in media):
                    out.append((bool(media), prelude, body))
        else:
            buf.append(tok)
    return out


def phone_font_px(rules, selectors):
    """The font-size an element carrying `selectors` computes at a phone width.

    A base rule applies at phone widths too, so both are candidates; the winner is the most
    specific matching declaration, and among equals the one written last — the real cascade.
    """
    best = None
    for order, (_phone, prelude, body) in enumerate(rules):
        for sel in (s.strip() for s in prelude.split(",")):
            if sel not in selectors:
                continue
            m = FONT_SIZE.search(body)
            if not m:
                continue
            cand = (selector_weight(sel), order, float(m.group(1)))
            if best is None or cand[:2] >= best[:2]:
                best = cand
    return None if best is None else best[2]


class FlatSurfaces(unittest.TestCase):
    def css(self):
        return CSS_PATH.read_text()

    def themes(self):
        """(name, tokens) for light and dark; the two dark blocks must agree."""
        css = self.css()
        light = block(css, r"(?m)^:root\s*\{([^}]*)\}")
        by_attr = block(css, r':root\[data-theme="dark"\]\s*\{([^}]*)\}')  # the in-app theme picker
        by_media = block(css, r':root:not\(\[data-theme="light"\]\)\s*\{([^}]*)\}')  # the OS setting
        self.assertEqual(by_attr, by_media, "the dark tokens are written twice; keep the two blocks identical")
        return [("light", light), ("dark", by_attr)]

    def contrast(self, tokens, fg, bg):
        a, b = luminance(tokens[fg]), luminance(tokens[bg])
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)

    def test_no_glass_or_blur_comes_back(self):
        # The portfolio rule: flat colour surfaces only. Glass and blur belong to Hero Widgets
        # and Dockside, not here, so the first sign of them coming back fails the build.
        css = self.css().lower()
        for banned in ("backdrop-filter", "blur(", "linear-gradient", "radial-gradient", "--glass"):
            self.assertNotIn(banned, css, "%s is part of the glass design; JobLedger uses flat surfaces" % banned)

    def test_every_theme_defines_the_same_colour_tokens(self):
        themes = self.themes()
        light, dark = themes[0][1], themes[1][1]
        self.assertEqual(set(light) - FONT_TOKENS, set(dark), "light and dark must define the same colour tokens")
        for name in ("--bg", "--panel", "--panel-2", "--ink", "--mute", "--line"):
            self.assertIn(name, light, name)
            self.assertIn(name, dark, name)

    def test_no_rule_reads_an_undefined_token(self):
        # The tokens are defined once at the top of the file and nowhere else, so a rule that
        # still reaches for a removed token (--glass-2, say) reads as an invalid value silently.
        defined = set(self.themes()[0][1]) | LOCAL_TOKENS
        used = set(re.findall(r"var\(\s*(--[\w-]+)", self.css()))
        self.assertEqual(used - defined, set(), "a rule reads a token no theme defines")

    def test_text_contrast_is_at_least_4_5(self):
        for theme, tokens in self.themes():
            for fg, bg in TEXT_PAIRS:
                self.assertGreaterEqual(self.contrast(tokens, fg, bg), 4.5, "%s on %s (%s theme)" % (fg, bg, theme))

    def test_component_contrast_is_at_least_3(self):
        for theme, tokens in self.themes():
            for fg, bg in UI_PAIRS:
                self.assertGreaterEqual(self.contrast(tokens, fg, bg), 3.0, "%s on %s (%s theme)" % (fg, bg, theme))


class PhoneTextFloor(unittest.TestCase):
    def rules(self):
        return flatten(re.sub(r"/\*.*?\*/", "", CSS_PATH.read_text(), flags=re.S))

    def test_phone_labels_and_hints_clear_the_floor(self):
        # Issue #136: at 560px and below no label computes under 12px and no hint under 13px.
        # Resolving the cascade (not grepping for a media block) is the point: a floor rule
        # written above a later base rule loses, which is exactly how this gap survived.
        rules = self.rules()
        for what, selectors, floor in PHONE_TEXT:
            px = phone_font_px(rules, set(selectors))
            self.assertIsNotNone(px, "%s: no font-size rule matches %s" % (what, selectors))
            self.assertGreaterEqual(px, floor, "%s renders at %gpx on a phone; the floor is %dpx" % (what, px, floor))

    def test_the_floor_check_resolves_the_cascade_not_the_source_order(self):
        # The #136 failure shape: a phone rule written ABOVE a later base rule loses on order
        # (equal specificity), so the label stays at its desktop size on the phone.
        broken = ("@media (max-width: 560px) { .wk small { font-size: 12px; } }\n"
                  ".wk small { font-size: 10.5px; }")
        self.assertEqual(phone_font_px(flatten(broken), {".wk small"}), 10.5)
        # the same rule written last (as the stylesheet now does) wins
        fixed = (".wk small { font-size: 10.5px; }\n"
                 "@media (max-width: 560px) { .wk small { font-size: 12px; } }")
        self.assertEqual(phone_font_px(flatten(fixed), {".wk small"}), 12.0)
        # a more specific base rule still wins: this is a cascade, not a search for 12px
        stronger = ("@media (max-width: 560px) { .mono { font-size: 12px; } }\n"
                    ".card .mono { font-size: 11px; }")
        self.assertEqual(phone_font_px(flatten(stronger), {".mono"}), 12.0)
        self.assertEqual(phone_font_px(flatten(stronger), {".mono", ".card .mono"}), 11.0)
        # and a rule inside an unrelated @media block is not in effect on a plain phone
        elsewhere = (".mono { font-size: 11.5px; }\n"
                     "@media (prefers-contrast: more) { .mono { font-size: 9px; } }")
        self.assertEqual(phone_font_px(flatten(elsewhere), {".mono"}), 11.5)


if __name__ == "__main__":
    unittest.main()
