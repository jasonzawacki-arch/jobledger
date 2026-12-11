"""Issue #75: the keyboard focus ring, high-contrast and forced-colours rules in src/style.css.

Guards the stylesheet half of the item's contract the same way tests/test_flat_surfaces.py guards
the palette: by reading src/style.css and asserting the rules that give every board control a
visible ring are actually there, so deleting one of them is a failing test rather than a silent
regression.
"""

import unittest
from pathlib import Path

CSS = (Path(__file__).resolve().parents[1] / "src" / "style.css").read_text(encoding="utf-8")

# Every control issue #75 names: each must ring under the shared :focus-visible rule.
FOCUS_TARGETS = (
    ".cardbody", ".card", ".step", ".menui", ".movebtn", ".tab", ".strip div",
    ".linkbtn", ".update-dismiss", ".corrupt-dismiss",
)

# Surfaces the two contrast blocks must outline, and the controls that must keep a border.
SURFACES = (".tabs", ".hero", ".panel", ".tile", ".card", ".col")


def _rule(css, selector):
    """Return (selector_list, body) for the first rule starting with `selector`."""
    start = css.find(selector)
    if start == -1:
        raise AssertionError("no rule starts with %r in src/style.css" % selector)
    open_brace = css.index("{", start)
    close_brace = css.index("}", open_brace)
    return css[start:open_brace], css[open_brace + 1:close_brace]


def _media(css, query):
    """Return the body of the `@media (query)` block, with braces matched."""
    start = css.find("@media (%s)" % query)
    if start == -1:
        raise AssertionError("no @media (%s) block in src/style.css" % query)
    open_brace = css.index("{", start)
    depth = 0
    for index in range(open_brace, len(css)):
        char = css[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return css[open_brace + 1:index]
    raise AssertionError("@media (%s) is never closed" % query)


class FocusVisibleTest(unittest.TestCase):
    def test_shared_rule_covers_every_board_control(self):
        selectors, body = _rule(CSS, ".cardbody:focus-visible")
        for target in FOCUS_TARGETS:
            self.assertIn(target + ":focus-visible", selectors,
                          "%s has no :focus-visible ring" % target)
        self.assertIn("outline: 2px solid var(--accent)", body)
        self.assertIn("outline-offset: 2px", body)

    def test_missing_selector_raises_instead_of_passing(self):
        # The assertions above are only worth something if a selector that is *not* in the
        # stylesheet is an error; a vacuous lookup would make every ring test green.
        with self.assertRaises(AssertionError):
            _rule(CSS, ".nosuchcontrol:focus-visible")


class ForcedColorsTest(unittest.TestCase):
    def test_surfaces_get_a_canvastext_border(self):
        body = _media(CSS, "forced-colors: active")
        for target in SURFACES:
            self.assertIn(target, body, "%s loses its outline in forced colours" % target)
        self.assertIn("1px solid CanvasText", body)

    def test_focus_ring_uses_highlight(self):
        body = _media(CSS, "forced-colors: active")
        selectors, rule = _rule(body, ".cardbody:focus-visible")
        for target in FOCUS_TARGETS:
            self.assertIn(target + ":focus-visible", selectors,
                          "%s has no forced-colours ring" % target)
        self.assertIn("outline: 2px solid Highlight", rule)
        self.assertIn("outline-offset: 2px", rule)

    def test_steps_and_pills_keep_a_border(self):
        body = _media(CSS, "forced-colors: active")
        _, rule = _rule(body, ".step, .pill")
        self.assertIn("border: 1px solid CanvasText", rule)

    def test_inputs_paint_on_canvas(self):
        body = _media(CSS, "forced-colors: active")
        _, rule = _rule(body, "input, select, textarea")
        self.assertIn("background: Canvas", rule)
        self.assertIn("color: CanvasText", rule)


class PrefersContrastTest(unittest.TestCase):
    def test_surfaces_and_inputs_go_solid_ink(self):
        body = _media(CSS, "prefers-contrast: more")
        for target in SURFACES:
            self.assertIn(target, body, "%s loses its border at prefers-contrast: more" % target)
        self.assertIn("border: 2px solid var(--ink)", body)
        self.assertIn(".strip div", body)
        self.assertIn(".btn, input, select, textarea", body)

    def test_steps_and_pills_carry_a_border(self):
        body = _media(CSS, "prefers-contrast: more")
        _, rule = _rule(body, ".step, .pill")
        self.assertIn("border: 1px solid", rule)

    def test_focus_ring_is_ink_not_accent(self):
        body = _media(CSS, "prefers-contrast: more")
        selectors, rule = _rule(body, ".cardbody:focus-visible")
        for target in FOCUS_TARGETS:
            self.assertIn(target + ":focus-visible", selectors,
                          "%s has no high-contrast ring" % target)
        self.assertIn("outline: 2px solid var(--ink)", rule)
        self.assertIn("outline-offset: 2px", rule)


if __name__ == "__main__":
    unittest.main()
