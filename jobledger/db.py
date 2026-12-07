"""SQLite storage. One file, no server. The schema version lives in PRAGMA user_version."""
from __future__ import annotations

import os
import sqlite3
import stat
import threading

SCHEMA = [
    # version 1
    """
    CREATE TABLE jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company TEXT NOT NULL,
        title TEXT NOT NULL,
        location TEXT NOT NULL DEFAULT '',
        pay TEXT NOT NULL DEFAULT '',
        url TEXT NOT NULL DEFAULT '',
        posted_on TEXT NOT NULL DEFAULT '',
        description TEXT NOT NULL DEFAULT '',
        stage INTEGER NOT NULL DEFAULT 0 CHECK (stage BETWEEN 0 AND 4),
        max_stage INTEGER NOT NULL DEFAULT 0 CHECK (max_stage BETWEEN 0 AND 4),
        closed_reason TEXT CHECK (closed_reason IN ('rejected', 'withdrawn', 'ghosted')),
        follow_up_on TEXT,
        stage_changed_at REAL NOT NULL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    CREATE TABLE events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        at REAL NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('created', 'stage', 'note', 'closed', 'reopened', 'follow_up')),
        text TEXT NOT NULL
    );
    CREATE INDEX events_job ON events (job_id, at);
    """,
    # version 2: the resume, kept as the text the user pasted (one row)
    """
    CREATE TABLE resume (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        text TEXT NOT NULL,
        updated_at REAL NOT NULL
    );
    """,
    # version 3: people to remember, and an interview prep checklist, both per job
    """
    CREATE TABLE contacts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT '',
        email TEXT NOT NULL DEFAULT '',
        last_contacted_on TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX contacts_job ON contacts (job_id);
    CREATE TABLE prep_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        text TEXT NOT NULL,
        done INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
        position INTEGER NOT NULL
    );
    CREATE INDEX prep_job ON prep_items (job_id, position);
    """,
    # version 4: where a job came from, and scheduled interviews (local wall-clock time, "YYYY-MM-DDTHH:MM")
    """
    ALTER TABLE jobs ADD COLUMN source TEXT NOT NULL DEFAULT '';
    CREATE TABLE interviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        starts_at TEXT NOT NULL,
        minutes INTEGER NOT NULL DEFAULT 60 CHECK (minutes BETWEEN 5 AND 600),
        label TEXT NOT NULL DEFAULT '',
        place TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX interviews_job ON interviews (job_id, starts_at);
    CREATE TABLE events_v4 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        at REAL NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('created', 'stage', 'note', 'closed', 'reopened', 'follow_up', 'interview')),
        text TEXT NOT NULL
    );
    INSERT INTO events_v4 (id, job_id, at, kind, text) SELECT id, job_id, at, kind, text FROM events;
    DROP TABLE events;
    ALTER TABLE events_v4 RENAME TO events;
    CREATE INDEX events_job ON events (job_id, at);
    """,
    # version 5: the application date supplied by a spreadsheet
    "ALTER TABLE jobs ADD COLUMN applied_on TEXT NOT NULL DEFAULT '';",
]
SCHEMA_VERSION = len(SCHEMA)  # the version a new or upgraded database ends at


def private_db_files(path: str) -> list[str]:
    """Make the database file and its -wal and -shm files owner-only (0600). Returns the ones that had group or
    other access. POSIX only: Windows has no such modes, so nothing is done there."""
    if path == ":memory:" or os.name != "posix":
        return []
    loosened = []
    for p in (path, path + "-wal", path + "-shm"):
        try:
            m = stat.S_IMODE(os.stat(p).st_mode)
        except OSError:
            continue  # not created yet (or not ours to see)
        if m != 0o600:
            os.chmod(p, 0o600)
        if m & 0o077:
            loosened.append(p)
    return loosened


class Database:
    """A small wrapper that serializes access so the web server's threads can share one connection."""

    def __init__(self, path: str = ":memory:"):
        if path != ":memory:" and os.name == "posix" and not os.path.exists(path):
            try:  # create it owner-only before SQLite can create it with the default mode
                os.close(os.open(path, os.O_RDWR | os.O_CREAT, 0o600))
            except OSError:
                pass  # SQLite reports the real problem when it opens the file
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        try:
            self.conn.execute("PRAGMA foreign_keys = ON")
            self.version()  # refuse a newer app's file before WAL mode rewrites its header
            if path != ":memory:":
                self.conn.execute("PRAGMA journal_mode = WAL")
            self.migrate()
            private_db_files(path)  # the -wal and -shm files exist only once the database is in use
        except BaseException:
            self.conn.close()  # e.g. a database from a newer version: do not leave the file open
            raise

    def version(self) -> int:
        """The file's schema version; raises if a newer JobLedger wrote it."""
        with self.lock:
            v = self.conn.execute("PRAGMA user_version").fetchone()[0]
            if v > SCHEMA_VERSION:
                raise RuntimeError(f"Database is from a newer JobLedger (schema {v}). Update the app.")
            return v

    def migrate(self) -> None:
        with self.lock:
            v = self.version()
            for i in range(v, SCHEMA_VERSION):
                self.conn.executescript("BEGIN;" + SCHEMA[i] + f"PRAGMA user_version = {i + 1};COMMIT;")

    def close(self) -> None:
        with self.lock:
            self.conn.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
