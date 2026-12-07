"""All tracker rules live here, independent of HTTP. The clock is injected so tests can move time."""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import time
import unicodedata
import zoneinfo
from contextlib import contextmanager
from typing import Callable, Optional

from . import reminders

from . import matcher
from .db import Database
from .stages import CLOSED_REASONS, STAGES

DAY = 86400
RESUME_LIMIT = 40000
IMPORT_MAX_ROWS = 2000
IMPORT_MAX_BYTES = 2_000_000
DEFAULT_PREP = [
    "Re-read the posting and note three requirements to speak to",
    "Prepare a two-minute summary of your background",
    "Pick two or three stories that fit the main requirements",
    "Look up the company and the people you will meet",
    "Write down questions to ask them",
    "Plan how you will say you are returning to work after a break",
]
STALE_DAYS = 10  # a job in progress with no activity for this long needs a nudge
FIELD_LIMITS = {"company": 120, "title": 160, "location": 120, "pay": 80, "url": 500,
                "posted_on": 10, "applied_on": 10, "description": 60000, "source": 80}
EDITABLE = ("company", "title", "location", "pay", "url", "posted_on", "applied_on", "description", "source")
SOURCES = ("LinkedIn", "Indeed", "Company site", "Referral", "Recruiter", "Job board", "Other")  # suggestions; any text is allowed
STAGE_MOVE = re.compile(r"^Moved from (\w+) to (\w+)\.$")
# The words a close writes into the job's history. Never the stored key: the timeline is read by the
# person, and the key itself is only written to a CSV status cell. The twin of CLOSED_TEXT /
# closeEventText in src/engine/local.ts (Issue #294); change the two together.
CLOSED_EVENT_TEXT = {"rejected": "Rejected.", "withdrawn": "Withdrew the application.", "ghosted": "No response."}
CONTACT_COLS = ("id", "name", "role", "email", "last_contacted_on")
# Change this table together with CSV_HEADER_ALIASES in src/engine/local.ts.
# Canonical headers pass through as written.
CSV_HEADER_ALIASES = {
    "employer": "company", "organization": "company", "organisation": "company",
    "job_title": "title", "position": "title", "role": "title",
    "link": "url", "job_url": "url", "posting_url": "url", "job_link": "url",
    "date_applied": "applied_on", "applied_date": "applied_on", "application_date": "applied_on",
    "city": "location",
    "salary": "pay", "compensation": "pay",
    "found_via": "source", "where_found": "source",
    "follow_up": "follow_up_on", "next_step_date": "follow_up_on",
}
# Issue #139: the column names a reader sees in their spreadsheet, so a rejected import names
# the one cell to fix. A blank stage cell means Saved; anything else is named, never guessed at.
IMPORT_LABELS = {"company": "Company", "title": "Title", "location": "Location", "pay": "Pay", "url": "URL",
                 "posted_on": "Posted on", "applied_on": "Date Applied", "description": "Description", "source": "Source",
                 "stage": "Stage", "status": "Status", "follow_up_on": "Follow up on"}


class ValidationError(ValueError):
    pass


class NotFound(KeyError):
    pass


def _clean(field: str, value) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be text")
    value = value.strip()
    if len(value) > FIELD_LIMITS[field]:
        raise ValidationError(f"{field} is too long (limit {FIELD_LIMITS[field]} characters)")
    if field in ("company", "title") and not value:
        raise ValidationError(f"{field} is required")
    if field == "url" and value and not value.lower().startswith(("http://", "https://")):
        raise ValidationError("url must start with http:// or https://")
    if field in ("posted_on", "applied_on") and value:
        day = _date(value, field)
        if field == "applied_on" and day.isoformat() != value:
            raise ValidationError(f"{field} must be a date like 2026-10-24")
    return value


def _date(value: str, field: str) -> dt.date:
    """A real calendar day whose year is 2000-2100, so a typo like 0026-12-04 (meant 2062-12-04) is
    refused instead of saved as overdue forever and written into a nonsense calendar event (Issue
    #541). Interviews refuse years outside the same range in _interview_fields, ahead of this call.
    The twin of isDate in src/engine/local.ts; change the two together."""
    try:
        day = dt.date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{field} must be a date like 2026-10-24") from None
    if not 2000 <= day.year <= 2100:
        raise ValidationError(f"{field} must be a date like 2026-10-24")
    return day


def _column_message(field: str, error: Exception) -> str:
    """A row's field error, worded with its column name: "Company is required", not "company is required"."""
    text = str(error)
    rest = text[len(field) + 1:] if text.startswith(field + " ") else text
    return f"{IMPORT_LABELS.get(field, field)} {rest}"


def _search_fold(text: str) -> str:
    """The one way both search engines normalise text (Issue #469): Unicode NFKD, strip combining marks,
    then case fold — so 'zoe' finds 'Zoë', 'cafe' finds 'Café Group' and 'strasse' finds 'Straße'. The twin
    of searchFold in src/engine/local.ts; change the two together. Case folding is Python's str.casefold(),
    which turns ß into ss, matching the phone engine's lower-then-ß expansion."""
    decomposed = unicodedata.normalize("NFKD", text)
    unmarked = "".join(ch for ch in decomposed if not unicodedata.category(ch).startswith("M"))
    return unmarked.casefold()


class Tracker:
    def __init__(self, db: Database, clock: Callable[[], float] = time.time, stale_days: int = STALE_DAYS,
                 tz: Optional[dt.tzinfo] = None):
        """tz decides what "today" is for follow-up dates. None means this computer's own time zone."""
        self.db, self.clock, self.stale_days, self.tz = db, clock, stale_days, tz

    # ---- helpers
    def _today(self) -> dt.date:
        return dt.datetime.fromtimestamp(self.clock(), self.tz).date()

    def _event(self, job_id: int, kind: str, text: str) -> None:
        self.db.conn.execute("INSERT INTO events (job_id, at, kind, text) VALUES (?, ?, ?, ?)", (job_id, self.clock(), kind, text))

    def _row(self, job_id: int):
        r = self.db.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if r is None:
            raise NotFound("No such job")
        return r

    @staticmethod
    def _check_stage(stage) -> int:
        """The one rule for a stage value, so every caller rejects the same things with the same message."""
        if not isinstance(stage, int) or isinstance(stage, bool) or not 0 <= stage <= 4:
            raise ValidationError("stage must be a number from 0 to 4")
        return stage

    def _view(self, r, last_at: Optional[float] = None) -> dict:
        now = self.clock()
        if last_at is None:
            row = self.db.conn.execute("SELECT MAX(at) FROM events WHERE job_id = ?", (r["id"],)).fetchone()
            last_at = row[0] or r["created_at"]
        closed = r["closed_reason"] is not None
        idle_days = int((now - last_at) // DAY)
        due, remind = False, None
        nxt = self._next_interview(r["id"]) if not closed else None
        if nxt and not r["follow_up_on"]:
            pass  # an interview is coming up, so there is nothing to chase
        elif not closed and r["stage"] != 4:
            if r["follow_up_on"]:
                remind = r["follow_up_on"]
                due = dt.date.fromisoformat(r["follow_up_on"]) <= self._today()
            elif r["stage"] in (1, 2, 3):
                due = idle_days >= self.stale_days
                # the day the idle nudge will fire if nothing happens before then
                remind = dt.datetime.fromtimestamp(last_at + self.stale_days * DAY, self.tz).date().isoformat()
        return {
            "id": r["id"], "company": r["company"], "title": r["title"], "location": r["location"], "pay": r["pay"],
            "url": r["url"], "posted_on": r["posted_on"], "applied_on": r["applied_on"], "description": r["description"], "source": r["source"],
            "stage": r["stage"], "stage_name": STAGES[r["stage"]], "max_stage": r["max_stage"],
            "closed_reason": r["closed_reason"], "follow_up_on": r["follow_up_on"],
            "reminder_on": remind, "reminder_is_nudge": bool(remind) and not r["follow_up_on"], "next_interview": nxt,
            "days_in_stage": int((now - r["stage_changed_at"]) // DAY), "idle_days": idle_days, "follow_up_due": due,
            "created_at": r["created_at"], "updated_at": r["updated_at"],
        }

    def _touch(self, job_id: int) -> None:
        self.db.conn.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (self.clock(), job_id))

    @contextmanager
    def _atomic(self):
        """A write and its event commit together or not at all (issue #1166). Joins a transaction the caller
        already opened, as update_job does when it calls move, so nothing BEGINs twice."""
        c = self.db.conn
        if c.in_transaction:
            yield
            return
        c.execute("BEGIN")
        try:
            yield
        except BaseException:
            c.execute("ROLLBACK")
            raise
        c.execute("COMMIT")

    # ---- jobs
    def add_job(self, data: dict) -> dict:
        vals = {f: _clean(f, data.get(f)) for f in EDITABLE}
        stage = data.get("stage", 0)
        if not isinstance(stage, int) or isinstance(stage, bool) or stage not in (0, 1):
            raise ValidationError("A new job starts as Saved or Applied")
        follow = self._follow(data.get("follow_up_on"))
        now = self.clock()
        with self.db.lock:
            c = self.db.conn
            c.execute("BEGIN")
            try:
                cur = c.execute(
                    f"INSERT INTO jobs ({', '.join(EDITABLE)}, stage, max_stage, follow_up_on, stage_changed_at, created_at, updated_at)"
                    f" VALUES ({', '.join('?' * (len(EDITABLE) + 6))})",
                    (*[vals[f] for f in EDITABLE], stage, stage, follow, now, now, now),
                )
                jid = cur.lastrowid
                self._event(jid, "created", "Saved the posting." if stage == 0 else "Applied.")
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise
        return self.get_job(jid)

    @staticmethod
    def _follow(v) -> Optional[str]:
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise ValidationError("follow_up_on must be a date like 2026-10-24")
        _date(v, "follow_up_on")
        return v

    def get_job(self, job_id: int) -> dict:
        with self.db.lock:
            out = self._view(self._row(job_id))
            ev = self.db.conn.execute("SELECT id, at, kind, text FROM events WHERE job_id = ? ORDER BY at DESC, id DESC", (job_id,)).fetchall()
            out["events"] = [dict(e) for e in ev]
            out["contacts"] = [dict(r) for r in self.db.conn.execute("SELECT id, name, role, email, last_contacted_on FROM contacts WHERE job_id = ? ORDER BY id", (job_id,))]
            out["prep"] = [dict(r) | {"done": bool(r["done"])} for r in self.db.conn.execute("SELECT id, text, done FROM prep_items WHERE job_id = ? ORDER BY position, id", (job_id,))]
            out["calendar_link"] = reminders.google_link(out, self.clock(), self.tz)
            out["interviews"] = [self._interview_view(dict(r), out) for r in self.db.conn.execute(
                "SELECT id, starts_at, minutes, label, place FROM interviews WHERE job_id = ? ORDER BY starts_at, id", (job_id,))]
            return out

    def calendar(self, job_id: Optional[int] = None, tz_name: Optional[str] = None) -> str:
        """An .ics file with the follow-up reminder for one job, or for every open job that has one.
        tz_name is the viewer's zone (e.g. "America/New_York"); with it, times are written in UTC so every
        calendar app places them correctly. Without it they fall back to this server's zone, if set."""
        zone = self.tz
        if tz_name:
            try:
                zone = zoneinfo.ZoneInfo(tz_name)
            except (zoneinfo.ZoneInfoNotFoundError, ValueError):
                raise ValidationError("Unknown time zone") from None
        with self.db.lock:
            if job_id is not None:
                job = self.get_job(job_id)
                interviews = [i for i in self.upcoming_interviews(days=3650) if i["job_id"] == job_id]
                jobs = [job] if job["reminder_on"] else []
                if not jobs and not interviews:
                    raise ValidationError("This job has no follow-up or upcoming interview to remind you about")
            else:
                jobs = [self.get_job(j["id"]) for j in self.list_jobs() if j["reminder_on"]]
                interviews = self.upcoming_interviews(days=3650)
        return reminders.ics(jobs, self.clock(), interviews, zone)

    # ---- interviews
    def _next_interview(self, job_id: int) -> Optional[str]:
        """Start of the job's next interview that has not ended yet, as local "YYYY-MM-DDTHH:MM"."""
        now = self._now_local()
        for r in self.db.conn.execute("SELECT starts_at, minutes FROM interviews WHERE job_id = ? AND starts_at >= ? ORDER BY starts_at",
                                      (job_id, (now - dt.timedelta(hours=10)).strftime("%Y-%m-%dT%H:%M"))):
            if dt.datetime.fromisoformat(r["starts_at"]) + dt.timedelta(minutes=r["minutes"]) >= now:
                return r["starts_at"]
        return None

    def _now_local(self) -> dt.datetime:
        return dt.datetime.fromtimestamp(self.clock(), self.tz).replace(tzinfo=None)

    @staticmethod
    def _interview_fields(d, partial: bool = False) -> dict:
        if not isinstance(d, dict):
            raise ValidationError("Expected an object")
        out = {}
        if "starts_at" in d or not partial:
            v = d.get("starts_at")
            if not isinstance(v, str):
                raise ValidationError("Give the interview a date and time")
            try:
                when = dt.datetime.fromisoformat(v.strip())
            except ValueError:
                raise ValidationError("starts_at must be a date and time like 2026-10-24T14:30") from None
            if when.tzinfo is not None or not 2000 <= when.year <= 2100:
                raise ValidationError("starts_at must be a local date and time like 2026-10-24T14:30")
            out["starts_at"] = when.strftime("%Y-%m-%dT%H:%M")
        if "minutes" in d:
            m = d["minutes"]
            if isinstance(m, bool) or not isinstance(m, int) or not 5 <= m <= 600:
                raise ValidationError("minutes must be a whole number from 5 to 600")
            out["minutes"] = m
        for k, limit in (("label", 120), ("place", 300)):
            if k in d:
                v = d[k] if d[k] is not None else ""
                if not isinstance(v, str):
                    raise ValidationError(f"{k} must be text")
                if len(v.strip()) > limit:
                    raise ValidationError(f"{k} is too long (limit {limit} characters)")
                out[k] = v.strip()
        return out

    def _interview_view(self, r: dict, job: dict) -> dict:
        r["past"] = dt.datetime.fromisoformat(r["starts_at"]) + dt.timedelta(minutes=r["minutes"]) < self._now_local()
        r["calendar_link"] = reminders.interview_link(r, job)
        return r

    @staticmethod
    def _when(starts_at: str) -> str:
        t = dt.datetime.fromisoformat(starts_at)
        return f"{t:%a %b} {t.day}, {t:%I:%M %p}".replace(" 0", " ")

    def add_interview(self, job_id: int, d) -> dict:
        f = self._interview_fields(d)
        with self.db.lock:
            self._row(job_id)
            self.db.conn.execute("INSERT INTO interviews (job_id, starts_at, minutes, label, place) VALUES (?, ?, ?, ?, ?)",
                                 (job_id, f["starts_at"], f.get("minutes", 60), f.get("label", ""), f.get("place", "")))
            what = f.get("label") or "Interview"
            self._event(job_id, "interview", f"{what} scheduled for {self._when(f['starts_at'])}.")
            self._touch(job_id)
            return self.get_job(job_id)

    def update_interview(self, job_id: int, interview_id: int, d) -> dict:
        f = self._interview_fields(d, partial=True)
        with self.db.lock:
            if not self.db.conn.execute("SELECT 1 FROM interviews WHERE id = ? AND job_id = ?", (interview_id, job_id)).fetchone():
                raise NotFound("No such interview")
            for k, v in f.items():
                self.db.conn.execute(f"UPDATE interviews SET {k} = ? WHERE id = ?", (v, interview_id))
            if "starts_at" in f:
                self._event(job_id, "interview", f"Interview moved to {self._when(f['starts_at'])}.")
            self._touch(job_id)
            return self.get_job(job_id)

    def delete_interview(self, job_id: int, interview_id: int) -> dict:
        with self.db.lock:
            r = self.db.conn.execute("SELECT starts_at, label FROM interviews WHERE id = ? AND job_id = ?", (interview_id, job_id)).fetchone()
            if not r:
                raise NotFound("No such interview")
            self.db.conn.execute("DELETE FROM interviews WHERE id = ?", (interview_id,))
            self._event(job_id, "interview", f"{r['label'] or 'Interview'} on {self._when(r['starts_at'])} removed.")
            self._touch(job_id)
            return self.get_job(job_id)

    def upcoming_interviews(self, days: int = 14) -> list[dict]:
        """Interviews for open jobs that have not ended yet and start within the next `days` days, soonest first.
        Each carries its job's prep checklist count (prep_done of prep_total); the twin of upcoming() in src/engine/local.ts."""
        now = self._now_local()
        until = (now + dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")
        with self.db.lock:
            rows = self.db.conn.execute(
                "SELECT i.id, i.job_id, i.starts_at, i.minutes, i.label, i.place, j.company, j.title, j.url, j.stage,"
                " (SELECT COUNT(*) FROM prep_items p WHERE p.job_id = i.job_id AND p.done) AS prep_done,"
                " (SELECT COUNT(*) FROM prep_items p WHERE p.job_id = i.job_id) AS prep_total"
                " FROM interviews i JOIN jobs j ON j.id = i.job_id WHERE j.closed_reason IS NULL AND i.starts_at <= ?"
                " ORDER BY i.starts_at, i.id", (until,)).fetchall()
        out = []
        for r in rows:
            r = dict(r)
            if dt.datetime.fromisoformat(r["starts_at"]) + dt.timedelta(minutes=r["minutes"]) < now:
                continue
            job = {"company": r["company"], "title": r["title"], "url": r["url"], "contacts": []}
            r["calendar_link"] = reminders.interview_link(r, job)
            out.append(r)
        return out

    def list_jobs(self, include_closed: bool = False) -> list[dict]:
        with self.db.lock:
            rows = self.db.conn.execute(
                "SELECT j.*, (SELECT MAX(at) FROM events e WHERE e.job_id = j.id) AS last_at FROM jobs j"
                + ("" if include_closed else " WHERE closed_reason IS NULL")
                + " ORDER BY stage, stage_changed_at DESC, id DESC"
            ).fetchall()
            jobs = [self._view(r, r["last_at"] or r["created_at"]) for r in rows]
            # The board card offers the two most frequent maintenance taps (Issue #46), and the contact one
            # is only there for a job that has someone on it — so listed jobs carry their people, oldest
            # first, in the same shape get_job returns. One query for the whole board, not one per job.
            people: dict[int, list[dict]] = {}
            for c in self.db.conn.execute(f"SELECT {', '.join(CONTACT_COLS)}, job_id FROM contacts ORDER BY id"):
                people.setdefault(c["job_id"], []).append({k: c[k] for k in CONTACT_COLS})
            for jb in jobs:
                jb["contacts"] = people.get(jb["id"], [])
            return jobs

    def search(self, query) -> list[int]:
        """Ids of jobs (open or closed) where every word of the query appears inside one field: the job's own
        fields, one of its notes, one contact or one interview. Different words may sit in different fields,
        but no word is matched across the boundary between two fields. Folding ignores accents and case on
        both engines (Issue #469): NFKD, combining marks stripped, then case fold (the twin of searchFold in
        src/engine/local.ts)."""
        if not isinstance(query, str) or len(query) > 200:
            raise ValidationError("Search for up to 200 characters")
        words = _search_fold(query).split()
        if not words:
            return []
        with self.db.lock:
            jobs = self.db.conn.execute(
                "SELECT id, company, title, location, pay, description, source FROM jobs ORDER BY id"
            ).fetchall()
            notes = self._group_by_job("SELECT job_id, text AS f FROM events WHERE kind = 'note'")
            people = self._group_by_job("SELECT job_id, name || ' ' || role || ' ' || email AS f FROM contacts")
            meetings = self._group_by_job("SELECT job_id, label || ' ' || place AS f FROM interviews")
        found = []
        for r in jobs:
            fields = [r[k] for k in ("company", "title", "location", "pay", "description", "source")]
            fields += notes.get(r["id"], []) + people.get(r["id"], []) + meetings.get(r["id"], [])
            folded = [_search_fold(f) for f in fields]
            if all(any(w in f for f in folded) for w in words):
                found.append(r["id"])
        return found

    def _group_by_job(self, sql: str) -> dict[int, list[str]]:
        """Rows of `SELECT job_id, f ...` as {job_id: [f, ...]}, one value per row, in id order. Each value is
        one search field, so a word is never matched across two of them."""
        groups: dict[int, list[str]] = {}
        for row in self.db.conn.execute(sql + " ORDER BY id"):
            groups.setdefault(row["job_id"], []).append(row["f"])
        return groups

    def update_job(self, job_id: int, patch: dict) -> dict:
        if not isinstance(patch, dict):
            raise ValidationError("Expected an object")
        with self.db.lock:
            self._row(job_id)
            # Every value is checked before the first write, so a PATCH with a good company and a bad
            # stage is refused whole: the job is left exactly as it was, never half-updated.
            vals = {f: _clean(f, patch[f]) for f in EDITABLE if f in patch}
            follow = self._follow(patch["follow_up_on"]) if "follow_up_on" in patch else None
            if "stage" in patch:
                self._check_stage(patch["stage"])
            c = self.db.conn
            c.execute("BEGIN")
            try:
                sets, args = [f"{f} = ?" for f in vals], list(vals.values())
                if "follow_up_on" in patch:
                    sets.append("follow_up_on = ?")
                    args.append(follow)
                if sets:
                    sets.append("updated_at = ?")
                    args += [self.clock(), job_id]
                    c.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id = ?", args)
                    if "follow_up_on" in patch:
                        self._event(job_id, "follow_up", f"Follow-up set for {follow}." if follow else "Follow-up date cleared.")
                if "stage" in patch:
                    self.move(job_id, patch["stage"])
                out = self.get_job(job_id)
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise
        return out

    def move(self, job_id: int, stage) -> dict:
        self._check_stage(stage)
        with self.db.lock:
            r = self._row(job_id)
            if r["stage"] == stage and r["closed_reason"] is None:
                return self.get_job(job_id)
            with self._atomic():
                now = self.clock()
                # Issue #472: a reopen that lands on a follow-up date already gone by would bring the job
                # back overdue for a moment the person no longer meant. The date is dropped as the job is
                # reopened — only when it is before today; a date for today or later is kept as set. The
                # idle nudge then takes over as for any open job in that stage. The twin of Engine.move in
                # src/engine/local.ts; change the two together.
                cleared = None
                if r["closed_reason"] is not None and r["follow_up_on"] and r["follow_up_on"] < self._today().isoformat():
                    cleared = r["follow_up_on"]
                drop = "follow_up_on = NULL, " if cleared else ""
                # Issue #448: reopen() calls move with the job's own stage, so this branch also runs for a
                # plain reopen. days_in_stage counts from the last real stage change, so it only restarts
                # when a move lands on a different stage; a reopen at the same stage just clears the
                # closed reason. max_stage is the furthest the job ever reached, never lowered by either
                # path. The twin of Engine.move in src/engine/local.ts; change the two together.
                if r["stage"] != stage:
                    self.db.conn.execute(
                        f"UPDATE jobs SET {drop}stage = ?, max_stage = MAX(max_stage, ?), closed_reason = NULL, stage_changed_at = ?, updated_at = ? WHERE id = ?",
                        (stage, stage, now, now, job_id),
                    )
                else:
                    self.db.conn.execute(
                        f"UPDATE jobs SET {drop}closed_reason = NULL, updated_at = ? WHERE id = ?", (now, job_id),
                    )
                if r["closed_reason"] is not None:
                    line = f"Reopened at {STAGES[stage]}."
                    if cleared:
                        day = dt.date.fromisoformat(cleared)
                        line = f"Reopened at {STAGES[stage]}. Old follow-up date ({day.day} {day:%b}) cleared."
                    self._event(job_id, "reopened", line)
                else:
                    self._event(job_id, "stage", f"Moved from {STAGES[r['stage']]} to {STAGES[stage]}.")
                return self.get_job(job_id)

    def close(self, job_id: int, reason: str) -> dict:
        if reason not in CLOSED_REASONS:
            raise ValidationError("reason must be rejected, withdrawn or ghosted")
        with self.db.lock:
            r = self._row(job_id)
            if r["closed_reason"] == reason:
                return self.get_job(job_id)
            with self._atomic():
                self.db.conn.execute("UPDATE jobs SET closed_reason = ?, updated_at = ? WHERE id = ?", (reason, self.clock(), job_id))
                self._event(job_id, "closed", CLOSED_EVENT_TEXT[reason])
                return self.get_job(job_id)

    def reopen(self, job_id: int) -> dict:
        with self.db.lock:
            r = self._row(job_id)
            if r["closed_reason"] is None:
                return self.get_job(job_id)
            return self.move(job_id, r["stage"])

    def add_note(self, job_id: int, text) -> dict:
        if not isinstance(text, str) or not text.strip():
            raise ValidationError("A note cannot be empty")
        if len(text) > 2000:
            raise ValidationError("A note can be up to 2000 characters")
        with self.db.lock:
            self._row(job_id)
            with self._atomic():
                self._event(job_id, "note", text.strip())
                self._touch(job_id)
                return self.get_job(job_id)

    def delete_job(self, job_id: int) -> None:
        with self.db.lock:
            self._row(job_id)
            self.db.conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))

    # ---- summaries
    def pulse(self) -> dict:
        with self.db.lock:
            jobs = self.list_jobs(include_closed=True)
        active = [j for j in jobs if j["closed_reason"] is None]
        reached = [sum(1 for j in jobs if j["max_stage"] >= i) for i in range(5)]
        applied = reached[1]
        closed = {r: sum(1 for j in jobs if j["closed_reason"] == r) for r in CLOSED_REASONS}
        # The follow-ups due, most overdue first (each job's own follow-up date, or the day its idle
        # nudge fired); sorted() is stable, so jobs due the same day keep their order. The twin of
        # dueSoonestFirst in src/engine/local.ts; change the two together.
        due = sorted((j for j in active if j["follow_up_due"]),
                     key=lambda j: j["follow_up_on"] or j["reminder_on"] or "")
        in_flight = [j for j in active if j["stage"] > 0]
        return {
            "active": len(active), "total": len(jobs), "reached": reached, "closed": closed,
            "reached_screen_pct": round(reached[2] / applied * 100) if applied else None,
            "avg_days_in_stage": round(sum(j["days_in_stage"] for j in active) / len(active)) if active else None,
            "in_flight": len(in_flight),
            "follow_ups_due": [{"id": j["id"], "company": j["company"], "title": j["title"], "stage_name": j["stage_name"], "days_in_stage": j["days_in_stage"], "idle_days": j["idle_days"], "follow_up_on": j["follow_up_on"]} for j in due],
            "stale_days": self.stale_days,
            "week_line": self._week_line(len(due)),
            **self._response_stats(jobs),
            "upcoming_interviews": self.upcoming_interviews(),
        }

    def _week_line(self, due_count: int) -> str:
        """Issue #1285: the one-sentence summary the Pulse opens with. Built from jobs applied in the
        current week (Monday..Sunday in this server's zone), jobs that moved to a later stage this
        week, interviews scheduled to start this week, and the number of follow-ups now due. Zero
        counts are dropped from the sentence so a quiet board reads "Nothing yet this week." never
        "0 applied" — and never a percentage (a percentage of one is meaningless and one is never
        what a person needs first). The twin of Engine.pulse's week_line in src/engine/local.ts;
        change the two together."""
        today = self._today()
        week_start = today - dt.timedelta(days=today.weekday())
        week_end = week_start + dt.timedelta(days=7)  # exclusive

        def in_week(t: float) -> bool:
            d = dt.datetime.fromtimestamp(t, self.tz).date()
            return week_start <= d < week_end

        with self.db.lock:
            evs = self.db.conn.execute("SELECT job_id, at, kind, text FROM events ORDER BY at, id").fetchall()
            ivs = self.db.conn.execute("SELECT starts_at FROM interviews").fetchall()
        idx = {n: i for i, n in enumerate(STAGES)}
        first_applied: dict[int, float] = {}
        moved: set[int] = set()
        for e in evs:
            if e["kind"] == "stage":
                m = STAGE_MOVE.match(e["text"])
                if m:
                    to, frm = idx.get(m.group(2), 0), idx.get(m.group(1), 0)
                    if to >= 1 and e["job_id"] not in first_applied:
                        first_applied[e["job_id"]] = e["at"]
                    if in_week(e["at"]) and to > frm:
                        moved.add(e["job_id"])
            elif e["kind"] == "created" and e["text"] == "Applied.":
                if e["job_id"] not in first_applied:
                    first_applied[e["job_id"]] = e["at"]
        applied = sum(1 for t in first_applied.values() if in_week(t))
        interviews = 0
        for r in ivs:
            d = dt.datetime.fromisoformat(r["starts_at"]).date()
            if week_start <= d < week_end:
                interviews += 1

        parts: list[str] = []
        if applied:
            parts.append(f"{applied} applied")
        if moved:
            parts.append(f"{len(moved)} moved forward")
        if interviews:
            parts.append(f"{interviews} interview{'' if interviews == 1 else 's'}")
        if due_count:
            parts.append(f"{due_count} follow-up{'' if due_count == 1 else 's'} due")
        if not parts:
            return "Nothing yet this week."
        return "This week: " + ", ".join(parts) + "."

    def _response_stats(self, jobs: list[dict]) -> dict:
        """When each job was applied to and when it first heard back, worked out from its history.

        Applied: the job was created at Applied, or first moved to Applied or beyond.
        Heard back: after applying, it first moved to Screen or beyond, or was closed as rejected.
        """
        idx = {n: i for i, n in enumerate(STAGES)}
        with self.db.lock:
            evs = self.db.conn.execute("SELECT job_id, at, kind, text FROM events ORDER BY at, id").fetchall()
        applied, heard = {}, {}
        for e in evs:
            j = e["job_id"]
            if j not in applied:
                if e["kind"] == "created" and e["text"] == "Applied.":
                    applied[j] = e["at"]
                elif e["kind"] == "stage":
                    m = STAGE_MOVE.match(e["text"])
                    if m and idx.get(m.group(2), 0) >= 1:
                        applied[j] = e["at"]
                        if idx.get(m.group(2), 0) >= 2:  # moved straight from Saved to Screen or later
                            heard[j] = e["at"]
                continue
            if j in heard:
                continue
            if e["kind"] == "stage":
                m = STAGE_MOVE.match(e["text"])
                if m and idx.get(m.group(2), 0) >= 2:
                    heard[j] = e["at"]
            elif e["kind"] == "closed" and e["text"] == "Rejected.":
                heard[j] = e["at"]
        by_id = {j["id"]: j for j in jobs}
        applied = {j: t for j, t in applied.items() if j in by_id}
        waits = sorted((heard[j] - applied[j]) / DAY for j in applied if j in heard)
        median = None
        if waits:
            mid = len(waits) // 2
            median = round(waits[mid] if len(waits) % 2 else (waits[mid - 1] + waits[mid]) / 2)

        # applications per week for the last 8 weeks, weeks starting on Monday in the user's time zone
        today = self._today()
        start = today - dt.timedelta(days=today.weekday() + 7 * 7)
        weeks = [{"week_of": (start + dt.timedelta(weeks=i)).isoformat(), "applied": 0} for i in range(8)]
        for t in applied.values():
            d = dt.datetime.fromtimestamp(t, self.tz).date()
            i = (d - start).days // 7
            if 0 <= i < 8:
                weeks[i]["applied"] += 1

        # Issue #540: group by the trimmed, folded source, but show the spelling the most applied jobs
        # use (ties: earliest job id), so 'LinkedIn', 'linkedin' and ' LINKEDIN ' are one row.
        sources: dict[str, dict] = {}
        for j in applied:
            source = (by_id[j]["source"] or "").strip() or "Not set"
            key = _search_fold(source)
            row = sources.setdefault(key, {"applied": 0, "heard_back": 0, "spellings": {}})
            row["applied"] += 1
            row["heard_back"] += j in heard
            spell = row["spellings"].get(source)
            if spell is None:
                row["spellings"][source] = {"count": 1, "first": j}
            else:
                spell["count"] += 1
                spell["first"] = min(spell["first"], j)
        by_source = []
        for row in sources.values():
            source = max(row["spellings"].items(), key=lambda item: (item[1]["count"], -item[1]["first"]))[0]
            by_source.append({"source": source, "applied": row["applied"], "heard_back": row["heard_back"]})
        return {
            "applied_total": len(applied),
            "heard_back": sum(1 for j in applied if j in heard),
            "response_rate_pct": round(sum(1 for j in applied if j in heard) / len(applied) * 100) if applied else None,
            "median_days_to_reply": median,
            "weekly_applied": weeks,
            "by_source": sorted(by_source, key=lambda r: (-r["applied"], r["source"] == "Not set", r["source"])),
        }

    # ---- contacts
    @staticmethod
    def _contact_fields(d, partial: bool = False) -> dict:
        if not isinstance(d, dict):
            raise ValidationError("Expected an object")
        out = {}
        for k, limit in (("name", 120), ("role", 120), ("email", 200), ("last_contacted_on", 10)):
            if k not in d:
                if k == "name" and not partial:
                    raise ValidationError("A contact needs a name")
                continue
            v = d[k] if d[k] is not None else ""
            if not isinstance(v, str):
                raise ValidationError(f"{k} must be text")
            v = v.strip()
            if len(v) > limit:
                raise ValidationError(f"{k} is too long (limit {limit} characters)")
            if k == "name" and not v:
                raise ValidationError("A contact needs a name")
            if k == "email" and v and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
                raise ValidationError("That email address does not look right")
            if k == "last_contacted_on" and v:
                _date(v, "last_contacted_on")
            out[k] = v
        return out

    def add_contact(self, job_id: int, d) -> dict:
        f = self._contact_fields(d)
        with self.db.lock:
            self._row(job_id)
            if f.get("email"):
                duplicate = self.db.conn.execute(
                    "SELECT id, name FROM contacts WHERE job_id = ? AND lower(trim(email)) = lower(?) ORDER BY id LIMIT 1",
                    (job_id, f["email"]),
                ).fetchone()
                if duplicate:
                    result = self.get_job(job_id)
                    result["duplicate_contact"] = {"id": duplicate["id"], "name": duplicate["name"]}
                    return result
            with self._atomic():
                self.db.conn.execute("INSERT INTO contacts (job_id, name, role, email, last_contacted_on) VALUES (?, ?, ?, ?, ?)",
                                     (job_id, f["name"], f.get("role", ""), f.get("email", ""), f.get("last_contacted_on", "")))
                self._touch(job_id)
                return self.get_job(job_id)

    def update_contact(self, job_id: int, contact_id: int, d) -> dict:
        f = self._contact_fields(d, partial=True)
        with self.db.lock:
            if not self.db.conn.execute("SELECT 1 FROM contacts WHERE id = ? AND job_id = ?", (contact_id, job_id)).fetchone():
                raise NotFound("No such contact")
            # Issue #483: editing an email to one another contact on the same job already uses would
            # leave two rows for one person. Refuse it whole, before any write, with the same words
            # the phone engine (Engine, /contacts/:id PATCH) answers; keeping the contact's own email
            # or clearing it still goes through. The twin of that route in src/engine/local.ts.
            if f.get("email"):
                duplicate = self.db.conn.execute(
                    "SELECT name FROM contacts WHERE job_id = ? AND id != ? AND lower(trim(email)) = lower(?) ORDER BY id LIMIT 1",
                    (job_id, contact_id, f["email"]),
                ).fetchone()
                if duplicate:
                    raise ValidationError(f"That email is already on {duplicate['name']}")
            with self._atomic():
                for k, v in f.items():
                    self.db.conn.execute(f"UPDATE contacts SET {k} = ? WHERE id = ?", (v, contact_id))
                self._touch(job_id)
                return self.get_job(job_id)

    def delete_contact(self, job_id: int, contact_id: int) -> dict:
        with self.db.lock:
            cur = self.db.conn.execute("DELETE FROM contacts WHERE id = ? AND job_id = ?", (contact_id, job_id))
            if cur.rowcount == 0:
                raise NotFound("No such contact")
            return self.get_job(job_id)

    # ---- interview prep checklist
    def add_prep(self, job_id: int, text) -> dict:
        if not isinstance(text, str) or not text.strip():
            raise ValidationError("A checklist item cannot be empty")
        if len(text.strip()) > 200:
            raise ValidationError("A checklist item can be up to 200 characters")
        with self.db.lock:
            self._row(job_id)
            pos = self.db.conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM prep_items WHERE job_id = ?", (job_id,)).fetchone()[0]
            self.db.conn.execute("INSERT INTO prep_items (job_id, text, done, position) VALUES (?, ?, 0, ?)", (job_id, text.strip(), pos))
            return self.get_job(job_id)

    def add_default_prep(self, job_id: int) -> dict:
        with self.db.lock:
            self._row(job_id)
            have = {r[0] for r in self.db.conn.execute("SELECT text FROM prep_items WHERE job_id = ?", (job_id,))}
            for t in DEFAULT_PREP:
                if t not in have:
                    self.add_prep(job_id, t)
            return self.get_job(job_id)

    def set_prep_done(self, job_id: int, item_id: int, done) -> dict:
        if not isinstance(done, bool):
            raise ValidationError("done must be true or false")
        with self.db.lock:
            cur = self.db.conn.execute("UPDATE prep_items SET done = ? WHERE id = ? AND job_id = ?", (int(done), item_id, job_id))
            if cur.rowcount == 0:
                raise NotFound("No such checklist item")
            return self.get_job(job_id)

    def delete_prep(self, job_id: int, item_id: int) -> dict:
        with self.db.lock:
            cur = self.db.conn.execute("DELETE FROM prep_items WHERE id = ? AND job_id = ?", (item_id, job_id))
            if cur.rowcount == 0:
                raise NotFound("No such checklist item")
            return self.get_job(job_id)

    # ---- CSV import
    def import_csv(self, text) -> dict:
        """Adds jobs from a spreadsheet. Understands this app's own export and simple company/title sheets. All or nothing."""
        if not isinstance(text, str) or not text.strip():
            raise ValidationError("The file is empty")
        if len(text.encode("utf-8", "ignore")) > IMPORT_MAX_BYTES:
            raise ValidationError("The file is too large")
        text = text.lstrip("\ufeff")
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ValidationError("The file has no header row")
        headers = {re.sub(r"[ -]+", "_", h.strip().lower()): h for h in reader.fieldnames if h}
        columns = {}
        for name, header in headers.items():
            field = CSV_HEADER_ALIASES.get(name, name)
            if name == field or field not in columns:
                columns[field] = header
        if "company" not in columns or "title" not in columns:
            raise ValidationError("The first row must include company and title columns")
        rows = []
        stage_names = [s.lower() for s in STAGES]
        for n, raw in enumerate(reader, start=2):
            if n - 1 > IMPORT_MAX_ROWS:
                raise ValidationError(f"Too many rows (limit {IMPORT_MAX_ROWS})")
            r = {field: _csv_unsafe((raw[header] or "").strip()) for field, header in columns.items()}
            if not any(r.values()):
                continue
            try:
                # Issue #139: a rejected import names the 1-based row and the column to fix, so a
                # reader with a 40-row export can find the one cell at fault instead of guessing.
                vals = {}
                for f in EDITABLE:
                    try:
                        vals[f] = _clean(f, r.get(f, ""))
                    except ValidationError as e:
                        raise ValidationError(_column_message(f, e)) from None
                try:
                    follow = self._follow(r.get("follow_up_on", "") or None)
                except ValidationError as e:
                    raise ValidationError(_column_message("follow_up_on", e)) from None
                # A blank stage cell means Saved (an export of a Saved job writes one); anything
                # else the app does not recognise is named, never silently filed as Saved.
                label = (r.get("stage") or "").strip().lower()
                if label and label not in stage_names:
                    raise ValidationError(f"Stage is not one of {', '.join(STAGES)}")
                stage = stage_names.index(label) if label in stage_names else 0
                status = (r.get("status") or "active").strip().lower()
                if status not in ("active", *CLOSED_REASONS):
                    raise ValidationError("Status must be active, rejected, withdrawn or ghosted")
            except ValidationError as e:
                raise ValidationError(f"Row {n}: {e}") from None
            rows.append((vals, follow, stage, status))
        if not rows:
            raise ValidationError("No jobs found in the file")
        for vals, follow, stage, status in rows:
            j = self.add_job({**vals, "stage": min(stage, 1), "follow_up_on": follow})
            if stage > 1:
                self.move(j["id"], stage)
            if status != "active":
                self.close(j["id"], status)
        return {"imported": len(rows)}

    # ---- resume and matching
    def get_resume(self) -> dict:
        with self.db.lock:
            r = self.db.conn.execute("SELECT text, updated_at FROM resume WHERE id = 1").fetchone()
        return {"text": r["text"], "updated_at": r["updated_at"]} if r else {"text": "", "updated_at": None}

    def set_resume(self, text) -> dict:
        if not isinstance(text, str):
            raise ValidationError("The resume must be text")
        # Issue #485: the length limit is measured on the text that is stored — the trimmed text —
        # so a resume that fits after trimming is saved instead of refused, and one that is still
        # over after trimming is refused with the same message. The twin of the /api/resume PUT in
        # src/engine/local.ts; change the two together.
        text = text.strip()
        if len(text) > RESUME_LIMIT:
            raise ValidationError(f"The resume is too long (limit {RESUME_LIMIT} characters)")
        with self.db.lock:
            if text:
                self.db.conn.execute("INSERT INTO resume (id, text, updated_at) VALUES (1, ?, ?) ON CONFLICT(id) DO UPDATE SET text = excluded.text, updated_at = excluded.updated_at", (text, self.clock()))
            else:
                self.db.conn.execute("DELETE FROM resume")
        return self.get_resume()

    def match_job(self, job_id: int) -> dict:
        with self.db.lock:
            r = self._row(job_id)
        return matcher.match(r["description"], self.get_resume()["text"])

    # ---- export, backup
    def export_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["company", "title", "location", "pay", "url", "posted_on", "source", "stage", "furthest_stage",
                    "status", "follow_up_on", "days_in_stage", "created_utc", "applied_on"])
        for j in self.list_jobs(include_closed=True):
            w.writerow([_csv_safe(j["company"]), _csv_safe(j["title"]), _csv_safe(j["location"]), _csv_safe(j["pay"]), _csv_safe(j["url"]), j["posted_on"], _csv_safe(j["source"]), j["stage_name"], STAGES[j["max_stage"]],
                        j["closed_reason"] or "active", j["follow_up_on"] or "", j["days_in_stage"],
                        dt.datetime.fromtimestamp(j["created_at"], dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), j["applied_on"]])
        return buf.getvalue()

    def _job_count(self) -> int:
        return self.db.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]

    def export_filename(self) -> str:
        """Issue #411: the name the spreadsheet saves as — the same day and count as the app's own download."""
        with self.db.lock:
            return download_name("export", self._today(), self._job_count())

    def calendar_filename(self, job_id: int | None) -> str:
        return calendar_name(job_id, self._today())

    def backup(self) -> dict:
        with self.db.lock:
            jobs = [dict(r) for r in self.db.conn.execute("SELECT * FROM jobs ORDER BY id")]
            events = [dict(r) for r in self.db.conn.execute("SELECT * FROM events ORDER BY id")]
            contacts = [dict(r) for r in self.db.conn.execute("SELECT * FROM contacts ORDER BY id")]
            prep = [dict(r) for r in self.db.conn.execute("SELECT * FROM prep_items ORDER BY id")]
            interviews = [dict(r) for r in self.db.conn.execute("SELECT * FROM interviews ORDER BY id")]
        return {"app": "jobledger", "version": 1, "exported_at": self.clock(), "jobs": jobs, "events": events, "resume": self.get_resume()["text"],
                "contacts": contacts, "prep": prep, "interviews": interviews}

    def backup_filename(self) -> str:
        """Issue #411: the name the backup saves as — its local day and the job count it holds,
        closed jobs included (they are in the file, and a restore brings them back)."""
        with self.db.lock:
            return download_name("backup", self._today(), self._job_count())

    def restore(self, data) -> dict:
        """Replaces everything with a backup. Validated first, applied in one transaction."""
        if not isinstance(data, dict) or data.get("app") != "jobledger" or data.get("version") != 1:
            raise ValidationError("That file is not a JobLedger backup")
        jobs, events = data.get("jobs"), data.get("events")
        if not isinstance(jobs, list) or not isinstance(events, list):
            raise ValidationError("The backup is missing its jobs or events")
        resume = data.get("resume", "")  # older backups have none
        if not isinstance(resume, str) or len(resume) > RESUME_LIMIT:
            raise ValidationError("The resume in the backup is invalid")
        contacts, prep = data.get("contacts", []), data.get("prep", [])
        if not isinstance(contacts, list) or not isinstance(prep, list) or len(contacts) > 20000 or len(prep) > 50000:
            raise ValidationError("The contacts or checklists in the backup are invalid")
        interviews = data.get("interviews", [])  # older backups have none
        if not isinstance(interviews, list) or len(interviews) > 20000:
            raise ValidationError("The interviews in the backup are invalid")
        if len(jobs) > 5000 or len(events) > 100000:
            raise ValidationError("The backup is too large")
        cols = ["id", "company", "title", "location", "pay", "url", "posted_on", "description", "stage", "max_stage",
                "closed_reason", "follow_up_on", "stage_changed_at", "created_at", "updated_at", "source", "applied_on"]
        ids = set()
        for j in jobs:
            if isinstance(j, dict):
                j.setdefault("source", "")  # older backups have no source
                j["applied_on"] = _clean("applied_on", j.get("applied_on"))
            if not isinstance(j, dict) or set(cols) - set(j):
                raise ValidationError("A job in the backup is incomplete")
            if not isinstance(j["id"], int) or j["id"] in ids:
                raise ValidationError("The backup has a duplicate or invalid job id")
            ids.add(j["id"])
            for f in EDITABLE:
                _clean(f, j[f])
            if j["stage"] not in range(5) or j["max_stage"] not in range(5) or j["max_stage"] < j["stage"]:
                raise ValidationError("A job in the backup has an invalid stage")
            if j["closed_reason"] is not None and j["closed_reason"] not in CLOSED_REASONS:
                raise ValidationError("A job in the backup has an invalid status")
            self._follow(j["follow_up_on"])
            for f in ("stage_changed_at", "created_at", "updated_at"):
                if not isinstance(j[f], (int, float)):
                    raise ValidationError("A job in the backup has an invalid date")
        for e in events:
            if not isinstance(e, dict) or e.get("job_id") not in ids or e.get("kind") not in ("created", "stage", "note", "closed", "reopened", "follow_up", "interview") \
                    or not isinstance(e.get("text"), str) or not isinstance(e.get("at"), (int, float)):
                raise ValidationError("An event in the backup is invalid")
        for ct in contacts:
            if not isinstance(ct, dict) or ct.get("job_id") not in ids:
                raise ValidationError("A contact in the backup is invalid")
            self._contact_fields({k: ct.get(k, "") for k in ("name", "role", "email", "last_contacted_on")})
        for iv in interviews:
            if not isinstance(iv, dict) or iv.get("job_id") not in ids:
                raise ValidationError("An interview in the backup is invalid")
            iv.update(self._interview_fields({k: iv.get(k) for k in ("starts_at", "minutes", "label", "place") if k in iv}))
        for it in prep:
            if not isinstance(it, dict) or it.get("job_id") not in ids or not isinstance(it.get("text"), str) or it.get("done") not in (0, 1, True, False):
                raise ValidationError("A checklist item in the backup is invalid")
        with self.db.lock:
            c = self.db.conn
            c.execute("BEGIN")
            try:
                c.execute("DELETE FROM contacts")
                c.execute("DELETE FROM prep_items")
                c.execute("DELETE FROM interviews")
                c.execute("DELETE FROM events")
                c.execute("DELETE FROM jobs")
                c.execute("DELETE FROM resume")
                if resume.strip():
                    c.execute("INSERT INTO resume (id, text, updated_at) VALUES (1, ?, ?)", (resume.strip(), self.clock()))
                for j in jobs:
                    c.execute(f"INSERT INTO jobs ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [j[k] for k in cols])
                for e in events:
                    c.execute("INSERT INTO events (job_id, at, kind, text) VALUES (?, ?, ?, ?)", (e["job_id"], e["at"], e["kind"], e["text"][:2000]))
                for ct in contacts:
                    c.execute("INSERT INTO contacts (job_id, name, role, email, last_contacted_on) VALUES (?, ?, ?, ?, ?)",
                              (ct["job_id"], ct["name"].strip(), ct.get("role", ""), ct.get("email", ""), ct.get("last_contacted_on", "")))
                for iv in interviews:
                    c.execute("INSERT INTO interviews (job_id, starts_at, minutes, label, place) VALUES (?, ?, ?, ?, ?)",
                              (iv["job_id"], iv["starts_at"], iv.get("minutes", 60), iv.get("label", ""), iv.get("place", "")))
                for n, it in enumerate(prep):
                    c.execute("INSERT INTO prep_items (job_id, text, done, position) VALUES (?, ?, ?, ?)", (it["job_id"], it["text"][:200], int(bool(it["done"])), it.get("position", n)))
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise
        return {"jobs": len(jobs), "events": len(events)}


# A first character a spreadsheet would run as a formula (OWASP's CSV injection list: = + - @ and
# the whitespace controls tab and carriage return, Issue #209)
CSV_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(v: str) -> str:
    """Stops spreadsheet programs from running a cell that starts with = + - @, a tab or a carriage
    return as a formula."""
    return "'" + v if v[:1] in CSV_FORMULA else v


def _csv_unsafe(v: str) -> str:
    """The formula guard undone (Issue #168): only the quote _csv_safe added comes off, so a company
    whose name itself starts with an apostrophe ('Tis Hiring) keeps it. The twin of csvUnsafe in
    src/engine/local.ts; change the two together. Issue #209: the guard covers a tab or carriage
    return too, so a cell that starts with one loses only the guard's own quote."""
    return v[1:] if len(v) > 1 and v[0] == "'" and v[1] in CSV_FORMULA else v


def download_name(kind: str, day: dt.date, jobs: int) -> str:
    """Issue #411: the name a download saves as, so a second backup never lands as
    "jobledger-backup (1).json" with nobody able to tell which is newest when restoring on a new
    phone. It carries the day the file was made — the user's own local day, not UTC's — and how
    many jobs it holds, closed ones included: jobledger-backup-2026-12-03-4jobs.json, and one job
    reads "1job". The twin of downloadName() in src/app.ts; change the two together."""
    if kind not in ("backup", "export"):
        raise ValueError("kind must be backup or export")
    ext = "json" if kind == "backup" else "csv"
    return f"jobledger-{kind}-{day.isoformat()}-{jobs}job{'' if jobs == 1 else 's'}.{ext}"


def calendar_name(job_id: int | None, day: dt.date) -> str:
    """The name a calendar file saves as: the local day it was made, one job's or all open follow-ups.
    The twin of calendarName() in src/app.ts and the phone engine's filenames; change them together."""
    if job_id is None:
        return f"jobledger-follow-ups-{day.isoformat()}.ics"
    return f"jobledger-follow-up-{job_id}-{day.isoformat()}.ics"
