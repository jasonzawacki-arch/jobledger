"""Guard: every tests/test_*.py module runs in a job in .github/workflows/ci.yml.

A module that no job names can break and still merge green, so this reads ci.yml and fails
on the module by name. It also fails when ci.yml names a module that no longer exists."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / ".github" / "workflows" / "ci.yml"
MODULE = re.compile(r"\btests\.(test_\w+)\b")


class CiCoverage(unittest.TestCase):
    def named_in_ci(self):
        return set(MODULE.findall(CI.read_text(encoding="utf-8")))

    def on_disk(self):
        return {path.stem for path in (ROOT / "tests").glob("test_*.py")}

    def test_every_test_module_runs_in_a_ci_job(self):
        missing = sorted(self.on_disk() - self.named_in_ci())
        self.assertEqual(missing, [], "not run by any job in ci.yml: " + ", ".join(missing))

    def test_ci_names_only_modules_that_exist(self):
        stale = sorted(self.named_in_ci() - self.on_disk())
        self.assertEqual(stale, [], "ci.yml names modules that are gone: " + ", ".join(stale))


if __name__ == "__main__":
    unittest.main()
