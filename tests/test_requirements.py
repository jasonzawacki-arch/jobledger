"""Guard: every requirement in requirements.txt carries an upper bound.

Without one, CI and anyone running the server pick up whatever is newest.
"""
import re
import unittest
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parent.parent / "requirements.txt"

# Specifiers that cap the version: exact pin, strict/inclusive upper bound,
# and compatible-release (~=), which carries an implicit upper bound.
UPPER_BOUND = re.compile(r"(===|==|<=|<|~=)\s*[^,\s]")


def requirement_lines(text):
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            yield line


class RequirementsUpperBoundTest(unittest.TestCase):
    def test_every_requirement_has_an_upper_bound(self):
        lines = list(requirement_lines(REQUIREMENTS.read_text(encoding="utf-8")))
        self.assertTrue(lines, "requirements.txt has no requirements")
        unbounded = [line for line in lines if not UPPER_BOUND.search(line)]
        self.assertEqual(unbounded, [], "requirements without an upper bound")


if __name__ == "__main__":
    unittest.main()
