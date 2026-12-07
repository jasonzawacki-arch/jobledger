"""Item #1083: the README's Tests table says, for every module under tests/, whether it needs Node,
Playwright or neither, and the quick Python-only command names exactly the modules that need neither.

A module missing from the table, a stale row for a module that is gone, a need that the source does not
back up, or a quick command that drifts from the table all fail here, so a builder who runs the quick
command is not told a change is verified when a Node or Playwright module was never run.
"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
README = ROOT / "README.md"

NEEDS = {"Python only", "Node", "Playwright", "Node + Playwright"}
ROW = re.compile(r"^\| `tests\.(test_\w+)` \| ([^|]+?) \|")
QUICK = re.compile(r"^python -m unittest ((?:tests\.test_\w+ ?)+)$", re.M)


def readme_table():
    """Module name -> its Needs cell, from the rows of the README table."""
    rows = {}
    for line in README.read_text(encoding="utf-8").splitlines():
        m = ROW.match(line)
        if m:
            rows[m.group(1)] = m.group(2).strip()
    return rows


def needs_of(cell):
    """The part of a Needs cell before any build note: 'Node + Playwright, build' -> 'Node + Playwright'."""
    base = re.split(r",| \(|\s+\(", cell)[0].strip()
    return base


def uses(src, word):
    """Whether the code (not its prose) imports or names something containing `word`."""
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""] + [a.name for a in node.names]
        elif isinstance(node, ast.Name):
            names = [node.id]
        elif isinstance(node, ast.Attribute):
            names = [node.attr]
        else:
            continue
        if any(word in n.lower() for n in names):
            return True
    return False


def uses_node(src):
    """Whether the code runs node: a shutil.which("node") check, the usual way these modules find it."""
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "which"
               and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value == "node"
               for n in ast.walk(ast.parse(src)))


def modules():
    return sorted(p.stem for p in TESTS.glob("test_*.py"))


class CiCoverageTable(unittest.TestCase):
    def test_every_module_is_in_the_table(self):
        listed = readme_table()
        missing = [m for m in modules() if m not in listed]
        self.assertEqual(missing, [], "add these to the Tests table in README.md with what they need")

    def test_no_stale_rows(self):
        listed = readme_table()
        stale = [m for m in listed if not (TESTS / f"{m}.py").exists()]
        self.assertEqual(stale, [], "these table rows name a module that is not in tests/")

    def test_needs_cells_use_the_known_values(self):
        bad = {m: cell for m, cell in readme_table().items() if needs_of(cell) not in NEEDS}
        self.assertEqual(bad, {}, f"Needs must start with one of {sorted(NEEDS)}")

    def test_source_backs_up_each_need(self):
        # Python-only modules must not touch Node or Playwright, directly or through a module they import.
        listed = readme_table()
        for name, cell in listed.items():
            path = TESTS / f"{name}.py"
            if not path.exists():
                continue
            src = path.read_text(encoding="utf-8")
            need = needs_of(cell)
            if need == "Python only":
                self.assertFalse(uses(src, "playwright"), f"{name} is Python only but uses Playwright")
                self.assertFalse(uses_node(src), f"{name} is Python only but runs Node")
                for imported in re.findall(r"^from tests\.(test_\w+) import", src, re.M):
                    self.assertEqual(needs_of(listed.get(imported, "")), "Python only",
                                     f"{name} is Python only but imports {imported}, which needs more")
            if "Node" in need:
                self.assertTrue(uses_node(src), f"{name} says Node but never runs it")
            if "Playwright" in need:
                self.assertTrue(uses(src, "playwright"), f"{name} says Playwright but never uses it")


class CiCoverageQuickCommand(unittest.TestCase):
    def test_quick_command_names_exactly_the_python_only_modules(self):
        listed = readme_table()
        python_only = {m for m, cell in listed.items() if needs_of(cell) == "Python only"}
        m = QUICK.search(README.read_text(encoding="utf-8"))
        self.assertIsNotNone(m, "README needs the quick Python-only command as one `python -m unittest tests.test_...` line")
        named = set(m.group(1).split())
        self.assertEqual({n.removeprefix("tests.") for n in named}, python_only,
                         "the quick command in README.md must name exactly the Python-only modules in the table")


if __name__ == "__main__":
    unittest.main()
