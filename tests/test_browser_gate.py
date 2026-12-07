"""The browser gate in tests/_browser.py: skip locally, fail when JL_REQUIRE_BROWSER=1 (CI)."""
import os, tempfile, unittest
from pathlib import Path
from unittest import mock

from tests._browser import MISSING, browser_gate


def present(directory):
    bundle = Path(directory) / "index.html"
    bundle.write_text("<!doctype html>")
    return bundle


class BrowserGate(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.bundle = present(self.dir.name)
        self.absent = Path(self.dir.name) / "missing.html"

    def gate(self, *paths, playwright=object(), required=False):
        return browser_gate(*paths, playwright=playwright, required=required)

    def test_everything_present_leaves_the_test_alone(self):
        def check(): pass
        self.assertIs(self.gate(self.bundle)(check), check)

    def test_missing_playwright_skips_locally(self):
        def check(): pass
        decorated = self.gate(self.bundle, playwright=None)(check)
        self.assertTrue(decorated.__unittest_skip__)

    def test_missing_bundle_skips_locally(self):
        def check(): pass
        decorated = self.gate(self.absent)(check)
        self.assertTrue(decorated.__unittest_skip__)

    def test_missing_playwright_fails_when_required(self):
        @self.gate(self.bundle, playwright=None, required=True)
        def check(): pass
        with self.assertRaisesRegex(AssertionError, MISSING):
            check()

    def test_missing_bundle_fails_when_required(self):
        @self.gate(self.absent, required=True)
        def check(): pass
        with self.assertRaisesRegex(AssertionError, MISSING):
            check()

    def test_required_follows_the_environment(self):
        with mock.patch.dict(os.environ, {"JL_REQUIRE_BROWSER": "1"}):
            decorated = browser_gate(self.absent, playwright=object())(lambda: None)
        with self.assertRaisesRegex(AssertionError, MISSING):
            decorated()
        with mock.patch.dict(os.environ, {"JL_REQUIRE_BROWSER": "0"}):
            decorated = browser_gate(self.absent, playwright=object())(lambda: None)
        self.assertTrue(decorated.__unittest_skip__)

    def test_required_class_errors_in_setup_instead_of_skipping(self):
        @browser_gate(self.absent, playwright=object(), required=True)
        class Browser(unittest.TestCase):
            def test_one(self): pass

        self.assertFalse(getattr(Browser, "__unittest_skip__", False))
        with self.assertRaisesRegex(AssertionError, MISSING):
            Browser.setUpClass()

    def test_local_class_is_skipped_not_failed(self):
        @browser_gate(self.absent, playwright=object(), required=False)
        class Browser(unittest.TestCase):
            def test_one(self): pass

        self.assertTrue(Browser.__unittest_skip__)


if __name__ == "__main__":
    unittest.main()
