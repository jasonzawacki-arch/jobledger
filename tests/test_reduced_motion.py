"""Issue #843: reduced motion and contrast — every transition and animation in src/style.css is guarded,
and prefers-contrast: more keeps a visible border on cards and chips.

DESIGN.md promises that a reader who asks for reduced motion gets nothing moving, but until now
nothing checked it: a new transition or keyframe could ship with no guard and no test would
notice. A `transition` or `animation` declaration keeps the promise one of two ways, and this test
accepts both:

  * it sits inside `@media (prefers-reduced-motion: no-preference)`, so it only exists for a
    reader who has not asked for reduced motion, or
  * the `@media (prefers-reduced-motion: reduce)` block switches the same family to
    `none !important` — on `*`, which covers every element, or on the declaration's own selector.

`!important` is part of the rule, not decoration: the declarations being overridden sit in class
selectors like `.card`, and `.card` outranks a bare `*` whatever the source order, so a reduce
rule without it does not actually win. The fixtures below pin that down, including the trap case
of a moving transition declared *inside* the reduce block with nothing to switch it off — that is
motion for exactly the reader who asked for none, so it fails like any other unguarded
declaration.

Reads src/style.css directly, so it runs without Playwright or a built bundle — the same shape as
tests/test_flat_surfaces.py.
"""
import re
import unittest
from pathlib import Path

CSS_PATH = Path(__file__).resolve().parent.parent / "src" / "style.css"

COMMENT = re.compile(r"/\*.*?\*/", re.S)
# A plain declaration's property and value. The lookbehind keeps a token declaration
# ("--bg: ...") from being read as a property named "bg".
DECL = re.compile(r"(?<![\w-])([a-z][a-z-]*)\s*:\s*([^;{}]+)")
REDUCE = re.compile(r"prefers-reduced-motion\s*:\s*reduce")
NO_PREFERENCE = re.compile(r"prefers-reduced-motion\s*:\s*no-preference")
# The two properties that move something, plus their longhands (transition-duration, animation-name, ...).
MOTION = re.compile(r"^(?:transition|animation)(?:-[\w-]+)?$")
# The only value that ends a transition or animation outright: exactly "none".
STOPS = re.compile(r"none\s*(?:!\s*important)?", re.I)
IMPORTANT = re.compile(r"!\s*important\s*$", re.I)


def stripped(css):
    """The stylesheet without its comments — prose can look like a declaration."""
    return COMMENT.sub("", css)


def items(css):
    """(prelude, body) for every top-level rule or at-rule block; a nested block keeps its braces."""
    out, i = [], 0
    while True:
        start = css.find("{", i)
        if start < 0:
            return out
        depth, j = 1, start + 1
        while j < len(css) and depth:
            c = css[j]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if depth:
            raise AssertionError("src/style.css has an unclosed block: %r" % css[i:start + 40])
        out.append((css[i:start].strip(), css[start + 1:j]))
        i = j + 1


def walk(css, media=()):
    """(media chain, selector, property, value) for every declaration, at any nesting depth."""
    for prelude, body in items(css):
        if prelude.startswith("@"):
            for entry in walk(body, media + (prelude,)):
                yield entry
        else:
            selector = " ".join(prelude.split())
            for prop, value in DECL.findall(body):
                yield media, selector, prop, value.strip()


def in_media(media, pattern):
    return any(pattern.search(condition) for condition in media)


def family(prop):
    """'transition' or 'animation' for a property that moves something, else None."""
    return prop.split("-")[0] if MOTION.match(prop) else None


def stops_motion(value):
    """True when the value ends the motion outright — a plain `transition: none` is not motion."""
    return re.fullmatch(STOPS.pattern, value.strip(), re.I) is not None


def important(value):
    return IMPORTANT.search(value.strip()) is not None


def reduce_rules(css):
    """{selector: {property: value}} for the rules inside the prefers-reduced-motion: reduce block."""
    rules = {}
    for media, selector, prop, value in walk(stripped(css)):
        if in_media(media, REDUCE):
            rules.setdefault(selector, {})[prop] = value
    return rules


def stops_family(rules, selector, prop):
    """True when the reduce block sets prop's family to `none !important` on * or on selector."""
    wanted = family(prop)
    for rule_selector, decls in rules.items():
        selectors = [" ".join(s.split()) for s in rule_selector.split(",")]
        if "*" not in selectors and selector not in selectors:
            continue
        for rule_prop, value in decls.items():
            if family(rule_prop) == wanted and stops_motion(value) and important(value):
                return True
    return False


def unguarded(css):
    """[(selector, property, value)] for every motion declaration the reduce block does not cover.

    A declaration inside a no-preference block is motion only for a reader who has not asked for
    it, so it is guarded by construction. Everything else has to be switched off, and switched off
    with `!important` — including a moving transition written inside the reduce block itself.
    """
    css = stripped(css)
    rules = reduce_rules(css)
    misses = []
    for media, selector, prop, value in walk(css):
        if not MOTION.match(prop):
            continue
        if in_media(media, NO_PREFERENCE):
            continue
        if stops_motion(value):
            continue
        if not stops_family(rules, selector, prop):
            misses.append((selector, prop, value))
    return misses

CONTRAST_MORE = re.compile(r"prefers-contrast\s*:\s*more")
BORDER_WIDTH = re.compile(r"(\d+(?:\.\d+)?)px")


def contrast_borders(css):
    """{selector: border value} for the rules inside the prefers-contrast: more block."""
    rules = {}
    for media, selector, prop, value in walk(stripped(css)):
        if prop == "border" and in_media(media, CONTRAST_MORE):
            for one in selector.split(","):
                rules[" ".join(one.split())] = value
    return rules


def visible_border(value):
    """True for a border at least 1px wide whose style is drawn."""
    width = BORDER_WIDTH.search(value)
    return bool(width) and float(width.group(1)) >= 1 and not re.search(r"\b(none|hidden)\b", value)


class ReducedMotion(unittest.TestCase):
    def css(self):
        return CSS_PATH.read_text()

    def test_no_transition_or_animation_is_left_unguarded(self):
        misses = unguarded(self.css())
        self.assertEqual(misses, [], "these move without a reduced-motion guard: %r" % (misses,))

    def test_the_reduce_block_stops_both_transitions_and_animations(self):
        # The guard test above can be satisfied per declaration, but the block itself has to
        # name both families: it is the one place a reader who asked for reduced motion is
        # promised stillness, and an unguarded keyframe added later must not slip past it.
        rules = reduce_rules(self.css())
        for name in ("transition", "animation"):
            self.assertTrue(stops_family(rules, "*", name),
                            "the reduce block must set %s: none !important on *" % name)

    def test_the_parser_reaches_known_transitions(self):
        # Without this the guard test could pass by seeing nothing at all: these transitions are
        # declared at the top level of the file, so the walker has to reach them.
        seen = {(selector, prop)
                for _, selector, prop, _ in walk(stripped(self.css()))
                if MOTION.match(prop)}
        self.assertIn((".card", "transition"), seen)
        self.assertIn((".toast", "transition"), seen)


class TheGuardCatchesUnguardedMotion(unittest.TestCase):
    """The fixtures the guard is proved against: each is a stylesheet a careless change could
    produce, and the guard has to call out exactly the motion it leaves unguarded."""

    def test_a_transition_with_no_reduce_block_is_caught(self):
        self.assertEqual(unguarded(".card { transition: transform 0.2s; }"),
                         [(".card", "transition", "transform 0.2s")])

    def test_a_reduce_block_that_forgets_animations_still_catches_the_animation(self):
        css = """
        .card { transition: transform 0.2s; animation: spin 1s linear infinite; }
        @media (prefers-reduced-motion: reduce) { * { transition: none !important; } }
        """
        self.assertEqual(unguarded(css), [(".card", "animation", "spin 1s linear infinite")])

    def test_a_reduce_rule_without_important_does_not_count(self):
        # .card outranks *, so a bare `transition: none` here loses and the motion survives.
        css = """
        .card { transition: transform 0.2s; }
        @media (prefers-reduced-motion: reduce) { * { transition: none; } }
        """
        self.assertEqual(unguarded(css), [(".card", "transition", "transform 0.2s")])

    def test_motion_declared_inside_the_reduce_block_is_caught(self):
        # A transition written in the reduce block, with nothing switching it off, runs for the
        # reader who asked for none.
        css = """
        @media (prefers-reduced-motion: reduce) { .card { transition: opacity 0.2s; } }
        """
        self.assertEqual(unguarded(css), [(".card", "transition", "opacity 0.2s")])

    def test_a_no_preference_guard_is_enough(self):
        css = """
        @media (prefers-reduced-motion: no-preference) { .card { transition: transform 0.2s; } }
        """
        self.assertEqual(unguarded(css), [])

    def test_a_reduce_rule_on_the_same_selector_is_enough(self):
        css = """
        .card { transition: transform 0.2s; }
        @media (prefers-reduced-motion: reduce) { .card { transition: none !important; } }
        """
        self.assertEqual(unguarded(css), [])

    def test_a_plain_none_is_not_motion_to_guard(self):
        # Switching a transition off is not a transition; only a moving value needs the guard.
        self.assertEqual(unguarded(".card { transition: none; }"), [])


class ContrastBorders(unittest.TestCase):
    def test_more_contrast_keeps_a_visible_border_on_cards_and_chips(self):
        borders = contrast_borders(CSS_PATH.read_text())
        for selector in (".card", ".chip"):
            self.assertIn(selector, borders, "the prefers-contrast: more block must set a border on %s" % selector)
            self.assertTrue(visible_border(borders[selector]), "%s border is not visible: %r" % (selector, borders[selector]))

    def test_a_missing_or_zero_width_border_is_caught(self):
        css = "@media (prefers-contrast: more) { .card { border: 0 solid red; } .chip { border: none; } }"
        borders = contrast_borders(css)
        self.assertFalse(visible_border(borders[".card"]))
        self.assertFalse(visible_border(borders[".chip"]))
        self.assertNotIn(".col", borders)


if __name__ == "__main__":
    unittest.main()
