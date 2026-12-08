"""Issue #1258: text on the board is measured against the surface it sits on, not only the focus ring.

tests/test_focus_contrast.py covers the focus rings and tests/test_flat_surfaces.py checks a short
list of token pairs. This file takes the text rules a person reads on the board (hints, pills,
buttons, tabs, cards, the Move menu), reads each rule's text colour and background back from
src/style.css, and resolves both against the light and the dark token block. Text under 18px must
clear 4.5:1; a failing pair is named with its selector, both tokens, the theme and the ratio.

TEXT says which surfaces each rule's text can sit on. test_table_matches_the_stylesheet fails when
the stylesheet paints a rule in a colour or on a background the table does not list, so the table
cannot fall behind the CSS without a failing test.
"""

import re
import unittest
from pathlib import Path

from tests.test_flat_surfaces import block, luminance

CSS = (Path(__file__).resolve().parents[1] / "src" / "style.css").read_text(encoding="utf-8")
COMMENT = re.compile(r"/\*.*?\*/", re.S)
# A selector list and its declarations, innermost braces only, so rules inside @media blocks count.
RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
DECLARATION = re.compile(r"([a-z-]+)\s*:\s*([^;]+)")
TOKEN = re.compile(r"var\((--[\w-]+)")
PX = re.compile(r"([\d.]+)px")
RULES = RULE.findall(COMMENT.sub("", CSS))

# The body font-size; a rule that sets none inherits it.
BODY_PX = 15

THEMES = {
    "light": block(CSS, r"(?m)^:root\s*\{([^}]*)\}"),
    "dark": block(CSS, r':root\[data-theme="dark"\]\s*\{([^}]*)\}'),
}

# (selector, the token its text is painted in, the surface tokens that text can sit on).
# A text rule that is not listed here is not checked; the list is the board's readable text, not every rule.
# .movebtn is left out: its glyph is set at 18px, which is outside the under-18px gate.
TEXT = [
    ("body", "--ink", ("--bg", "--panel")),
    (".card", "--ink", ("--panel",)),
    (".hint", "--mute", ("--bg", "--panel")),
    ("label.f", "--mute", ("--panel",)),
    (".src", "--mute", ("--panel", "--panel-2")),
    (".req .why", "--mute", ("--panel",)),
    (".ch small", "--mute", ("--panel",)),
    (".tile small", "--mute", ("--panel",)),
    (".srct th", "--mute", ("--panel",)),
    (".empty", "--mute", ("--panel", "--panel-2")),
    (".fu.past > span", "--mute", ("--panel",)),
    (".col h3", "--ink", ("--panel-2",)),
    (".sug", "--ink", ("--panel-2",)),
    (".sug.accepted", "--ink", ("--good-soft",)),
    (".guard", "--ink", ("--accent-soft",)),
    ("mark", "--ink", ("--accent-soft",)),
    (".back", "--accent", ("--bg",)),
    (".job-link", "--accent", ("--panel",)),
    (".linkbtn", "--accent", ("--panel",)),
    (".err", "--bad", ("--bg", "--panel")),
    (".pill", "--accent", ("--accent-soft",)),
    (".pill.good", "--good", ("--good-soft",)),
    (".pill.warn", "--warn", ("--warn-soft",)),
    (".pill.bad", "--bad", ("--bad-soft",)),
    (".tabcount", "--warn", ("--warn-soft",)),
    (".chip", "--mute", ("--panel-2",)),
    (".btn", "--ink", ("--panel",)),
    (".btn.pri", "--accent-ink", ("--accent",)),
    (".btn.danger", "--bad", ("--panel",)),
    (".cardact", "--mute", ("--panel-2",)),
    (".cardact:hover", "--accent", ("--panel-2",)),
    (".menui", "--ink", ("--panel",)),
    (".menui:hover", "--ink", ("--panel-2",)),
    (".tab", "--mute", ("--panel",)),
    (".tab[aria-selected=\"true\"]", "--bg", ("--ink",)),
    (".strip span", "--mute", ("--panel", "--accent-soft")),
    (".strip div[aria-pressed=\"true\"]", "--ink", ("--accent-soft",)),
    (".step", "--mute", ("--panel",)),
    (".step[aria-pressed=\"true\"]", "--ink", ("--panel",)),
    (".banner", "--bad", ("--bad-soft",)),
    (".update-banner", "--ink", ("--accent-soft",)),
    (".corrupt-banner", "--warn", ("--warn-soft",)),
    (".confirm", "--ink", ("--bad-soft",)),
    (".toast", "--bg", ("--ink",)),
]


def rule_tokens(selector):
    """(colour tokens, background tokens, largest font size) that src/style.css declares for selector.

    A selector counts wherever it sits in a selector list, media blocks included, so a colour that
    changes under a media query is read too. Only var() values are tokens; Highlight, none and
    transparent belong to the forced-colours rules, which test_focus_contrast.py covers.
    """
    colours, backgrounds, sizes, found = set(), set(), [], False
    for selectors, body in RULES:
        if selector not in [part.strip() for part in selectors.split(",")]:
            continue
        found = True
        for prop, value in DECLARATION.findall(body):
            value = value.strip()
            token = TOKEN.match(value)
            px = PX.fullmatch(value)
            if prop == "color" and token:
                colours.add(token.group(1))
            elif prop == "background" and token:
                backgrounds.add(token.group(1))
            elif prop == "font-size" and px:
                sizes.append(float(px.group(1)))
    if not found:
        raise AssertionError("no rule in src/style.css names %r" % selector)
    return colours, backgrounds, max(sizes or [BODY_PX])


def contrast(fg, bg):
    lighter, darker = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def opacity_of(selector):
    """The opacity src/style.css sets on selector, 1.0 when it sets none or the rule is gone (the last declaration wins)."""
    alpha = 1.0
    for selectors, body in RULES:
        if selector not in [part.strip() for part in selectors.split(",")]:
            continue
        for prop, value in DECLARATION.findall(body):
            if prop == "opacity":
                alpha = float(value.strip())
    return alpha


def blend(fg, bg, alpha):
    """The 6-digit hex colour fg reaches the eye as when painted at alpha over bg."""
    mixed = [round(alpha * int(fg[i:i + 2], 16) + (1 - alpha) * int(bg[i:i + 2], 16)) for i in (1, 3, 5)]
    return "#" + "".join("%02x" % channel for channel in mixed)


class TextContrast(unittest.TestCase):
    def test_table_matches_the_stylesheet(self):
        for selector, fg, surfaces in TEXT:
            colours, backgrounds, size = rule_tokens(selector)
            self.assertLessEqual(colours, {fg},
                                 "%s paints its text in %s, not %s" % (selector, sorted(colours), fg))
            self.assertLessEqual(backgrounds, set(surfaces),
                                 "%s sits on %s, which TEXT does not list" % (selector, sorted(backgrounds)))
            self.assertLess(size, 18, "%s is set at %spx, so it is outside the under-18px gate" % (selector, size))

    def test_every_text_pair_clears_4_5_in_both_themes(self):
        failures = []
        for selector, fg, surfaces in TEXT:
            for theme, tokens in THEMES.items():
                for surface in surfaces:
                    ratio = contrast(tokens[fg], tokens[surface])
                    if ratio < 4.5:
                        failures.append("%s: %s on %s is %.2f:1 in the %s theme, needs 4.5:1"
                                        % (selector, fg, surface, ratio, theme))
        self.assertEqual([], failures, "\n".join(failures))

    def test_faded_rows_clear_4_5_in_both_themes(self):
        # Issue #1305: a faded row paints its text through its opacity, so the text is measured as the
        # colour that reaches the eye, blended over the panel the row sits on. .fu.past used to fade to
        # 0.6, which put its small mute text at 2.5:1 light and 3.4:1 dark.
        selector = ".fu.past"
        alpha = opacity_of(selector)
        failures = []
        for theme, tokens in THEMES.items():
            for fg in ("--ink", "--mute"):
                ratio = contrast(blend(tokens[fg], tokens["--panel"], alpha), tokens["--panel"])
                if ratio < 4.5:
                    failures.append("%s: %s at opacity %.2f on --panel is %.2f:1 in the %s theme, needs 4.5:1"
                                    % (selector, fg, alpha, ratio, theme))
        self.assertEqual([], failures, "\n".join(failures))

    def test_a_selector_missing_from_the_stylesheet_raises(self):
        # A lookup that finds nothing must be an error, or every pair above would pass vacuously.
        with self.assertRaises(AssertionError):
            rule_tokens(".nosuchtext")


if __name__ == "__main__":
    unittest.main()
