"""Issue #87: JobLedger follows the portfolio flat rule — flat colour tokens, no glass or blur.

These tests read src/style.css directly, so they run without Playwright or a built bundle.
Issue #112: the toast live region is checked the same way, against src/app.ts and the page template.
Issue #305: the phone text floor for the pulse chart's week labels is measured through a small
cascade model over the same file, so the ordering that decides it is checked without a browser.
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


# ---- Issue #305: just enough cascade to ask "what font-size does this element get here?" ----
# src/style.css is flat: plain rules and single-feature @media blocks, no !important, no nesting
# beyond one level, and no combinator beyond the descendant space. The helpers below model
# exactly that: a rule counts when its media condition holds and its selector matches, the
# highest specificity wins, and the later rule wins a tie — the order the browser uses.
RULE_DECL = re.compile(r"([-\w]+)\s*:\s*([^;]+)")
MEDIA_WIDTH = re.compile(r"\((max|min)-width:\s*(\d+)px\)")
COMPOUND = re.compile(r"([a-z][a-z0-9]*)?((?:\.[\w-]+)*)")
PX = re.compile(r"([\d.]+)px")


def nested_blocks(css):
    """(prelude, body) for every {...} block of a comment-free stylesheet, one level deep."""
    out, prelude, body, depth = [], "", "", 0
    for ch in css:
        if depth == 0:
            if ch == "{":
                depth, body = 1, ""
            else:
                prelude += ch
        elif ch == "{":
            depth += 1
            body += ch
        elif ch == "}":
            depth -= 1
            if depth:
                body += ch
            else:
                out.append((prelude.strip(), body))
                prelude = ""
        else:
            body += ch
    if depth:
        raise AssertionError("src/style.css has an unclosed block")
    return out


def sheet_rules(css):
    """(media condition or None, selector, declarations) for every rule, in source order.

    A rule inside an @media block keeps the condition's text so the caller can decide whether it
    holds at a given width; the sheet nests no deeper than that.
    """
    out = []
    for prelude, body in nested_blocks(re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        if prelude.startswith("@media"):
            for inner, inner_body in nested_blocks(body):
                if inner.startswith("@"):
                    raise AssertionError("src/style.css nests %s inside an @media block" % inner)
                out.append((prelude[len("@media"):].strip(), inner, dict(RULE_DECL.findall(inner_body))))
        elif prelude.startswith("@"):
            raise AssertionError("src/style.css carries an at-rule this test cannot read: %s" % prelude)
        else:
            out.append((None, prelude, dict(RULE_DECL.findall(body))))
    return out


def descendant_parts(selector):
    """The compounds of a descendant selector, or None for a selector this model doesn't read."""
    if re.search(r"[>+~*#\[:(]", selector):
        return None
    return selector.split()


def compound_matches(compound, tag, classes):
    m = COMPOUND.fullmatch(compound)
    if not m:
        return False
    name, found = m.group(1), re.findall(r"\.([\w-]+)", m.group(2))
    if name and name != tag:
        return False
    return set(found) <= classes


def specificity(selector):
    """(ids, classes/attributes/pseudo-classes, elements) of a selector, as CSS counts them."""
    ids = len(re.findall(r"#[\w-]+", selector))
    classes = len(re.findall(r"\.[\w-]+|\[[^\]]*\]|:(?!:)[\w-]+", selector))
    tags = len(re.findall(r"(?:^|[\s>+~])([a-z][a-z0-9]*)", selector))
    return (ids, classes, tags)


def selects(selector, chain):
    """Whether a descendant selector matches an element given as [(tag, classes), ...], outermost first."""
    parts = descendant_parts(selector)
    if not parts:
        return False

    def walk(part, at):
        tag, classes = chain[at]
        if not compound_matches(parts[part], tag, classes):
            return False
        if part == 0:
            return True
        return any(walk(part - 1, above) for above in range(at))

    return walk(len(parts) - 1, len(chain) - 1)


def media_applies(condition, width):
    """Whether a rule's media condition holds at a viewport of this width, in CSS px.

    src/style.css writes single-feature conditions. A width query is measured against the
    viewport; every other feature (prefers-color-scheme, prefers-contrast, forced-colors,
    prefers-reduced-motion) is treated as off, the state these font measurements are taken in.
    """
    if condition is None:
        return True
    m = MEDIA_WIDTH.fullmatch(condition)
    if not m:
        return False
    bound, limit = m.group(1), int(m.group(2))
    return width <= limit if bound == "max" else width >= limit


def computed(css, chain, prop, width):
    """The value the cascade gives prop on that element at that viewport width, or None.

    Only rules whose media condition holds and whose selector matches count; the highest
    specificity wins, and the later rule wins a tie.
    """
    winner, best = None, None
    for condition, selector, declarations in sheet_rules(css):
        if prop not in declarations or not media_applies(condition, width):
            continue
        for part in selector.split(","):
            part = part.strip()
            if not selects(part, chain):
                continue
            rank = specificity(part)
            if best is None or rank >= best:
                winner, best = declarations[prop].strip(), rank
    return winner


def px_length(value):
    """A px length as a float; any other value fails the measurement rather than passing silently."""
    m = PX.fullmatch((value or "").strip())
    if not m:
        raise AssertionError("%r is not a px length" % value)
    return float(m.group(1))


def toast_body(src):
    """The body of app.ts's toast(), from its opening brace to the column-0 closing brace."""
    m = re.search(r"function toast\(msg: string\): void \{(.*?)\n\}\n", src, re.S)
    if not m:
        raise AssertionError("src/app.ts has no toast(msg: string): void function")
    return m.group(1)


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
    """Issue #305: U-3's 12px phone floor for the pulse chart's week labels.

    The floor was declared in the max-width 560px block, but the base .wk small rule (10.5px) is
    written later in the file at the same specificity, so it won at every width and a phone still
    painted the labels at desktop size. These measure the declaration the cascade actually hands
    the label at a phone width, at the breakpoint, and on desktop."""

    def size(self, width):
        """The winning font-size, in px, for the small label inside a .wk column at this width."""
        chain = [("div", {"weeks"}), ("div", {"wk"}), ("small", set())]
        return px_length(computed(CSS_PATH.read_text(), chain, "font-size", width))

    def test_phone_week_labels_reach_the_12px_floor(self):
        self.assertGreaterEqual(self.size(390), 12, "390px viewport: .wk small stays under the U-3 floor")

    def test_desktop_week_labels_keep_the_base_size(self):
        self.assertEqual(self.size(1280), 10.5, "above 560px .wk small keeps its base size")

    def test_the_floor_starts_at_the_560px_breakpoint(self):
        self.assertGreaterEqual(self.size(560), 12, "the 560px phone block applies at 560")
        self.assertEqual(self.size(561), 10.5, "one pixel above the phone block keeps the base size")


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


if __name__ == "__main__":
    unittest.main()
