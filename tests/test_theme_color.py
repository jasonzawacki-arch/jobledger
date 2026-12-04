"""Issue #512: the theme-color metas follow the flat surface of each theme.

These read src/index.template.html, src/app.ts and src/style.css directly, so they run without
Playwright or a built bundle. tests/test_ui.py drives the real toggle in a browser; this keeps
the source shape and the token pair from drifting.
"""
import re
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
TEMPLATE_PATH = SRC / "index.template.html"
APP_PATH = SRC / "app.ts"
CSS_PATH = SRC / "style.css"

META = re.compile(r'<meta name="theme-color"[^>]*>')
ATTR = lambda name, tag: (re.search(r'%s="([^"]*)"' % name, tag) or [None, None])[1]
DECL = re.compile(r"(--[\w-]+)\s*:\s*([^;]+);")


def tokens(selector_re):
    """The declarations of the first stylesheet block matching selector_re."""
    css = CSS_PATH.read_text()
    m = re.search(selector_re, css)
    if not m:
        raise AssertionError("src/style.css has no block matching %s" % selector_re)
    return dict((k, v.strip()) for k, v in DECL.findall(m.group(1)))


class ThemeColorMetas(unittest.TestCase):
    def test_one_meta_per_os_setting(self):
        # Issue #512: a browser picks a theme-color meta by the OS setting, not by data-theme, so
        # a single static meta kept the Android status bar and the installed-app title bar on the
        # light indigo over a dark app. There is one meta per setting and no unqualified extra.
        tags = META.findall(TEMPLATE_PATH.read_text())
        self.assertEqual(len(tags), 2, tags)
        self.assertEqual({ATTR("media", t) for t in tags},
                         {"(prefers-color-scheme: light)", "(prefers-color-scheme: dark)"})

    def test_each_meta_carries_its_theme_surface(self):
        # The content is the flat --bg token of the theme the meta serves: a colour of its own here
        # would be one more literal to keep in step with the token block.
        light = tokens(r"(?m)^:root\s*\{([^}]*)\}")
        dark = tokens(r':root\[data-theme="dark"\]\s*\{([^}]*)\}')  # the in-app theme picker
        by_media = {ATTR("media", t): ATTR("content", t) for t in META.findall(TEMPLATE_PATH.read_text())}
        self.assertEqual(by_media["(prefers-color-scheme: light)"], light["--bg"])
        self.assertEqual(by_media["(prefers-color-scheme: dark)"], dark["--bg"])
        self.assertNotEqual(light["--bg"], dark["--bg"])

    def test_the_toggle_rewrites_the_live_metas(self):
        # The browser never re-reads these metas on its own when data-theme changes, so applyTheme()
        # has to rewrite them; the values it writes are the same --bg tokens the template ships.
        src = APP_PATH.read_text()
        light = tokens(r"(?m)^:root\s*\{([^}]*)\}")
        dark = tokens(r':root\[data-theme="dark"\]\s*\{([^}]*)\}')
        m = re.search(r"const THEME_COLOR: Record<'light' \| 'dark', string> = \{([^}]*)\};", src)
        self.assertIsNotNone(m, "src/app.ts has no THEME_COLOR map of the two theme surfaces")
        self.assertEqual(dict(re.findall(r"(\w+): '([^']+)'", m.group(1))),
                         {"light": light["--bg"], "dark": dark["--bg"]})
        body = re.search(r"function applyTheme\(t: string\): void \{(.*?)\n\}", src, re.S)
        self.assertIsNotNone(body, "src/app.ts has no applyTheme function")
        self.assertIn("syncThemeColor(t)", body.group(1),
                      "applyTheme must rewrite the metas; the browser does not do it for data-theme")


if __name__ == "__main__":
    unittest.main()
