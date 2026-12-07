"""Item #164: every read and write used to open its own IndexedDB connection and never close it, so a
long session left one open connection per change and a later schema upgrade could sit onblocked. These
tests read src/engine/store.ts directly (like test_move_guards.py), pinning that load, save, loadMeta
and saveMeta all run through the one helper that closes its connection in a finally.
"""
import re
import unittest
from pathlib import Path

STORE_PATH = Path(__file__).resolve().parent.parent / "src" / "engine" / "store.ts"
CALLERS = ("load", "save", "loadMeta", "saveMeta")


class StoreConnections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = STORE_PATH.read_text(encoding="utf-8")

    def body_of(self, name):
        """A function's own source, from its declaration to the first unindented closing brace."""
        m = re.search(r"^(?:export )?(?:async )?function %s\b[\s\S]*?^\}\n" % name, self.src, re.M)
        self.assertIsNotNone(m, "store.ts declares no function %s" % name)
        return m.group(0)

    def test_every_read_and_write_runs_through_the_closing_helper(self):
        for name in CALLERS:
            with self.subTest(name=name):
                self.assertIn("withDb(", self.body_of(name))

    def test_the_helper_closes_its_connection_in_a_finally(self):
        helper = self.body_of("withDb")
        # The close sits in the finally, so it runs when the work rejects as well as when it returns.
        self.assertRegex(helper, r"finally \{[^}]*close\(db\);")
        self.assertLess(helper.index("const db = await open();"), helper.index("finally {"))

    def test_no_connection_is_opened_outside_the_helper(self):
        self.assertEqual(self.src.count("await open()"), 1)
        self.assertIn("await open()", self.body_of("withDb"))
        self.assertEqual(self.src.count("indexedDB.open("), 1)

    def test_closing_a_connection_that_is_already_gone_does_not_throw(self):
        closer = self.body_of("close")
        # A throw out of the finally would replace the real error of the call it runs in.
        self.assertRegex(closer, r"try \{[^}]*db\.close\(\);[^}]*\} catch")


if __name__ == "__main__":
    unittest.main()
