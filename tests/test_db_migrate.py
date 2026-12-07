import hashlib
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jobledger import db as dbmod
from jobledger.db import SCHEMA, SCHEMA_VERSION, Database


def build(path: str, version: int) -> None:
    """A database as an older JobLedger left it: SCHEMA[:version] applied, with a user's data in it."""
    con = sqlite3.connect(path, isolation_level=None)
    try:
        for i, step in enumerate(SCHEMA[:version]):
            con.executescript("BEGIN;" + step + f"PRAGMA user_version = {i + 1};COMMIT;")
        con.execute("PRAGMA foreign_keys = ON")
        for n, (company, title, stage) in enumerate([("Acme", "Engineer", 2), ("Globex", "Analyst", 0)], 1):
            con.execute(
                "INSERT INTO jobs (id, company, title, location, stage, max_stage, stage_changed_at, created_at, "
                "updated_at) VALUES (?, ?, ?, 'Remote', ?, ?, 100, 100, 200)",
                (n, company, title, stage, stage),
            )
        events = [(1, 100.0, "created", "Added"), (1, 150.0, "stage", "Applied"), (1, 160.0, "note", "Called back"),
                  (1, 170.0, "follow_up", "Follow up Monday"), (2, 100.0, "created", "Added")]
        con.executemany("INSERT INTO events (job_id, at, kind, text) VALUES (?, ?, ?, ?)", events)
        if version >= 2:
            con.execute("INSERT INTO resume (id, text, updated_at) VALUES (1, 'Ten years of Python', 100)")
        if version >= 3:
            con.execute("INSERT INTO contacts (job_id, name, role, email) VALUES (1, 'Dana', 'Recruiter', 'd@acme.test')")
            con.execute("INSERT INTO contacts (job_id, name) VALUES (2, 'Lee')")
            con.executemany("INSERT INTO prep_items (job_id, text, done, position) VALUES (?, ?, ?, ?)",
                            [(1, "Research Acme", 1, 0), (1, "Practice SQL", 0, 1)])
        if version >= 4:  # a timeline written after v4 may use the kind v4 added
            con.execute("INSERT INTO interviews (job_id, starts_at, label) VALUES (1, '2026-12-10T14:00', 'Phone')")
            con.execute("INSERT INTO events (job_id, at, kind, text) VALUES (1, 180, 'interview', 'Phone screen set')")
    finally:
        con.close()


def snapshot(path: str) -> dict:
    """Every row of every user table, by column name, so an upgrade's added columns do not hide a lost row."""
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        return {t: [dict(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY id")] for t in tables}
    finally:
        con.close()


def user_version(path: str) -> int:
    con = sqlite3.connect(path)
    try:
        return con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()


def digest(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class SchemaMigration(unittest.TestCase):
    """Issue #1281: an upgrade from any older schema keeps every row, a failed step is all or nothing, and a
    database from a newer JobLedger is refused without being touched."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "jobledger.sqlite3")

    def tearDown(self):
        self.dir.cleanup()

    def test_every_older_version_upgrades_and_keeps_every_row(self):
        self.assertEqual(SCHEMA_VERSION, 5)  # a new step needs its own fixture data here
        for version in range(1, SCHEMA_VERSION):
            with self.subTest(version=version):
                path = os.path.join(self.dir.name, f"v{version}.sqlite3")
                build(path, version)
                before = snapshot(path)
                self.assertEqual(len(before["events"]), 6 if version >= 4 else 5)
                with Database(path) as d:
                    self.assertEqual(d.conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
                    self.assertEqual(d.conn.execute("PRAGMA foreign_key_check").fetchall(), [])
                    self.assertEqual(d.conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                after = snapshot(path)
                for table, rows in before.items():
                    self.assertEqual(len(after[table]), len(rows), table)
                    for old, new in zip(rows, after[table]):
                        self.assertEqual({k: new[k] for k in old}, old, table)
                # the upgraded events table takes the kind v4 added, and deleting a job still clears its timeline
                with Database(path) as d:
                    d.conn.execute("INSERT INTO events (job_id, at, kind, text) VALUES (2, 300, 'interview', 'Onsite')")
                    d.conn.execute("DELETE FROM jobs WHERE id = 1")
                    self.assertEqual(d.conn.execute("SELECT COUNT(*) FROM events WHERE job_id = 1").fetchone()[0], 0)
                    self.assertEqual(d.conn.execute("SELECT COUNT(*) FROM events WHERE job_id = 2").fetchone()[0], 2)

    def test_events_survive_the_v4_table_copy_with_ids_intact(self):
        build(self.path, 3)
        before = snapshot(self.path)["events"]
        Database(self.path).close()
        self.assertEqual(snapshot(self.path)["events"], before)
        con = sqlite3.connect(self.path)
        try:  # the copy is renamed into place, not left beside the original
            names = {r[0] for r in con.execute("SELECT name FROM sqlite_master")}
        finally:
            con.close()
        self.assertNotIn("events_v4", names)
        self.assertIn("events_job", names)

    def test_a_failing_last_step_raises_and_leaves_the_database_as_it_was(self):
        build(self.path, SCHEMA_VERSION - 1)
        before = snapshot(self.path)
        # the step's first statement is valid, so a half-applied step would leave its table behind
        broken = SCHEMA[:-1] + ["CREATE TABLE half_applied (id INTEGER); ALTER TABLE jobs ADD COLUMN x TEXT; SELEC 1;"]
        with mock.patch.object(dbmod, "SCHEMA", broken), mock.patch.object(dbmod, "SCHEMA_VERSION", len(broken)):
            with self.assertRaises(sqlite3.OperationalError):
                Database(self.path)
        self.assertEqual(user_version(self.path), SCHEMA_VERSION - 1)
        self.assertEqual(snapshot(self.path), before)
        # the real schema still upgrades it afterwards
        with Database(self.path) as d:
            self.assertEqual(d.conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)

    def test_a_newer_database_is_refused_and_not_modified(self):
        build(self.path, SCHEMA_VERSION)
        con = sqlite3.connect(self.path)
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        con.close()
        before, rows = digest(self.path), snapshot(self.path)
        with self.assertRaisesRegex(RuntimeError, "newer JobLedger"):
            Database(self.path)
        self.assertEqual(digest(self.path), before)
        self.assertEqual(user_version(self.path), SCHEMA_VERSION + 1)
        self.assertEqual(snapshot(self.path), rows)


if __name__ == "__main__":
    unittest.main()
