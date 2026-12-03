"""Every rule JobLedger follows, with no knowledge of HTTP. api.py is the thin JSON layer over Tracker.

The phone engine (src/engine/local.ts) is this module's twin: it answers the same /api requests inside
the page, with the same words. When a rule changes here, change it there too; tests/test_engine_parity.py
keeps the two in step.
"""
from __future__ import annotations

import datetime as dt
import re
import time
import zoneinfo
from typing import Callable, Optional
from urllib.parse import urlencode

from . import matcher
from .db import Database

DAY = 86400
STALE = 10
STAGES = ("Saved", "Applied", "Screen", "Interview", "Offer")
CLOSED = ("rejected", "withdrawn", "ghosted")
CLOSED_TEXT = {
    "rejected": "Rejected.",
    "withdrawn": "Withdrew the application.",
    "ghosted": "No response. Marked as ghosted.",
}
LIMITS = {"company": 120, "title": 160, "location": 120, "pay": 80, "url": 500, "posted_on": 10,
          "description": 60000, "source": 80}
EDITABLE = ("company", "title", "location", "pay", "url", "posted_on", "description", "source")
RESUME_LIMIT = 40000
IMPORT_MAX_ROWS = 2000
IMPORT_MAX_BYTES = 2_000_000
STAGE_ERROR = "stage must be a number from 0 to 4"
# The columns of exportCsv in src/engine/local.ts, in its order (Issue #210): a file exported by either
# side imports on the other, and the description column (#169) survives a spreadsheet round trip.
CSV_COLUMNS = ("company", "title", "location", "pay", "url", "posted_on", "source", "description",
               "stage", "furthest_stage", "status", "follow_up_on", "days_in_stage", "created_utc")
# Column names as a reader sees them in their spreadsheet, for import errors that name the cell to fix.
CSV_LABELS = {"company": "Company", "title": "Title", "location": "Location", "pay": "Pay", "url": "URL",
              "posted_on": "Posted on", "description": "Description", "source": "Source", "stage": "Stage",
              "status": "Status", "follow_up_on": "Follow up on"}
DEFAULT_PREP = (
    "Re-read the posting and note three requirements to speak to",
    "Prepare a two-minute summary of your background",
    "Pick two or three stories that fit the main requirements",
    "Look up the company and the people you will meet",
    "Write down questions to ask them",
    "Plan how you will say you are returning to work after a break",
)
EVENT_KINDS = ("created", "stage", "note", "closed", "reopened", "follow_up", "interview")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
STAGE_MOVE = re.compile(r"^Moved from (\w+) to (\w+)\.$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$")
CSV_FORMULA = re.compile(r"^[=+\-@]")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
URL_RE = re.compile(r"^https?://", re.IGNORECASE)
_UNSET = object()


class ValidationError(Exception):
    """Something the user can act on: a bad field, a missing column, an import row that does not add up."""


class NotFound(Exception):
    """No such job, contact, checklist item or interview."""


# ---------- small helpers

def _is_date(s: str) -> bool:
    if not DATE_RE.match(s):
        return False
    try:
        dt.date.fromisoformat(s)
    except ValueError:
        return False
    return True


def _csv_safe(v: str) -> str:
    """A first character a spreadsheet would run as a formula; export prefixes one quote to stop it."""
    return "'" + v if CSV_FORMULA.match(v) else v


def _csv_unsafe(v: str) -> str:
    """The formula guard undone: only the quote _csv_safe added comes off, so a company named 'Tis
    Hiring keeps its apostrophe (Issue #168). The twin of csvUnsafe in src/engine/local.ts."""
    return v[1:] if v.startswith("'") and len(v) > 1 and CSV_FORMULA.match(v[1:]) else v


def _csv_cell(v: str) -> str:
    s = str(v)
    return '"' + s.replace('"', '""') + '"' if any(ch in s for ch in '",\r\n') else s


def _parse_csv(text: str) -> list[list[str]]:
    """RFC 4180 CSV, read exactly as the phone engine's parseCsv reads it."""
    rows: list[list[str]] = []
    row: list[str] = []
    cell: list[str] = []
    i, quoted, started, n = 0, False, False, len(text)
    while i < n:
        c = text[i]
        if quoted:
            if c == '"':
                if i + 1 < n and text[i + 1] == '"':
                    cell.append('"')
                    i += 2
                    continue
                quoted = False
                i += 1
                continue
            cell.append(c)
            i += 1
            continue
        if c == '"' and not started:
            quoted = True
            started = True
            i += 1
            continue
        if c == ",":
            row.append("".join(cell))
            cell = []
            started = False
            i += 1
            continue
        if c in "\r\n":
            row.append("".join(cell))
            rows.append(row)
            row, cell, started = [], [], False
            i += 2 if c == "\r" and i + 1 < n and text[i + 1] == "\n" else 1
            continue
        cell.append(c)
        started = True
        i += 1
    if started or cell or row:
        row.append("".join(cell))
        rows.append(row)
    return rows


def _column_error(field: str, message: str) -> str:
    """A row's field error, worded with its column name: "Company is required", not "company is required"."""
    label = CSV_LABELS.get(field, field)
    rest = message[len(field) + 1:] if message.startswith(field + " ") else message
    return f"{label} {rest}"


def _job_key(company: str, title: str, url: str) -> tuple[str, str, str]:
    """What makes two jobs the same one for an import (Issue #170): company, title and url, trimmed and
    case-insensitive. A tuple keeps the three apart whatever characters a company or a title holds."""
    return (company.strip().lower(), title.strip().lower(), url.strip().lower())


def _ics_esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\n").replace("\n", "\\n")


def _fold(line: str) -> str:
    """RFC 5545 line folding: 75 bytes on the first line, 74 after, never splitting a character."""
    out: list[str] = []
    cur, size = "", 0
    for ch in line:
        n = len(ch.encode("utf-8"))
        if size + n > (74 if out else 75):
            out.append(cur)
            cur, size = "", 0
        cur += ch
        size += n
    out.append(cur)
    return "\r\n ".join(out)


def _when(s: str) -> str:
    """'2027-01-18T14:30' -> 'Mon Jan 18, 2:30 PM'."""
    d = dt.datetime.strptime(s[:16], "%Y-%m-%dT%H:%M")
    h = d.hour % 12 or 12
    return f"{WEEKDAYS[d.weekday()]} {MONTHS[d.month - 1]} {d.day}, {h}:{d.minute:02d} {'AM' if d.hour < 12 else 'PM'}"


def _compact(d: dt.datetime) -> str:
    return d.strftime("%Y%m%dT%H%M%S")


def _ics_time(d: dt.datetime, zone) -> str:
    if zone is None:
        return d.strftime("%Y%m%dT%H%M%S")  # floating local time: no zone known
    return d.replace(tzinfo=zone).astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _like(word: str) -> str:
    """A LIKE pattern that matches the word literally, so % and _ are plain text."""
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


class Tracker:
    """Every rule for jobs, events, people, interviews and files, over one SQLite database."""

    def __init__(self, db: Database, clock: Callable[[], float] = time.time, tz: Optional[dt.tzinfo] = None):
        self.db = db
        self.clock = clock
        self.tz = tz

    # ---------- times and rows
    def _today(self) -> str:
        return dt.datetime.fromtimestamp(self.clock(), self.tz).date().isoformat()

    def _local(self, s: str) -> dt.datetime:
        """A wall-clock stamp as this tracker reads it; the zone is applied only when a moment is needed."""
        return dt.datetime.strptime(s[:16], "%Y-%m-%dT%H:%M")

    def _stamp(self, s: str) -> float:
        d = self._local(s)
        return d.replace(tzinfo=self.tz).timestamp() if self.tz is not None else d.timestamp()

    def _row(self, job_id: int):
        if not isinstance(job_id, int) or isinstance(job_id, bool):
            raise NotFound()
        with self.db.lock:
            r = self.db.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if r is None:
            raise NotFound()
        return r

    # ---------- field rules
    def _clean(self, field: str, value) -> str:
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise ValidationError(f"{field} must be text")
        s = value.strip()
        if len(s) > LIMITS[field]:
            raise ValidationError(f"{field} is too long (limit {LIMITS[field]} characters)")
        if field in ("company", "title") and not s:
            raise ValidationError(f"{field} is required")
        if field == "url" and s and not URL_RE.match(s):
            raise ValidationError("url must start with http:// or https://")
        if field == "posted_on" and s and not _is_date(s):
            raise ValidationError("posted_on must be a date like 2026-10-24")
        return s

    @staticmethod
    def _follow_up(value) -> Optional[str]:
        if value is None or value == "":
            return None
        if not isinstance(value, str) or not _is_date(value):
            raise ValidationError("follow_up_on must be a date like 2026-10-24")
        return value

    @staticmethod
    def _stage_value(value) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 4

    @classmethod
    def _check_stage(cls, stage) -> int:
        """The one rule for a stage value, so every route rejects the same things with the same message."""
        if not cls._stage_value(stage):
            raise ValidationError(STAGE_ERROR)
        return stage

    # ---------- views
    def _last_activity(self) -> dict[int, float]:
        with self.db.lock:
            rows = self.db.conn.execute("SELECT job_id, MAX(at) AS last FROM events GROUP BY job_id").fetchall()
        return {r["job_id"]: r["last"] for r in rows}

    def _contacts(self, job_id: int) -> list[dict]:
        with self.db.lock:
            rows = self.db.conn.execute("SELECT * FROM contacts WHERE job_id = ? ORDER BY id", (job_id,)).fetchall()
        return [{"id": r["id"], "name": r["name"], "role": r["role"], "email": r["email"],
                 "last_contacted_on": r["last_contacted_on"]} for r in rows]

    def _all_contacts(self) -> dict[int, list[dict]]:
        out: dict[int, list[dict]] = {}
        with self.db.lock:
            rows = self.db.conn.execute("SELECT * FROM contacts ORDER BY id").fetchall()
        for r in rows:
            out.setdefault(r["job_id"], []).append({"id": r["id"], "name": r["name"], "role": r["role"],
                                                     "email": r["email"], "last_contacted_on": r["last_contacted_on"]})
        return out

    def _prep(self, job_id: int) -> list[dict]:
        with self.db.lock:
            rows = self.db.conn.execute("SELECT * FROM prep_items WHERE job_id = ? ORDER BY position, id", (job_id,)).fetchall()
        return [{"id": r["id"], "text": r["text"], "done": bool(r["done"])} for r in rows]

    def _interview_rows(self, job_id: int):
        with self.db.lock:
            return self.db.conn.execute("SELECT * FROM interviews WHERE job_id = ? ORDER BY starts_at, id", (job_id,)).fetchall()

    def _next_interview(self, job_id: int) -> Optional[str]:
        now = self.clock()
        best = None
        for r in self._interview_rows(job_id):
            if self._stamp(r["starts_at"]) + r["minutes"] * 60 >= now and (best is None or r["starts_at"] < best):
                best = r["starts_at"]
        return best

    def _next_interviews(self) -> dict[int, str]:
        now = self.clock()
        out: dict[int, str] = {}
        with self.db.lock:
            rows = self.db.conn.execute(
                "SELECT i.* FROM interviews i JOIN jobs j ON j.id = i.job_id WHERE j.closed_reason IS NULL").fetchall()
        for r in rows:
            if self._stamp(r["starts_at"]) + r["minutes"] * 60 < now:
                continue
            cur = out.get(r["job_id"])
            if cur is None or r["starts_at"] < cur:
                out[r["job_id"]] = r["starts_at"]
        return out

    def _follow_details(self, view: dict, contacts: list[dict]) -> str:
        lines = [f"Stage: {view['stage_name']}."]
        if view["reminder_is_nudge"]:
            lines.append("No follow-up date was set; this is when JobLedger's idle nudge fires if nothing happens first.")
        for c in contacts:
            lines.append("Contact: " + ", ".join(x for x in (c["name"], c["role"], c["email"]) if x) + ".")
        if URL_RE.match(view["url"]):
            lines.append(f"Posting: {view['url']}")
        lines.append("From JobLedger.")
        return "\n".join(lines)

    def _interview_details(self, iv: dict, url: str) -> str:
        lines = []
        if iv["place"]:
            lines.append(f"Where: {iv['place']}")
        if URL_RE.match(url):
            lines.append(f"Posting: {url}")
        lines.append("From JobLedger.")
        return "\n".join(lines)

    def _calendar_link(self, row, view: dict, contacts: list[dict]) -> Optional[str]:
        if not view["reminder_on"]:
            return None
        start = self._local(view["reminder_on"] + "T09:00")
        end = start + dt.timedelta(minutes=15)
        q = {"action": "TEMPLATE", "text": f"Follow up: {row['title']} at {row['company']}",
             "dates": f"{_compact(start)}/{_compact(end)}", "details": self._follow_details(view, contacts)}
        return "https://calendar.google.com/calendar/render?" + urlencode(q)

    def _interview_link(self, iv: dict, row) -> str:
        start = self._local(iv["starts_at"])
        end = start + dt.timedelta(minutes=iv["minutes"])
        q = {"action": "TEMPLATE", "text": f"{iv['label'] or 'Interview'}: {row['title']} at {row['company']}",
             "dates": f"{_compact(start)}/{_compact(end)}", "details": self._interview_details(iv, row["url"])}
        if iv["place"]:
            q["location"] = iv["place"]
        return "https://calendar.google.com/calendar/render?" + urlencode(q)

    def _interview_view(self, iv, row) -> dict:
        past = self._stamp(iv["starts_at"]) + iv["minutes"] * 60 < self.clock()
        return {"id": iv["id"], "starts_at": iv["starts_at"], "minutes": iv["minutes"], "label": iv["label"],
                "place": iv["place"], "past": past, "calendar_link": self._interview_link(iv, row)}

    def _view(self, row, last: Optional[float] = None, nxt=_UNSET, contacts: Optional[list[dict]] = None) -> dict:
        n = self.clock()
        last = row["created_at"] if last is None else last
        closed = row["closed_reason"] is not None
        idle = int((n - last) // DAY)
        due = False
        remind = None
        if closed:
            nxt = None  # a closed job has nothing left to chase
        elif nxt is _UNSET:
            nxt = self._next_interview(row["id"])
        if nxt and not row["follow_up_on"]:
            pass  # an interview is coming up, so there is nothing to chase
        elif not closed and row["stage"] != 4:
            if row["follow_up_on"]:
                remind = row["follow_up_on"]
                due = remind <= self._today()
            elif 1 <= row["stage"] <= 3:
                due = idle >= STALE
                remind = dt.datetime.fromtimestamp(last + STALE * DAY, self.tz).date().isoformat()
        return {
            "id": row["id"], "company": row["company"], "title": row["title"], "location": row["location"],
            "pay": row["pay"], "url": row["url"], "posted_on": row["posted_on"],
            "description": row["description"], "source": row["source"], "stage": row["stage"],
            "stage_name": STAGES[row["stage"]], "max_stage": row["max_stage"],
            "closed_reason": row["closed_reason"], "follow_up_on": row["follow_up_on"],
            "reminder_on": remind, "reminder_is_nudge": bool(remind) and not row["follow_up_on"],
            "next_interview": nxt, "days_in_stage": int((n - row["stage_changed_at"]) // DAY),
            "idle_days": idle, "follow_up_due": due, "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "contacts": contacts if contacts is not None else self._contacts(row["id"]),
        }

    def get_job(self, job_id: int) -> dict:
        row = self._row(job_id)
        with self.db.lock:
            last = self.db.conn.execute("SELECT MAX(at) AS last FROM events WHERE job_id = ?", (job_id,)).fetchone()["last"]
            events = self.db.conn.execute(
                "SELECT id, at, kind, text FROM events WHERE job_id = ? ORDER BY at DESC, id DESC", (job_id,)).fetchall()
        out = self._view(row, last)
        out["events"] = [{"id": e["id"], "at": e["at"], "kind": e["kind"], "text": e["text"]} for e in events]
        out["prep"] = self._prep(job_id)
        out["interviews"] = [self._interview_view(r, row) for r in self._interview_rows(job_id)]
        out["calendar_link"] = self._calendar_link(row, out, out["contacts"])
        return out

    def list_jobs(self, include_closed: bool = False) -> list[dict]:
        sql = "SELECT * FROM jobs" + ("" if include_closed else " WHERE closed_reason IS NULL")
        sql += " ORDER BY stage, stage_changed_at DESC, id DESC"
        with self.db.lock:
            rows = self.db.conn.execute(sql).fetchall()
        last = self._last_activity()
        nxt = self._next_interviews()
        people = self._all_contacts()
        return [self._view(r, last.get(r["id"]), nxt.get(r["id"]), people.get(r["id"], [])) for r in rows]

    # ---------- jobs
    def add_job(self, data) -> dict:
        if not isinstance(data, dict):
            raise ValidationError("Expected an object")
        vals = {f: self._clean(f, data.get(f)) for f in EDITABLE}
        stage = data.get("stage", 0)
        if not isinstance(stage, int) or isinstance(stage, bool) or stage not in (0, 1):
            raise ValidationError("A new job starts as Saved or Applied")
        follow = self._follow_up(data.get("follow_up_on"))
        n = self.clock()
        with self.db.lock:
            cur = self.db.conn.execute(
                "INSERT INTO jobs (company, title, location, pay, url, posted_on, description, source, stage,"
                " max_stage, closed_reason, follow_up_on, stage_changed_at, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)",
                (vals["company"], vals["title"], vals["location"], vals["pay"], vals["url"],
                 vals["posted_on"], vals["description"], vals["source"], stage, stage, follow, n, n, n))
            job_id = cur.lastrowid
            self.db.conn.execute("INSERT INTO events (job_id, at, kind, text) VALUES (?, ?, 'created', ?)",
                                 (job_id, n, "Saved the posting." if stage == 0 else "Applied."))
        return self.get_job(job_id)

    def update_job(self, job_id: int, patch) -> dict:
        if not isinstance(patch, dict):
            raise ValidationError("Expected an object")
        self._row(job_id)
        # Every value is checked before the row is touched, so a PATCH with a good company and a bad
        # stage is refused whole: the job is left exactly as it was, never half-updated.
        vals = {f: self._clean(f, patch[f]) for f in EDITABLE if f in patch}
        follow_given = "follow_up_on" in patch
        follow = self._follow_up(patch.get("follow_up_on")) if follow_given else None
        stage = self._check_stage(patch["stage"]) if "stage" in patch else None
        changed = bool(vals) or follow_given
        n = self.clock()
        sets, args = [], []
        for f, v in vals.items():
            sets.append(f"{f} = ?")
            args.append(v)
        if follow_given:
            sets.append("follow_up_on = ?")
            args.append(follow)
        if changed:
            sets.append("updated_at = ?")
            args.append(n)
        with self.db.lock:
            if sets:
                self.db.conn.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id = ?", (*args, job_id))
            if follow_given:
                self.db.conn.execute("INSERT INTO events (job_id, at, kind, text) VALUES (?, ?, 'follow_up', ?)",
                                     (job_id, n, f"Follow-up set for {follow}." if follow else "Follow-up date cleared."))
        if stage is not None:
            return self.move(job_id, stage)
        return self.get_job(job_id)

    def move(self, job_id: int, stage) -> dict:
        s = self._check_stage(stage)
        row = self._row(job_id)
        if row["stage"] == s and row["closed_reason"] is None:
            return self.get_job(job_id)
        was_closed = row["closed_reason"] is not None
        frm = row["stage"]
        n = self.clock()
        text = f"Reopened at {STAGES[s]}." if was_closed else f"Moved from {STAGES[frm]} to {STAGES[s]}."
        with self.db.lock:
            self.db.conn.execute(
                "UPDATE jobs SET stage = ?, max_stage = MAX(max_stage, ?), closed_reason = NULL,"
                " stage_changed_at = ?, updated_at = ? WHERE id = ?", (s, s, n, n, job_id))
            self.db.conn.execute("INSERT INTO events (job_id, at, kind, text) VALUES (?, ?, ?, ?)",
                                 (job_id, n, "reopened" if was_closed else "stage", text))
        return self.get_job(job_id)

    def close(self, job_id: int, reason) -> dict:
        if not isinstance(reason, str) or reason not in CLOSED:
            raise ValidationError("reason must be rejected, withdrawn or ghosted")
        row = self._row(job_id)
        if row["closed_reason"] != reason:
            n = self.clock()
            with self.db.lock:
                self.db.conn.execute("UPDATE jobs SET closed_reason = ?, updated_at = ? WHERE id = ?", (reason, n, job_id))
                self.db.conn.execute("INSERT INTO events (job_id, at, kind, text) VALUES (?, ?, 'closed', ?)",
                                     (job_id, n, CLOSED_TEXT[reason]))
        return self.get_job(job_id)

    def reopen(self, job_id: int) -> dict:
        row = self._row(job_id)
        if row["closed_reason"] is None:
            return self.get_job(job_id)
        return self.move(job_id, row["stage"])

    def delete_job(self, job_id: int) -> None:
        self._row(job_id)
        with self.db.lock:
            self.db.conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))  # events, people and prep cascade

    def add_note(self, job_id: int, text) -> dict:
        if not isinstance(text, str) or not text.strip():
            raise ValidationError("A note cannot be empty")
        if len(text) > 2000:
            raise ValidationError("A note can be up to 2000 characters")
        self._row(job_id)
        n = self.clock()
        with self.db.lock:
            self.db.conn.execute("INSERT INTO events (job_id, at, kind, text) VALUES (?, ?, 'note', ?)",
                                 (job_id, n, text.strip()))
            self.db.conn.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (n, job_id))
        return self.get_job(job_id)

    # ---------- contacts, checklist, interviews
    def _contact_fields(self, data, partial: bool) -> dict:
        if not isinstance(data, dict):
            raise ValidationError("Expected an object")
        out: dict[str, str] = {}
        for k, limit in (("name", 120), ("role", 120), ("email", 200), ("last_contacted_on", 10)):
            if k not in data:
                if k == "name" and not partial:
                    raise ValidationError("A contact needs a name")
                continue
            v = data[k]
            if v is None:
                v = ""
            if not isinstance(v, str):
                raise ValidationError(f"{k} must be text")
            v = v.strip()
            if len(v) > limit:
                raise ValidationError(f"{k} is too long (limit {limit} characters)")
            if k == "name" and not v:
                raise ValidationError("A contact needs a name")
            if k == "email" and v and not EMAIL_RE.match(v):
                raise ValidationError("That email address does not look right")
            if k == "last_contacted_on" and v and not _is_date(v):
                raise ValidationError("last_contacted_on must be a date like 2026-10-24")
            out[k] = v
        return out

    def _contact_row(self, job_id: int, cid) -> dict:
        if not isinstance(cid, int) or isinstance(cid, bool):
            raise NotFound("No such contact")
        with self.db.lock:
            r = self.db.conn.execute("SELECT * FROM contacts WHERE id = ? AND job_id = ?", (cid, job_id)).fetchone()
        if r is None:
            raise NotFound("No such contact")
        return dict(r)

    def add_contact(self, job_id: int, data) -> dict:
        f = self._contact_fields(data, partial=False)
        self._row(job_id)
        n = self.clock()
        with self.db.lock:
            self.db.conn.execute(
                "INSERT INTO contacts (job_id, name, role, email, last_contacted_on) VALUES (?, ?, ?, ?, ?)",
                (job_id, f["name"], f.get("role", ""), f.get("email", ""), f.get("last_contacted_on", "")))
            self.db.conn.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (n, job_id))
        return self.get_job(job_id)

    def update_contact(self, job_id: int, cid: int, data) -> dict:
        contact = self._contact_row(job_id, cid)
        f = self._contact_fields(data, partial=True)
        n = self.clock()
        with self.db.lock:
            if f:
                sets = ", ".join(f"{k} = ?" for k in f)
                self.db.conn.execute(f"UPDATE contacts SET {sets} WHERE id = ?", (*f.values(), contact["id"]))
            self.db.conn.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (n, job_id))
        return self.get_job(job_id)

    def delete_contact(self, job_id: int, cid: int) -> dict:
        contact = self._contact_row(job_id, cid)
        with self.db.lock:
            self.db.conn.execute("DELETE FROM contacts WHERE id = ?", (contact["id"],))
        return self.get_job(job_id)

    def add_prep(self, job_id: int, text) -> dict:
        if not isinstance(text, str) or not text.strip():
            raise ValidationError("A checklist item cannot be empty")
        if len(text.strip()) > 200:
            raise ValidationError("A checklist item can be up to 200 characters")
        self._row(job_id)
        with self.db.lock:
            pos = self.db.conn.execute("SELECT COALESCE(MAX(position), 0) AS p FROM prep_items WHERE job_id = ?",
                                       (job_id,)).fetchone()["p"]
            self.db.conn.execute("INSERT INTO prep_items (job_id, text, done, position) VALUES (?, ?, 0, ?)",
                                 (job_id, text.strip(), pos + 1))
        return self.get_job(job_id)

    def add_default_prep(self, job_id: int) -> dict:
        self._row(job_id)
        with self.db.lock:
            have = {r["text"] for r in self.db.conn.execute("SELECT text FROM prep_items WHERE job_id = ?", (job_id,))}
        for text in DEFAULT_PREP:
            if text not in have:
                self.add_prep(job_id, text)
        return self.get_job(job_id)

    def _prep_row(self, job_id: int, pid) -> dict:
        if not isinstance(pid, int) or isinstance(pid, bool):
            raise NotFound("No such checklist item")
        with self.db.lock:
            r = self.db.conn.execute("SELECT * FROM prep_items WHERE id = ? AND job_id = ?", (pid, job_id)).fetchone()
        if r is None:
            raise NotFound("No such checklist item")
        return dict(r)

    def set_prep_done(self, job_id: int, pid: int, done) -> dict:
        item = self._prep_row(job_id, pid)
        if not isinstance(done, bool):
            raise ValidationError("done must be true or false")
        with self.db.lock:
            self.db.conn.execute("UPDATE prep_items SET done = ? WHERE id = ?", (1 if done else 0, item["id"]))
        return self.get_job(job_id)

    def delete_prep(self, job_id: int, pid: int) -> dict:
        item = self._prep_row(job_id, pid)
        with self.db.lock:
            self.db.conn.execute("DELETE FROM prep_items WHERE id = ?", (item["id"],))
        return self.get_job(job_id)

    def _interview_fields(self, data, partial: bool) -> dict:
        if not isinstance(data, dict):
            raise ValidationError("Expected an object")
        out: dict = {}
        if "starts_at" in data or not partial:
            v = data.get("starts_at")
            if not isinstance(v, str) or not v.strip():
                raise ValidationError("Give the interview a date and time")
            s = v.strip()
            if not STAMP_RE.match(s) or not _is_date(s[:10]):
                raise ValidationError("starts_at must be a date and time like 2026-10-24T14:30")
            if not 2000 <= int(s[:4]) <= 2100:
                raise ValidationError("starts_at must be a local date and time like 2026-10-24T14:30")
            out["starts_at"] = s[:16]
        if "minutes" in data:
            m = data["minutes"]
            if isinstance(m, bool) or not isinstance(m, int) or not 5 <= m <= 600:
                raise ValidationError("minutes must be a whole number from 5 to 600")
            out["minutes"] = m
        for k, limit in (("label", 120), ("place", 300)):
            if k not in data:
                continue
            v = data[k]
            if v is None:
                v = ""
            if not isinstance(v, str):
                raise ValidationError(f"{k} must be text")
            if len(v.strip()) > limit:
                raise ValidationError(f"{k} is too long (limit {limit} characters)")
            out[k] = v.strip()
        return out

    def _interview_row(self, job_id: int, iid) -> dict:
        if not isinstance(iid, int) or isinstance(iid, bool):
            raise NotFound("No such interview")
        with self.db.lock:
            r = self.db.conn.execute("SELECT * FROM interviews WHERE id = ? AND job_id = ?", (iid, job_id)).fetchone()
        if r is None:
            raise NotFound("No such interview")
        return dict(r)

    def add_interview(self, job_id: int, data) -> dict:
        f = self._interview_fields(data, partial=False)
        self._row(job_id)
        n = self.clock()
        with self.db.lock:
            self.db.conn.execute(
                "INSERT INTO interviews (job_id, starts_at, minutes, label, place) VALUES (?, ?, ?, ?, ?)",
                (job_id, f["starts_at"], f.get("minutes", 60), f.get("label", ""), f.get("place", "")))
            self.db.conn.execute("INSERT INTO events (job_id, at, kind, text) VALUES (?, ?, 'interview', ?)",
                                 (job_id, n, f"{f.get('label') or 'Interview'} scheduled for {_when(f['starts_at'])}."))
            self.db.conn.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (n, job_id))
        return self.get_job(job_id)

    def update_interview(self, job_id: int, iid: int, data) -> dict:
        iv = self._interview_row(job_id, iid)
        f = self._interview_fields(data, partial=True)
        n = self.clock()
        with self.db.lock:
            if f:
                sets = ", ".join(f"{k} = ?" for k in f)
                self.db.conn.execute(f"UPDATE interviews SET {sets} WHERE id = ?", (*f.values(), iv["id"]))
            if f.get("starts_at"):
                self.db.conn.execute("INSERT INTO events (job_id, at, kind, text) VALUES (?, ?, 'interview', ?)",
                                     (job_id, n, f"Interview moved to {_when(f['starts_at'])}."))
            self.db.conn.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (n, job_id))
        return self.get_job(job_id)

    def delete_interview(self, job_id: int, iid: int) -> dict:
        iv = self._interview_row(job_id, iid)
        n = self.clock()
        with self.db.lock:
            self.db.conn.execute("DELETE FROM interviews WHERE id = ?", (iv["id"],))
            self.db.conn.execute("INSERT INTO events (job_id, at, kind, text) VALUES (?, ?, 'interview', ?)",
                                 (job_id, n, f"{iv['label'] or 'Interview'} on {_when(iv['starts_at'])} removed."))
            self.db.conn.execute("UPDATE jobs SET updated_at = ? WHERE id = ?", (n, job_id))
        return self.get_job(job_id)

    def upcoming_interviews(self, days: int = 14) -> list[dict]:
        now = self.clock()
        until = now + days * DAY
        with self.db.lock:
            rows = self.db.conn.execute(
                "SELECT i.*, j.company, j.title, j.url, j.stage, j.closed_reason FROM interviews i"
                " JOIN jobs j ON j.id = i.job_id ORDER BY i.starts_at, i.id").fetchall()
        out = []
        for r in rows:
            if r["closed_reason"] is not None:
                continue
            start = self._stamp(r["starts_at"])
            if start > until or start + r["minutes"] * 60 < now:
                continue
            iv = {"id": r["id"], "starts_at": r["starts_at"], "minutes": r["minutes"], "label": r["label"],
                  "place": r["place"]}
            job = {"title": r["title"], "company": r["company"], "url": r["url"]}
            out.append({**iv, "job_id": r["job_id"], "company": r["company"], "title": r["title"],
                        "url": r["url"], "stage": r["stage"], "calendar_link": self._interview_link(iv, job)})
        return out

    # ---------- search and summaries
    def search(self, query) -> list[int]:
        if not isinstance(query, str) or len(query) > 200:
            raise ValidationError("Search for up to 200 characters")
        words = [w for w in query.lower().split() if w]
        if not words:
            return []
        hay = ("j.company || ' ' || j.title || ' ' || j.location || ' ' || j.pay || ' ' || j.description || ' ' || j.source"
               " || ' ' || COALESCE((SELECT group_concat(text, ' ') FROM events WHERE job_id = j.id AND kind = 'note'), '')"
               " || ' ' || COALESCE((SELECT group_concat(name || ' ' || role || ' ' || email)"
               " FROM contacts WHERE job_id = j.id), '')"
               " || ' ' || COALESCE((SELECT group_concat(label || ' ' || place)"
               " FROM interviews WHERE job_id = j.id), '')")
        sql = ("SELECT j.id FROM jobs j WHERE " + " AND ".join(f"({hay}) LIKE ? ESCAPE '\\'" for _ in words)
               + " ORDER BY j.id")
        with self.db.lock:
            rows = self.db.conn.execute(sql, [_like(w) for w in words]).fetchall()
        return [r["id"] for r in rows]

    @staticmethod
    def _pct(a: int, b: int) -> int:
        return round((a / b) * 100)

    def pulse(self) -> dict:
        jobs = self.list_jobs(include_closed=True)
        by_id = {j["id"]: j for j in jobs}
        active = [j for j in jobs if j["closed_reason"] is None]
        reached = [sum(1 for j in jobs if j["max_stage"] >= i) for i in range(5)]
        closed = {r: sum(1 for j in jobs if j["closed_reason"] == r) for r in CLOSED}
        due = [j for j in active if j["follow_up_due"]]
        with self.db.lock:
            events = self.db.conn.execute("SELECT * FROM events ORDER BY at, id").fetchall()
        # when each job was applied to, and when it first heard back
        applied: dict[int, float] = {}
        heard: dict[int, float] = {}
        for e in events:
            m = STAGE_MOVE.match(e["text"]) if e["kind"] == "stage" else None
            to = STAGES.index(m.group(2)) if m and m.group(2) in STAGES else -1
            jid = e["job_id"]
            if jid not in applied:
                if e["kind"] == "created" and e["text"] == "Applied.":
                    applied[jid] = e["at"]
                elif m and to >= 1:
                    applied[jid] = e["at"]
                    if to >= 2:
                        heard[jid] = e["at"]
                continue
            if jid in heard:
                continue
            if m and to >= 2:
                heard[jid] = e["at"]
            elif e["kind"] == "closed" and e["text"] == "Rejected.":
                heard[jid] = e["at"]
        ids = [k for k in applied if k in by_id]
        waits = sorted((heard[k] - applied[k]) / DAY for k in ids if k in heard)
        median = None
        if waits:
            mid = len(waits) // 2
            median = round(waits[mid] if len(waits) % 2 else (waits[mid - 1] + waits[mid]) / 2)
        today = dt.datetime.fromtimestamp(self.clock(), self.tz).date()
        # Eight week columns ending with the week that holds today (its Monday is today - weekday).
        start = today - dt.timedelta(days=today.weekday() + 49)
        weeks = [{"week_of": (start + dt.timedelta(days=7 * w)).isoformat(), "applied": 0} for w in range(8)]
        for k in ids:
            day = dt.datetime.fromtimestamp(applied[k], self.tz).date()
            i = (day - start).days // 7
            if 0 <= i < 8:
                weeks[i]["applied"] += 1
        src: dict[str, dict] = {}
        for k in ids:
            s = by_id[k]["source"] or "Not set"
            row = src.setdefault(s, {"source": s, "applied": 0, "heard_back": 0})
            row["applied"] += 1
            if k in heard:
                row["heard_back"] += 1
        by_source = sorted(src.values(), key=lambda r: (-r["applied"], r["source"] == "Not set", r["source"]))
        heard_n = sum(1 for k in ids if k in heard)
        return {
            "active": len(active), "total": len(jobs), "reached": reached, "closed": closed,
            "reached_screen_pct": self._pct(reached[2], reached[1]) if reached[1] else None,
            "avg_days_in_stage": round(sum(j["days_in_stage"] for j in active) / len(active)) if active else None,
            "in_flight": sum(1 for j in active if j["stage"] > 0),
            "follow_ups_due": [{"id": j["id"], "company": j["company"], "title": j["title"],
                                "stage_name": j["stage_name"], "days_in_stage": j["days_in_stage"],
                                "idle_days": j["idle_days"], "follow_up_on": j["follow_up_on"]} for j in due],
            "stale_days": STALE, "applied_total": len(ids), "heard_back": heard_n,
            "response_rate_pct": self._pct(heard_n, len(ids)) if ids else None,
            "median_days_to_reply": median, "weekly_applied": weeks, "by_source": by_source,
            "upcoming_interviews": self.upcoming_interviews(14),
        }

    # ---------- calendar
    def _zone(self, name):
        if name is None or name == "":
            return self.tz
        try:
            return zoneinfo.ZoneInfo(name)
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            raise ValidationError("That is not a time zone name like America/New_York") from None

    def calendar(self, job_id: Optional[int] = None, tz=None) -> str:
        zone = self._zone(tz)
        if job_id is not None:
            job = self.get_job(job_id)
            interviews = [i for i in self.upcoming_interviews(3650) if i["job_id"] == job_id]
            jobs = [job] if job["reminder_on"] else []
            if not jobs and not interviews:
                raise ValidationError("This job has no follow-up or upcoming interview to remind you about")
        else:
            jobs = [self.get_job(j["id"]) for j in self.list_jobs() if j["reminder_on"]]
            interviews = self.upcoming_interviews(3650)
        stamp = dt.datetime.fromtimestamp(self.clock(), dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//JobLedger//Follow-ups//EN", "CALSCALE:GREGORIAN",
                 "METHOD:PUBLISH", "X-WR-CALNAME:JobLedger follow-ups"]
        for j in jobs:
            start = self._local(j["reminder_on"] + "T09:00")
            end = start + dt.timedelta(minutes=15)
            title = f"Follow up: {j['title']} at {j['company']}"
            lines += ["BEGIN:VEVENT", f"UID:jobledger-job-{j['id']}@jobledger.local", f"DTSTAMP:{stamp}",
                      f"DTSTART:{_ics_time(start, zone)}", f"DTEND:{_ics_time(end, zone)}",
                      f"SUMMARY:{_ics_esc(title)}",
                      f"DESCRIPTION:{_ics_esc(self._follow_details(j, j['contacts']))}",
                      "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_ics_esc(title)}", "TRIGGER:-PT0M",
                      "END:VALARM", "END:VEVENT"]
        for iv in interviews:
            start = self._local(iv["starts_at"])
            end = start + dt.timedelta(minutes=iv["minutes"])
            title = f"{iv['label'] or 'Interview'}: {iv['title']} at {iv['company']}"
            lines += ["BEGIN:VEVENT", f"UID:jobledger-interview-{iv['id']}@jobledger.local", f"DTSTAMP:{stamp}",
                      f"DTSTART:{_ics_time(start, zone)}", f"DTEND:{_ics_time(end, zone)}",
                      f"SUMMARY:{_ics_esc(title)}",
                      f"DESCRIPTION:{_ics_esc(self._interview_details(iv, iv['url']))}"]
            if iv["place"]:
                lines.append(f"LOCATION:{_ics_esc(iv['place'])}")
            lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_ics_esc(title)}", "TRIGGER:-PT60M",
                      "END:VALARM", "END:VEVENT"]
        lines.append("END:VCALENDAR")
        return "\r\n".join(_fold(line) for line in lines) + "\r\n"

    # ---------- files
    def export_csv(self) -> str:
        lines = [",".join(_csv_cell(c) for c in CSV_COLUMNS)]
        for j in self.list_jobs(include_closed=True):
            row = [_csv_safe(j["company"]), _csv_safe(j["title"]), _csv_safe(j["location"]), _csv_safe(j["pay"]),
                   _csv_safe(j["url"]), j["posted_on"], _csv_safe(j["source"]), _csv_safe(j["description"]),
                   j["stage_name"], STAGES[j["max_stage"]], j["closed_reason"] or "active",
                   j["follow_up_on"] or "", str(j["days_in_stage"]),
                   dt.datetime.fromtimestamp(j["created_at"], dt.timezone.utc).strftime("%Y-%m-%d %H:%M")]
            lines.append(",".join(_csv_cell(c) for c in row))
        return "\r\n".join(lines) + "\r\n"

    def _import_row(self, values: dict[str, str]) -> dict:
        vals = {}
        for f in EDITABLE:
            try:
                vals[f] = self._clean(f, values.get(f, ""))
            except ValidationError as e:
                raise ValidationError(_column_error(f, str(e))) from None
        try:
            follow = self._follow_up(values.get("follow_up_on") or None)
        except ValidationError as e:
            raise ValidationError(_column_error("follow_up_on", str(e))) from None
        # A blank stage cell means Saved (an export of a Saved job writes one); anything else the app
        # does not recognise is named, never silently filed as Saved.
        label = (values.get("stage") or "").strip().lower()
        si = [s.lower() for s in STAGES].index(label) if label else -1
        if label and si < 0:
            raise ValidationError("Stage is not one of " + ", ".join(STAGES))
        status = (values.get("status") or "active").strip().lower()
        if status != "active" and status not in CLOSED:
            raise ValidationError("Status must be active, rejected, withdrawn or ghosted")
        return {"vals": vals, "follow": follow, "stage": si if si >= 0 else 0, "status": status}

    def import_csv(self, text) -> dict:
        if not isinstance(text, str) or not text.strip():
            raise ValidationError("The file is empty")
        if len(text.encode("utf-8")) > IMPORT_MAX_BYTES:
            raise ValidationError("The file is too large")
        table = _parse_csv(text[1:] if text.startswith("\ufeff") else text)
        if not table:
            raise ValidationError("The file has no header row")
        header = table.pop(0)
        if not any(cell.strip() for cell in header):
            raise ValidationError("The file has no header row")
        norm = [h.strip().lower().replace(" ", "_") for h in header]
        if "company" not in norm or "title" not in norm:
            raise ValidationError("The first row must include company and title columns")
        rows = []
        for n, raw in enumerate(table, start=2):
            if n - 1 > IMPORT_MAX_ROWS:
                raise ValidationError(f"Too many rows (limit {IMPORT_MAX_ROWS})")
            values = {}
            for i, key in enumerate(norm):
                if header[i]:  # a column with no name is ignored
                    values[key] = _csv_unsafe((raw[i] if i < len(raw) else "").strip())
            if not any(values.values()):
                continue
            try:
                # Issue #139: a rejected import names the 1-based row and the column to fix.
                rows.append(self._import_row(values))
            except ValidationError as e:
                raise ValidationError(f"Row {n}: {e}") from None
        if not rows:
            raise ValidationError("No jobs found in the file")
        # Issue #170: importing the same file twice (an easy mistake after a failed-looking import)
        # used to double every job. A row whose company, title and url match a job already in the
        # list - compared trimmed and case-insensitive - is skipped and counted in the reply instead
        # of being added again. A row that repeats an earlier row of the same file is skipped too:
        # by then the first one is in.
        with self.db.lock:
            existing = self.db.conn.execute("SELECT company, title, url FROM jobs").fetchall()
        seen = {_job_key(r["company"], r["title"], r["url"]) for r in existing}
        fresh = []
        skipped = 0
        for row in rows:
            key = _job_key(row["vals"]["company"], row["vals"]["title"], row["vals"]["url"])
            if key in seen:
                skipped += 1
                continue
            seen.add(key)
            fresh.append(row)
        if not fresh:
            return {"imported": 0, "skipped": skipped}
        # All or nothing: the whole file is added, or (on any failure) none of it is.
        with self.db.lock:
            self.db.conn.execute("BEGIN IMMEDIATE")
            try:
                for row in fresh:
                    j = self.add_job({**row["vals"], "stage": min(row["stage"], 1), "follow_up_on": row["follow"]})
                    if row["stage"] > 1:
                        self.move(j["id"], row["stage"])
                    if row["status"] != "active":
                        self.close(j["id"], row["status"])
                self.db.conn.execute("COMMIT")
            except BaseException:
                self.db.conn.execute("ROLLBACK")
                raise
        return {"imported": len(fresh), "skipped": skipped}

    # ---------- resume, matching, backup
    def get_resume(self) -> dict:
        with self.db.lock:
            r = self.db.conn.execute("SELECT text, updated_at FROM resume WHERE id = 1").fetchone()
        return {"text": r["text"] if r else "", "updated_at": r["updated_at"] if r else None}

    def set_resume(self, text) -> dict:
        if not isinstance(text, str):
            raise ValidationError("The resume must be text")
        if len(text) > RESUME_LIMIT:
            raise ValidationError(f"The resume is too long (limit {RESUME_LIMIT} characters)")
        with self.db.lock:
            self.db.conn.execute(
                "INSERT INTO resume (id, text, updated_at) VALUES (1, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET text = excluded.text, updated_at = excluded.updated_at",
                (text.strip(), self.clock()))
        return self.get_resume()

    def match_job(self, job_id: int) -> dict:
        row = self._row(job_id)
        return matcher.match(row["description"], self.get_resume()["text"])

    def backup(self) -> dict:
        with self.db.lock:
            jobs = [dict(r) for r in self.db.conn.execute("SELECT * FROM jobs ORDER BY id")]
            events = [dict(r) for r in self.db.conn.execute("SELECT * FROM events ORDER BY id")]
            contacts = [dict(r) for r in self.db.conn.execute("SELECT * FROM contacts ORDER BY id")]
            prep = [dict(r) for r in self.db.conn.execute("SELECT * FROM prep_items ORDER BY id")]
            interviews = [dict(r) for r in self.db.conn.execute("SELECT * FROM interviews ORDER BY id")]
            res = self.db.conn.execute("SELECT text FROM resume WHERE id = 1").fetchone()
        for p in prep:
            p["done"] = 1 if p["done"] else 0
        return {"app": "jobledger", "version": 1, "exported_at": self.clock(), "jobs": jobs, "events": events,
                "contacts": contacts, "prep": prep, "interviews": interviews,
                "resume": res["text"] if res else ""}

    def restore(self, data) -> dict:
        """Replaces everything with a backup (from the phone or the server). Validated first; all or nothing."""
        if not isinstance(data, dict) or data.get("app") != "jobledger":
            raise ValidationError("That file is not a JobLedger backup")
        version = data.get("version")
        if not isinstance(version, int) or isinstance(version, bool) or version != 1:
            raise ValidationError("That file is not a JobLedger backup")
        jobs_in, events_in = data.get("jobs"), data.get("events")
        if not isinstance(jobs_in, list) or not isinstance(events_in, list):
            raise ValidationError("The backup is missing its jobs or events")
        resume = data.get("resume", "")
        if not isinstance(resume, str) or len(resume) > RESUME_LIMIT:
            raise ValidationError("The resume in the backup is invalid")
        contacts_in = data.get("contacts", [])
        prep_in = data.get("prep", [])
        interviews_in = data.get("interviews", [])
        if (not isinstance(contacts_in, list) or not isinstance(prep_in, list)
                or len(contacts_in) > 20000 or len(prep_in) > 50000):
            raise ValidationError("The contacts or checklists in the backup are invalid")
        if not isinstance(interviews_in, list) or len(interviews_in) > 20000:
            raise ValidationError("The interviews in the backup are invalid")
        if len(jobs_in) > 5000 or len(events_in) > 100000:
            raise ValidationError("The backup is too large")
        required = ("id", "company", "title", "location", "pay", "url", "posted_on", "description", "stage",
                    "max_stage", "closed_reason", "follow_up_on", "stage_changed_at", "created_at", "updated_at")
        ids: set[int] = set()
        jobs = []
        for j in jobs_in:
            if not isinstance(j, dict) or any(c not in j for c in required):
                raise ValidationError("A job in the backup is incomplete")
            jid = j["id"]
            if not isinstance(jid, int) or isinstance(jid, bool) or jid in ids:
                raise ValidationError("The backup has a duplicate or invalid job id")
            ids.add(jid)
            vals = {f: self._clean(f, j.get(f)) for f in EDITABLE}
            stage, max_stage = j["stage"], j["max_stage"]
            if not (self._stage_value(stage) and self._stage_value(max_stage)) or max_stage < stage:
                raise ValidationError("A job in the backup has an invalid stage")
            reason = j["closed_reason"]
            if reason is not None and reason not in CLOSED:
                raise ValidationError("A job in the backup has an invalid status")
            follow = self._follow_up(j["follow_up_on"])
            for f in ("stage_changed_at", "created_at", "updated_at"):
                if not isinstance(j[f], (int, float)) or isinstance(j[f], bool):
                    raise ValidationError("A job in the backup has an invalid date")
            jobs.append({**vals, "id": jid, "stage": stage, "max_stage": max_stage, "closed_reason": reason,
                         "follow_up_on": follow, "stage_changed_at": j["stage_changed_at"],
                         "created_at": j["created_at"], "updated_at": j["updated_at"]})
        events = []
        for e in events_in:
            if not isinstance(e, dict):
                raise ValidationError("An event in the backup is invalid")
            jid = e.get("job_id")
            if (not isinstance(jid, int) or isinstance(jid, bool) or jid not in ids
                    or e.get("kind") not in EVENT_KINDS or not isinstance(e.get("text"), str)
                    or not isinstance(e.get("at"), (int, float)) or isinstance(e.get("at"), bool)):
                raise ValidationError("An event in the backup is invalid")
            events.append({"job_id": jid, "at": e["at"], "kind": e["kind"], "text": e["text"][:2000]})
        contacts = []
        for c in contacts_in:
            if not isinstance(c, dict):
                raise ValidationError("A contact in the backup is invalid")
            jid = c.get("job_id")
            if not isinstance(jid, int) or isinstance(jid, bool) or jid not in ids:
                raise ValidationError("A contact in the backup is invalid")
            f = self._contact_fields({k: c.get(k, "") for k in ("name", "role", "email", "last_contacted_on")},
                                     partial=False)
            contacts.append({"job_id": jid, "name": f["name"], "role": f.get("role", ""),
                             "email": f.get("email", ""), "last_contacted_on": f.get("last_contacted_on", "")})
        prep = []
        for i, p in enumerate(prep_in):
            if not isinstance(p, dict):
                raise ValidationError("A checklist item in the backup is invalid")
            jid, text, done = p.get("job_id"), p.get("text"), p.get("done")
            if (not isinstance(jid, int) or isinstance(jid, bool) or jid not in ids
                    or not isinstance(text, str) or done not in (0, 1, True, False)):
                raise ValidationError("A checklist item in the backup is invalid")
            position = p.get("position")
            prep.append({"job_id": jid, "text": text[:200], "done": 1 if done else 0,
                         "position": int(position) if isinstance(position, (int, float)) and not isinstance(position, bool) else i})
        interviews = []
        for v in interviews_in:
            if not isinstance(v, dict):
                raise ValidationError("An interview in the backup is invalid")
            jid = v.get("job_id")
            if not isinstance(jid, int) or isinstance(jid, bool) or jid not in ids:
                raise ValidationError("An interview in the backup is invalid")
            f = self._interview_fields({k: v[k] for k in ("starts_at", "minutes", "label", "place") if k in v},
                                       partial=False)
            interviews.append({"job_id": jid, "starts_at": f["starts_at"], "minutes": f.get("minutes", 60),
                               "label": f.get("label", ""), "place": f.get("place", "")})
        job_cols = (*EDITABLE, "stage", "max_stage", "closed_reason", "follow_up_on", "stage_changed_at",
                    "created_at", "updated_at")
        with self.db.lock:
            self.db.conn.execute("BEGIN IMMEDIATE")
            try:
                for table in ("interviews", "prep_items", "contacts", "events", "jobs"):
                    self.db.conn.execute(f"DELETE FROM {table}")
                for j in jobs:
                    self.db.conn.execute(
                        f"INSERT INTO jobs (id, {', '.join(job_cols)}) VALUES ({', '.join('?' for _ in range(len(job_cols) + 1))})",
                        (j["id"], *(j[c] for c in job_cols)))
                for e in events:
                    self.db.conn.execute("INSERT INTO events (job_id, at, kind, text) VALUES (?, ?, ?, ?)",
                                         (e["job_id"], e["at"], e["kind"], e["text"]))
                for c in contacts:
                    self.db.conn.execute(
                        "INSERT INTO contacts (job_id, name, role, email, last_contacted_on) VALUES (?, ?, ?, ?, ?)",
                        (c["job_id"], c["name"], c["role"], c["email"], c["last_contacted_on"]))
                for p in prep:
                    self.db.conn.execute("INSERT INTO prep_items (job_id, text, done, position) VALUES (?, ?, ?, ?)",
                                         (p["job_id"], p["text"], p["done"], p["position"]))
                for v in interviews:
                    self.db.conn.execute(
                        "INSERT INTO interviews (job_id, starts_at, minutes, label, place) VALUES (?, ?, ?, ?, ?)",
                        (v["job_id"], v["starts_at"], v["minutes"], v["label"], v["place"]))
                self.db.conn.execute(
                    "INSERT INTO resume (id, text, updated_at) VALUES (1, ?, ?)"
                    " ON CONFLICT(id) DO UPDATE SET text = excluded.text, updated_at = excluded.updated_at",
                    (resume.strip(), self.clock()))
                self.db.conn.execute("COMMIT")
            except BaseException:
                self.db.conn.execute("ROLLBACK")
                raise
        return {"jobs": len(jobs), "events": len(events)}
