"""Follow-up reminders as calendar events, so they reach you when JobLedger is closed.

Two ways out, both built from the same reminder date (the follow-up date you set, or the day the idle
nudge will fire): an .ics file any calendar app can import, and a Google Calendar "add event" link.
A reminder that is already due or overdue would land its event in the past, where the phone's alarm
never fires, so it is placed at the next 09:00 instead; the event's details keep the original due date.
Events are 15 minutes long, with an alarm.
"""
from __future__ import annotations

import datetime as dt
import time
from typing import Iterable, Optional
from urllib.parse import urlencode

REMIND_AT = dt.time(9, 0)
LENGTH = dt.timedelta(minutes=15)
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _next_morning(local: dt.datetime) -> dt.datetime:
    """The next 09:00 after `local`: today when it is not yet 09:00, otherwise tomorrow."""
    nine = dt.datetime.combine(local.date(), REMIND_AT)
    return nine if local < nine else nine + dt.timedelta(days=1)


def _times(day: str, at: float, tz: Optional[dt.tzinfo] = None) -> tuple[dt.datetime, dt.datetime]:
    """When a reminder's calendar event goes on the calendar, as wall-clock times in `tz` (naive,
    the way _stamp attaches the zone back). A date still ahead keeps its 09:00; a date that is
    today or already past would land its event in the past, where the phone's alert never fires
    (Issue #466), so it moves to the next 09:00 after now — today when it is not yet 09:00,
    otherwise tomorrow. The twin of reminderStart in src/engine/local.ts; change the two together."""
    d = dt.date.fromisoformat(day)
    local = dt.datetime.fromtimestamp(at, tz).replace(tzinfo=None)
    start = _next_morning(local) if d <= local.date() else dt.datetime.combine(d, REMIND_AT)
    return start, start + LENGTH


def _due_line(day: str) -> str:
    """The original follow-up date, shown in every reminder's details so moving an overdue event to
    the next morning never hides when it actually came due ("Due 2 Dec."). The twin of dueLine in
    src/engine/local.ts; change the two together."""
    d = dt.date.fromisoformat(day)
    return f"Due {d.day} {MONTHS[d.month - 1]}."


def summary(job: dict) -> str:
    return f"Follow up: {job['title']} at {job['company']}"


def _posting_line(url: str) -> Optional[str]:
    """The "Posting: <url>" line shared by the follow-up and interview calendar details, or None
    when the url is not an http(s) address. The url field accepts any case of the scheme (see
    Tracker's _clean), so this check is case-insensitive too — the twin of postingLine in
    src/engine/local.ts; change the two together."""
    return f"Posting: {url}" if url.lower().startswith(("http://", "https://")) else None


def details(job: dict) -> str:
    lines = []
    if job.get("reminder_on"):
        lines.append(_due_line(job["reminder_on"]))
    lines.append(f"Stage: {job['stage_name']}.")
    if job.get("reminder_is_nudge"):
        lines.append("No follow-up date was set; this is when JobLedger's idle nudge fires if nothing happens first.")
    for c in job.get("contacts") or []:
        lines.append("Contact: " + ", ".join(x for x in (c["name"], c["role"], c["email"]) if x) + ".")
    line = _posting_line(job.get("url", ""))
    if line:
        lines.append(line)
    lines.append("From JobLedger.")
    return "\n".join(lines)


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\n").replace("\n", "\\n")


def _fold(line: str) -> str:
    """RFC 5545: lines over 75 octets continue on the next line after a space. Never split a UTF-8 character."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode()
        if len(cur) + len(b) > (75 if not out else 74):
            out.append(cur.decode())
            cur = b""
        cur += b
    out.append(cur.decode())
    return "\r\n ".join(out)


def _interview_times(iv: dict, tz: Optional[dt.tzinfo] = None) -> tuple[str, str]:
    """An interview's start and end as calendar stamps. With a zone, both are UTC instants (a trailing Z): the
    typed wall-clock time is read in that zone with fold=0, so a time in the spring gap moves forward by the
    gap and a time in the autumn repeat is its first occurrence, and the end is the start plus the minutes of
    real time, so the event keeps its length across a change. Without a zone they stay wall-clock ("floating").
    The twin of interviewLink in src/engine/local.ts; change the two together."""
    start = dt.datetime.fromisoformat(iv["starts_at"])
    if tz is None:
        return f"{start:%Y%m%dT%H%M%S}", f"{start + dt.timedelta(minutes=iv['minutes']):%Y%m%dT%H%M%S}"
    at = start.replace(tzinfo=tz).astimezone(dt.timezone.utc)
    return f"{at:%Y%m%dT%H%M%SZ}", f"{at + dt.timedelta(minutes=iv['minutes']):%Y%m%dT%H%M%SZ}"


def interview_summary(iv: dict, job: dict) -> str:
    return f"{iv.get('label') or 'Interview'}: {job['title']} at {job['company']}"


def interview_details(iv: dict, job: dict) -> str:
    lines = []
    if iv.get("place"):
        lines.append(f"Where: {iv['place']}")
    line = _posting_line(str(job.get("url", "")))
    if line:
        lines.append(line)
    lines.append("From JobLedger.")
    return "\n".join(lines)


def interview_link(iv: dict, job: dict, tz: Optional[dt.tzinfo] = None) -> str:
    start, end = _interview_times(iv, tz)
    q = {"action": "TEMPLATE", "text": interview_summary(iv, job), "dates": f"{start}/{end}",
         "details": interview_details(iv, job)}
    if iv.get("place"):
        q["location"] = iv["place"]
    return "https://calendar.google.com/calendar/render?" + urlencode(q)


def _stamp(local: dt.datetime, tz: Optional[dt.tzinfo]) -> str:
    """Wall-clock time as an iCalendar value: in UTC with a Z when the zone is known, otherwise "floating"
    (the calendar app then uses its own zone)."""
    if tz is None:
        return f"{local:%Y%m%dT%H%M%S}"
    return f"{local.replace(tzinfo=tz).astimezone(dt.timezone.utc):%Y%m%dT%H%M%SZ}"


def ics(jobs: Iterable[dict], stamp: float, interviews: Iterable[dict] = (), tz: Optional[dt.tzinfo] = None) -> str:
    """One VEVENT per job that has a reminder date, plus one per upcoming interview (alert an hour before).
    UIDs are stable, so importing again updates events in calendars that honor UIDs instead of adding copies."""
    now = dt.datetime.fromtimestamp(stamp, dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//JobLedger//Follow-ups//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "X-WR-CALNAME:JobLedger follow-ups"]
    for j in jobs:
        if not j.get("reminder_on"):
            continue
        start, end = _times(j["reminder_on"], stamp, tz)
        lines += ["BEGIN:VEVENT", f"UID:jobledger-job-{j['id']}@jobledger.local", f"DTSTAMP:{now}",
                  f"DTSTART:{_stamp(start, tz)}", f"DTEND:{_stamp(end, tz)}",
                  f"SUMMARY:{_esc(summary(j))}", f"DESCRIPTION:{_esc(details(j))}",
                  "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(summary(j))}", "TRIGGER:-PT0M", "END:VALARM",
                  "END:VEVENT"]
    for iv in interviews:
        start, end = _interview_times(iv, tz)
        job = {"company": iv["company"], "title": iv["title"], "url": iv.get("url", "")}
        lines += ["BEGIN:VEVENT", f"UID:jobledger-interview-{iv['id']}@jobledger.local", f"DTSTAMP:{now}",
                  f"DTSTART:{start}", f"DTEND:{end}",
                  f"SUMMARY:{_esc(interview_summary(iv, job))}", f"DESCRIPTION:{_esc(interview_details(iv, job))}"]
        if iv.get("place"):
            lines.append(f"LOCATION:{_esc(iv['place'])}")
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(interview_summary(iv, job))}", "TRIGGER:-PT60M", "END:VALARM",
                  "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(x) for x in lines) + "\r\n"


def google_link(job: dict, at: Optional[float] = None, tz: Optional[dt.tzinfo] = None) -> Optional[str]:
    """A link that opens Google Calendar (app or web) with the event filled in; the user taps Save.
    Nothing is sent until they open it. `at` is the clock the next 09:00 is worked out from; without
    one it reads the system clock. Passed the same clock the .ics is built with, the link and the
    file name the same instant."""
    if not job.get("reminder_on"):
        return None
    start, end = _times(job["reminder_on"], time.time() if at is None else at, tz)
    q = {"action": "TEMPLATE", "text": summary(job), "dates": f"{start:%Y%m%dT%H%M%S}/{end:%Y%m%dT%H%M%S}",
         "details": details(job)}
    return "https://calendar.google.com/calendar/render?" + urlencode(q)
