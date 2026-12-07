"""Issue #1108: pins Database.migrate on real files. A database from a newer JobLedger is refused
without being touched, a step that fails midway leaves the file at the earlier version, and a
version-1 file migrates to the latest schema with its jobs and events intact."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import os, sqlite3, tempfile, unittest
from unittest import mock
from jobledger import db
from jobledger.db import Database, SCHEMA


def version(path):
    c = sqlite3.connect(path)
    try: return c.execute("PRAGMA user_version").fetchone()[0]
    finally: c.close()


class MigrateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "jobledger.sqlite3")

    def open_capturing(self):
        """Open Database(self.path), returning (error, the sqlite3 connection it made)."""
        made = []
        real = sqlite3.connect
        def connect(*a, **k):
            made.append(real(*a, **k))
            return made[-1]
        with mock.patch.object(db.sqlite3, "connect", connect):
            try: Database(self.path).close()
            except Exception as e: return e, made[0]
        self.fail("Database() did not raise")

    def test_newer_file_is_refused_untouched_and_closed(self):
        c = sqlite3.connect(self.path)
        c.executescript(SCHEMA[0] + f"PRAGMA user_version = {len(SCHEMA) + 1};")
        c.close()
        before = Path(self.path).read_bytes()
        err, conn = self.open_capturing()
        self.assertIsInstance(err, RuntimeError)
        self.assertIn("newer JobLedger", str(err))
        with self.assertRaises(sqlite3.ProgrammingError): conn.execute("SELECT 1")  # closed
        self.assertEqual(Path(self.path).read_bytes(), before)
        self.assertEqual(version(self.path), len(SCHEMA) + 1)
        self.assertFalse(os.path.exists(self.path + "-wal"))

    def test_failed_step_leaves_the_earlier_version(self):
        Database(self.path).close()
        latest = len(SCHEMA)
        steps = {
            "table": ("CREATE TABLE extra (x INTEGER); INSERT INTO no_such_table VALUES (1);",
                      "SELECT name FROM sqlite_master WHERE name = 'extra'"),
            "column": ("ALTER TABLE jobs ADD COLUMN extra TEXT NOT NULL DEFAULT ''; THIS IS NOT SQL;",
                       "SELECT name FROM pragma_table_info('jobs') WHERE name = 'extra'"),
        }
        for name, (step, probe) in steps.items():
            with self.subTest(name), mock.patch.object(db, "SCHEMA", SCHEMA + [step]):
                err, conn = self.open_capturing()
                self.assertIsInstance(err, sqlite3.Error)
                with self.assertRaises(sqlite3.ProgrammingError): conn.execute("SELECT 1")
                self.assertEqual(version(self.path), latest)
                c = sqlite3.connect(self.path)
                try: self.assertEqual(c.execute(probe).fetchall(), [])
                finally: c.close()
        # and the untouched file still opens normally afterwards
        with Database(self.path) as d:
            self.assertEqual(d.conn.execute("PRAGMA user_version").fetchone()[0], latest)

    def test_version_1_file_migrates_with_jobs_and_events(self):
        c = sqlite3.connect(self.path)
        c.executescript(SCHEMA[0] + "PRAGMA user_version = 1;")
        c.execute("INSERT INTO jobs (company, title, stage, max_stage, stage_changed_at, created_at, updated_at)"
                  " VALUES ('Acme', 'Engineer', 2, 2, 1.0, 1.0, 2.0)")
        c.executemany("INSERT INTO events (job_id, at, kind, text) VALUES (1, ?, ?, ?)",
                      [(1.0, "created", "Added"), (2.0, "stage", "Applied"), (3.0, "note", "Called back")])
        c.commit()
        c.close()
        with Database(self.path) as d:
            self.assertEqual(d.conn.execute("PRAGMA user_version").fetchone()[0], len(SCHEMA))
            job = dict(d.conn.execute("SELECT * FROM jobs").fetchone())
            self.assertEqual((job["company"], job["title"], job["stage"]), ("Acme", "Engineer", 2))
            self.assertEqual((job["source"], job["applied_on"]), ("", ""))
            events = [tuple(r) for r in d.conn.execute("SELECT id, job_id, at, kind, text FROM events ORDER BY id")]
            self.assertEqual(events, [(1, 1, 1.0, "created", "Added"), (2, 1, 2.0, "stage", "Applied"),
                                      (3, 1, 3.0, "note", "Called back")])
            # the v4 events table accepts the new kind, and the later tables exist
            d.conn.execute("INSERT INTO events (job_id, at, kind, text) VALUES (1, 4.0, 'interview', 'x')")
            for t in ("resume", "contacts", "prep_items", "interviews"):
                d.conn.execute(f"SELECT * FROM {t}")


if __name__ == "__main__":
    unittest.main()
