"""Issue #87: JobLedger follows the portfolio flat rule — flat colour tokens, no glass or blur.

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

DECL = re.compile(r"(--[\w-]+)\s*:\s*([^;]+);")
# Literal px sizes only: the sheet declares no em/rem text, so this scan is complete.
FONT_SIZE = re.compile(r"font-size\s*:\s*([\d.]+)px")
# DESIGN.md's label floor: no text in the UI may render smaller than 12px at any width.
MIN_LABEL_PX = 12.0


def luminance(hexcolor):
    h = hexcolor.lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", h):
        raise AssertionError("%r is not the 6-digit hex this test can measure" % hexcolor)

    def channel(i):
        c = int(h[i:i + 2], 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = channel(0), channel(2), channel(4)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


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

    def test_no_label_is_below_the_12px_floor(self):
        # Issue #74 / DESIGN.md: labels have a 12px floor, and a phone-width override does not
        # relax it, so the scan covers every block in the sheet, media queries included.
        small = [m.group(0) for m in FONT_SIZE.finditer(self.css()) if float(m.group(1)) < MIN_LABEL_PX]
        self.assertEqual(small, [], "text below the 12px label floor: %s" % ", ".join(small))


if __name__ == "__main__":
    unittest.main()
