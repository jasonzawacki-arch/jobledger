"""Item #1078: CI must run tools/check_images.py, and the checker must actually fail a broken doc.

The checker is run from the `python` job, so a missing image or banned look wording fails the
build. These tests run the same main() against a temp copy of the docs: an untouched copy passes,
and the same copy with one dangling image link exits non-zero.
"""
import contextlib
import importlib.util
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
CHECKER_PATH = REPO / "tools" / "check_images.py"


def load_checker():
    spec = importlib.util.spec_from_file_location("check_images", CHECKER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CheckImages(unittest.TestCase):
    def setUp(self):
        self.checker = load_checker()
        self.tmp = Path(tempfile.mkdtemp(prefix="jobledger-docs-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        shutil.copy(REPO / "README.md", self.tmp / "README.md")
        shutil.copytree(REPO / "docs", self.tmp / "docs")

    def run_checker(self):
        with mock.patch.object(self.checker, "ROOT", self.tmp):
            with contextlib.redirect_stderr(io.StringIO()) as err:
                code = self.checker.main()
        return code, err.getvalue()

    def test_untouched_copy_passes(self):
        code, err = self.run_checker()
        self.assertEqual(code, 0, err)

    def test_one_broken_image_link_fails(self):
        readme = self.tmp / "README.md"
        readme.write_text(
            readme.read_text(encoding="utf-8")
            + "\n\n![Broken](docs/screenshots/does-not-exist.png)\n",
            encoding="utf-8",
        )
        code, err = self.run_checker()
        self.assertNotEqual(code, 0)
        self.assertIn("missing image docs/screenshots/does-not-exist.png", err)

    def test_banned_look_wording_fails(self):
        readme = self.tmp / "README.md"
        readme.write_text(
            readme.read_text(encoding="utf-8") + "\n\nA glass panel.\n",
            encoding="utf-8",
        )
        code, err = self.run_checker()
        self.assertNotEqual(code, 0)
        self.assertIn('found "glass"', err)


if __name__ == "__main__":
    unittest.main()
