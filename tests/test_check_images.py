"""Guard for tools/check_images.py: the doc check the python CI job runs must fail on a broken
image reference and on stale 'glass'/'blur' wording, so a dangling screenshot link or an old look
description cannot merge green. Exercises check_images' own functions against a temporary copy of
the real docs (one placeholder per linked image), so it tests the check, not the repo's images."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

from tools import check_images

ROOT = Path(__file__).resolve().parent.parent


def is_remote(ref):
    """Absolute URLs and protocol-relative links are not repo paths to place."""
    return check_images.REMOTE.match(ref) or ref.startswith("//")


class CheckImagesCopy(unittest.TestCase):
    """A temp copy of the real docs whose every linked image exists, so it starts green."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        for rel in check_images.DOCS:
            src = ROOT / rel
            dst = self.root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            for ref in check_images.image_refs(src.read_text("utf-8")):
                if is_remote(ref):
                    continue
                target = self.root / ref
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"placeholder")

    def tearDown(self):
        self._tmp.cleanup()

    def edit(self, rel, old, new):
        """Replace the first ``old`` with ``new`` in the temp copy of ``rel``."""
        path = self.root / rel
        text = path.read_text("utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), "utf-8")

    def run_main(self):
        """Exit code and stderr from running the check against the temp copy."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = check_images.main(self.root)
        return code, err.getvalue()

    def test_untouched_copy_is_green(self):
        self.assertEqual(check_images.violations(self.root), [])
        code, _ = self.run_main()
        self.assertEqual(code, 0)

    def test_one_broken_link_fails(self):
        self.edit(
            "README.md",
            "![Board, light](docs/board-light.png)",
            "![Board, light](docs/board-light.png)\n\n![Gone](docs/screenshots/missing.png)",
        )
        problems = check_images.violations(self.root)
        self.assertIn("README.md: missing image docs/screenshots/missing.png", problems)
        code, err = self.run_main()
        self.assertNotEqual(code, 0)
        self.assertIn("docs/screenshots/missing.png", err)

    def test_stale_look_wording_fails(self):
        self.edit("README.md", "# JobLedger", "# JobLedger\n\nA liquid glass interface.")
        problems = check_images.violations(self.root)
        self.assertTrue(any('found "glass"' in p for p in problems))
        code, _ = self.run_main()
        self.assertNotEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
