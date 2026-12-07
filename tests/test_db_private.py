import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jobledger.db import Database, private_db_files

POSIX = os.name == "posix"


def mode(path: str) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


@unittest.skipUnless(POSIX, "file modes are POSIX only")
class PrivateDatabaseFile(unittest.TestCase):
    """Issue #1093: the database holds every company, contact and note, so only its owner may read it."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "jobledger.sqlite3")

    def tearDown(self):
        self.dir.cleanup()

    def test_new_file_is_owner_only(self):
        db = Database(self.path)
        try:
            self.assertEqual(mode(self.path), 0o600)
            wal = self.path + "-wal"  # WAL mode writes its log during the migration, so it exists while open
            self.assertTrue(os.path.exists(wal))
            self.assertEqual(mode(wal), 0o600)
        finally:
            db.close()

    def test_existing_world_readable_file_is_tightened(self):
        with open(self.path, "wb"):
            pass
        os.chmod(self.path, 0o644)
        db = Database(self.path)
        try:
            self.assertEqual(mode(self.path), 0o600)
        finally:
            db.close()

    def test_helper_reports_only_files_that_had_group_or_other_access(self):
        with open(self.path, "wb"):
            pass
        os.chmod(self.path, 0o644)
        self.assertEqual(private_db_files(self.path), [self.path])
        self.assertEqual(mode(self.path), 0o600)
        self.assertEqual(private_db_files(self.path), [])  # already private: nothing to say

    def test_memory_database_touches_no_file(self):
        self.assertEqual(private_db_files(":memory:"), [])
        db = Database()
        db.close()


if __name__ == "__main__":
    unittest.main()
