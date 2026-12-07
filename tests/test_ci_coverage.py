"""The README's Tests table says which modules need Node, Playwright or a build. Every test module needs a row,
its Node and Playwright columns must match what its source uses, and the quick command must name exactly the
modules that need neither, so a builder who runs only the quick command knows what it covered."""
import re, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
NODE_USE = re.compile(r'which\("node"\)|\["(?:node|npm)"')
PLAYWRIGHT_USE = re.compile(r"from tests\._browser import .*\b(?:sync_playwright|browser_required)\b")
ROW = re.compile(r"^\| `(test_\w+)` \| (yes|no) \| (yes|no) \| (yes|no) \|$", re.M)
QUICK = re.compile(r"^python -m unittest ((?:tests\.test_\w+ ?)+)$", re.M)


def modules():
    return sorted(p.stem for p in (ROOT / "tests").glob("test_*.py"))


def table():
    """module -> (needs node, needs playwright)"""
    return {m: (n == "yes", p == "yes") for m, n, p, _ in ROW.findall(README.read_text())}


class ReadmeTestTable(unittest.TestCase):
    def test_every_test_module_has_a_row(self):
        rows = table()
        self.assertEqual([m for m in modules() if m not in rows], [], "add these to the Tests table in README.md")
        self.assertEqual(sorted(set(rows) - set(modules())), [], "table rows with no tests/ module")

    def test_node_and_playwright_columns_match_the_source(self):
        rows = table()
        for m in modules():
            src = (ROOT / "tests" / f"{m}.py").read_text()
            found = (bool(NODE_USE.search(src)), bool(PLAYWRIGHT_USE.search(src)))
            self.assertEqual(rows[m], found, f"{m}: README table says (node, playwright) is {rows[m]}, source says {found}")

    def test_quick_command_names_the_modules_that_need_neither(self):
        python_only = sorted(m for m, needs in table().items() if needs == (False, False))
        quick = QUICK.search(README.read_text())
        self.assertIsNotNone(quick, "README.md needs the `python -m unittest tests.test_...` quick command")
        self.assertEqual(sorted(x.removeprefix("tests.") for x in quick.group(1).split()), python_only)


if __name__ == "__main__":
    unittest.main()
