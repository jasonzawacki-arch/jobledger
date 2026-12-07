"""Issue #116: README.md and docs/play-listing-copy.md must point only at images that exist, and must
not describe the removed glass/blur look. The rules live in tools/check_images.py; this runs them as
part of the test suite so a missing image fails ``python -m unittest`` and not only a manual run.
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_images", ROOT / "tools" / "check_images.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DocImagesTest(unittest.TestCase):
    def test_doc_images_exist_and_no_stale_look_text(self):
        # The checker prints each failure to stderr (missing path or forbidden word) before returning 1.
        self.assertEqual(_load_checker().main(), 0)


if __name__ == "__main__":
    unittest.main()
