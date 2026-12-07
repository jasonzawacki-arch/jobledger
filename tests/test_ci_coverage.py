"""Item #1076: every tests/test_*.py module runs in a CI job. A module that no `python -m unittest` line in
.github/workflows/ci.yml names passes locally and never gates a merge, so this fails and names it."""
import re, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / ".github" / "workflows" / "ci.yml"
TESTS = ROOT / "tests"


def named_modules(ci_text):
    """The test modules named on a unittest line anywhere in the workflow, e.g. {'test_service'}."""
    names = set()
    for line in ci_text.splitlines():
        if "unittest" in line:
            names.update(re.findall(r"\btests\.(test_\w+)", line))
    return names


def unassigned(ci_text, test_dir=TESTS):
    """The test_*.py modules in test_dir that no unittest line in ci_text runs."""
    on_disk = {p.stem for p in test_dir.glob("test_*.py")}
    return sorted(on_disk - named_modules(ci_text))


class CiCoverage(unittest.TestCase):
    def test_every_test_module_runs_in_a_ci_job(self):
        missing = unassigned(CI.read_text(encoding="utf-8"))
        self.assertEqual(missing, [], "test modules run by no job in ci.yml: " + ", ".join(missing))

    def test_a_module_named_in_no_job_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            tests = Path(d)
            for name in ("test_a.py", "test_b.py", "helper.py"):
                (tests / name).write_text("", encoding="utf-8")
            ci = "steps:\n  - run: python -m unittest tests.test_a -v\n"
            self.assertEqual(unassigned(ci, tests), ["test_b"])


if __name__ == "__main__":
    unittest.main()
