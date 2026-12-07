"""Issue #87: JobLedger follows the portfolio flat rule — flat colour tokens, no glass or blur.

These tests read src/style.css directly, so they run without Playwright or a built bundle.
Issue #112: the toast live region is checked the same way, against src/app.ts and the page template.
Issue #304: the rule is measured at the token level too — every colour token is an opaque hex, and
only the token block may write a colour literal, so nothing on screen can be see-through.
"""
import re
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
CSS_PATH = SRC / "style.css"
APP_PATH = SRC / "app.ts"
TEMPLATE_PATH = SRC / "index.template.html"

# Custom properties a rule may read that the markup sets on the element itself
# (src/util.ts writes the tile's two colours, src/app.ts the per-stage --c): they are
# not part of the stylesheet's token block.
LOCAL_TOKENS = {"--c", "--tile-bg", "--tile-fg"}
# Typeface tokens are theme-independent, so they are declared once on :root only.
FONT_TOKENS = {"--display", "--body", "--mono"}
# Issue #304: a token that is not a surface colour. A shadow is deliberately see-through, so it is
# the one value in the token block that is allowed to carry alpha.
SEE_THROUGH_TOKENS = {"--shadow"}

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
# Issue #304: a declaration's property and value, for the rule below the token block. The
# lookbehind keeps a token declaration from being read as a plain one ("--bg" would otherwise
# also match as a property "bg").
ANY_DECL = re.compile(r"(?<![\w-])([a-z][a-z-]*)\s*:\s*([^;{}]+)")
# What only the token block may write out: a hex colour or an rgb()/rgba() function.
COLOUR_LITERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
COMMENT = re.compile(r"/\*.*?\*/", re.S)
# Issue #304: the token blocks themselves — the light ":root", the in-app ":root[data-theme=dark]"
# and the OS-setting ":root:not([data-theme=light])" — taken out before the literal check, so the
# colours they declare are not counted against it.
TOKEN_BLOCK = re.compile(r"(?m)^\s*:root[^{]*\{[^}]*\}")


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


def toast_body(src):
    """The body of app.ts's toast(), from its opening brace to the column-0 closing brace."""
    m = re.search(r"function toast\(msg: string\): void \{(.*?)\n\}\n", src, re.S)
    if not m:
        raise AssertionError("src/app.ts has no toast(msg: string): void function")
    return m.group(1)


def media_blocks(css):
    """(condition, body) for every top-level @media block; the body keeps its balanced braces."""
    for m in re.finditer(r"@media([^{]*)\{", css):
        depth, i, start = 1, m.end(), m.end()
        while i < len(css) and depth:
            c = css[i]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        yield m.group(1).strip(), css[start:i]


def declarations(text):
    """A block body's plain declarations as {property: value}, via ANY_DECL (tokens included)."""
    return dict((k, v.strip()) for k, v in ANY_DECL.findall(text))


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

    def test_colour_tokens_are_fully_opaque(self):
        # Issue #304: every surface is painted from an opaque token, so the system's
        # reduced-transparency setting has nothing to drop and the screenshot taken under it is
        # the ordinary one. That only holds while each colour token is a plain 6-digit hex: an
        # rgba() panel or a hex carrying alpha would be a see-through layer no media query reaches.
        for theme, tokens in self.themes():
            for name in sorted(tokens):
                if name in FONT_TOKENS or name in SEE_THROUGH_TOKENS:
                    continue
                self.assertRegex(tokens[name], r"^#[0-9a-fA-F]{6}$",
                                 "%s in the %s theme is not an opaque colour" % (name, theme))

    def test_no_rule_writes_a_colour_of_its_own(self):
        # Issue #304: the token block is the only place a colour literal may live, which is what
        # lets the light/dark pair and the contrast numbers cover everything on screen. The Drive
        # sync pill painted #fff and an rgba() shadow of its own until this item moved it onto
        # --accent-ink and --shadow. Comments come out first (their prose can look like a
        # declaration) and then the token blocks, whose literals are the point of the rule.
        css = TOKEN_BLOCK.sub("", COMMENT.sub("", self.css()))
        for prop, value in ANY_DECL.findall(css):
            self.assertIsNone(COLOUR_LITERAL.search(value),
                              "%s: %s carries a colour literal instead of a token" % (prop, value.strip()))


class ToastAnnouncements(unittest.TestCase):
    """Issue #112: a role=status region is read out only when its content changes, so the second of
    two identical toasts ('Saved.' twice) went unannounced. toast() now empties the region and sets
    the text on the next animation frame, which makes every call a change; the browser suite drives
    the real UI (tests/test_ui.py), and these source checks keep the shape from drifting back."""

    def body(self):
        return toast_body(APP_PATH.read_text())

    def test_the_region_is_cleared_before_the_animation_frame(self):
        body = self.body()
        clear = body.find("toastEl.textContent = ''")
        self.assertGreaterEqual(clear, 0, "toast() no longer clears the live region")
        frame = body.find("requestAnimationFrame")
        self.assertGreaterEqual(frame, 0, "toast() no longer defers the text to an animation frame")
        self.assertLess(clear, frame, "the region has to be cleared before the next frame sets the text")

    def test_the_text_is_set_inside_the_animation_frame(self):
        body = self.body()
        frame = body.find("requestAnimationFrame")
        set_text = body.find("toastEl.textContent = msg")
        self.assertGreaterEqual(set_text, 0, "toast() no longer sets the message text")
        self.assertGreater(set_text, frame, "the message has to be set in the frame callback, not straight away")

    def test_the_region_is_shown_only_once_its_text_is_set(self):
        # Review of #133: adding .on before the frame showed an empty, padded toast box for a frame.
        body = self.body()
        frame = body.find("requestAnimationFrame")
        self.assertGreaterEqual(frame, 0, "toast() no longer defers the text to an animation frame")
        self.assertNotIn("classList.add('on')", body[:frame], "the toast is shown before its text is set")
        self.assertIn("classList.remove('on')", body[:frame], "a visible region has to be hidden before it is cleared")
        self.assertGreater(body.find("classList.add('on')"), frame, "the region is shown in the frame, with its text")

    def test_a_new_call_replaces_the_pending_frame_and_the_timer(self):
        body = self.body()
        self.assertIn("clearTimeout(toastTimer)", body, "the dismiss timer has to be reset per call")
        self.assertIn("cancelAnimationFrame(toastFrame)", body, "a pending frame from an earlier call has to be cancelled")
        arm = body.find("toastTimer = window.setTimeout")
        self.assertGreater(arm, body.find("requestAnimationFrame"),
                           "the dismiss timer is armed with the message, inside the frame callback")

    def test_the_live_region_is_a_polite_atomic_status(self):
        tags = re.findall(r"<div[^>]*id=\"toast\"[^>]*>", TEMPLATE_PATH.read_text())
        self.assertEqual(len(tags), 1, "src/index.template.html needs exactly one #toast region")
        tag = tags[0]
        self.assertIn('role="status"', tag)
        self.assertIn('aria-live="polite"', tag)
        self.assertIn('aria-atomic="true"', tag, "a partial re-read would drop the start of the message")


class BoardReflowAtTabletWidths(unittest.TestCase):
    """Issue #471 (DESIGN W4 / SPEC U-2): between the phone board (560px and below, one stage at a
    time) and the full desktop row (901px and up, five columns), a Fold unfolded or a small tablet
    wraps two or three full columns onto a second row instead of scrolling sideways. These read the
    stylesheet directly, so they run without a browser."""

    def css(self):
        return CSS_PATH.read_text()

    def tablet_block(self):
        """The body of the 561px-to-900px media block, or a failure if the file has none."""
        for condition, body in media_blocks(self.css()):
            lo = re.search(r"min-width:\s*(\d+)\s*px", condition)
            hi = re.search(r"max-width:\s*(\d+)\s*px", condition)
            if lo and hi and int(lo.group(1)) == 561 and int(hi.group(1)) == 900:
                return body
        self.fail("src/style.css has no @media (min-width: 561px) and (max-width: 900px) block")

    def board_rule(self, body):
        m = re.search(r"\.board\s*\{([^}]*)\}", body)
        if not m:
            self.fail("the 561-900px block sets nothing on .board")
        return declarations(m.group(1))

    def test_the_query_covers_561_to_900(self):
        # Exact bounds: 901px and up falls outside the query, so the desktop five-column row is untouched.
        self.tablet_block()

    def test_the_board_wraps_instead_of_scrolling_sideways(self):
        rule = self.board_rule(self.tablet_block())
        self.assertEqual(rule.get("grid-template-columns"), "repeat(auto-fit, minmax(260px, 1fr))",
                         ".board should lay two or three full columns per row at 561-900px")
        overflow = rule.get("overflow-x") or rule.get("overflow") or "visible"
        self.assertNotIn(overflow.split()[0], ("auto", "scroll", "hidden"),
                         ".board must not set horizontal overflow at 561-900px")

    def test_the_stage_strip_tiles_stay_a_44px_target(self):
        m = re.search(r"\.strip div\s*\{([^}]*)\}", self.tablet_block())
        self.assertIsNotNone(m, "the stage strip tiles must stay a 44px target at 561-900px")
        rule = declarations(m.group(1))
        self.assertRegex(rule.get("min-height", ""), r"^\d+px$")
        self.assertGreaterEqual(int(rule["min-height"][:-2]), 44)


if __name__ == "__main__":
    unittest.main()
