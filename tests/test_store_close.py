"""Item #164: the IndexedDB connection is closed on every path.

Every load, save and meta write in src/engine/store.ts goes through withDb(), which opens one
connection for that call and closes it in a finally block. A connection left open keeps the database
busy: a later schema upgrade fires onblocked until every page lets go of it, so a long session that
opened one per change could never upgrade.

These tests read src/engine/store.ts directly (like tests/test_move_guards.py), so they pin the rule
in place without a browser or a built bundle.
"""
import re
import unittest
from pathlib import Path

STORE_PATH = Path(__file__).resolve().parent.parent / "src" / "engine" / "store.ts"

# The four calls that touch the database; each must go through the one helper that closes.
DB_CALLS = ("load", "save", "loadMeta", "saveMeta")


class StoreClose(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = STORE_PATH.read_text(encoding="utf-8")

    def body(self, name):
        """The braced body of the named function, found by matching braces so a nested block does not
        cut the slice short."""
        m = re.search(rf"(?:export\s+)?(?:async\s+)?function\s+{name}\s*[<(]", self.src)
        self.assertIsNotNone(m, f"{name}() not found in store.ts")
        start = self.src.index("{", m.end() - 1)
        depth = 0
        for i in range(start, len(self.src)):
            c = self.src[i]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return self.src[start:i + 1]
        self.fail(f"unbalanced braces in {name}()")

    def test_withdb_closes_in_a_finally(self):
        body = self.body("withDb")
        self.assertIn("open()", body)
        self.assertRegex(body, r"finally\s*\{\s*close\(db\)")
        # the close is what actually releases the connection
        self.assertIn("db.close()", self.body("close"))

    def test_every_database_call_goes_through_withdb(self):
        for name in DB_CALLS:
            body = self.body(name)
            self.assertIn("withDb(", body, f"{name}() does not use withDb()")
            self.assertNotIn("indexedDB.open(", body, f"{name}() opens its own connection")

    def test_open_is_only_reached_from_the_closing_helper(self):
        # One opener, reachable only through withDb(): a second indexedDB.open() would be a path that
        # can leak a connection, which is exactly the defect this test pins shut.
        self.assertEqual(self.src.count("indexedDB.open("), 1)
        self.assertIn("indexedDB.open(", self.body("open"))
        self.assertIn("open()", self.body("withDb"))


if __name__ == "__main__":
    unittest.main()
