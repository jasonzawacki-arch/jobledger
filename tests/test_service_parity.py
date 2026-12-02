"""The phone engine (src/engine/local.ts) must answer exactly as the server does.

Every request in the scripted sequences below is sent twice: once through the real Starlette app (its
router, its status codes, its error messages) and once through the phone engine, both on the same fixed
clock. Any difference in status or body fails the test. Skipped when Node is not installed.
"""
import asyncio
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_service_parity.py` runs like `unittest discover`
from jobledger.api import make_app  # noqa: E402

NODE = shutil.which("node")
T0 = 1_800_000_000.0  # 2027-01-15T08:00:00Z, a Friday
DAY = 86400


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


def call(app, op):
    """One request through the app, in process, exactly as uvicorn would dispatch it."""
    method, path = op["method"], op["path"]
    raw = b"" if op.get("body") is None else json.dumps(op["body"]).encode()
    headers = [(b"host", b"localhost")]
    if raw:
        headers.append((b"content-type", b"application/json"))
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
             "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
             "query_string": op.get("query", "").encode(), "root_path": "", "headers": headers,
             "client": ("127.0.0.1", 40000), "server": ("localhost", 8000)}
    sent = []

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    ctype = dict(start.get("headers", [])).get(b"content-type", b"").decode("latin-1")
    if not payload:
        body = None
    elif ctype.startswith("application/json"):
        body = json.loads(payload)
    else:
        body = payload.decode("utf-8")
    return {"status": start["status"], "body": body}


def script():
    """One working session: add, patch, move, close, reopen, notes, contacts, prep, interviews,
    pulse, import, calendar, export, backup, plus the errors along the way."""
    t3, t4, t5, t15 = T0 + 3 * DAY, T0 + 4 * DAY, T0 + 5 * DAY, T0 + 15 * DAY
    return [
        {"method": "POST", "path": "/api/jobs", "body": {
            "company": "Acme, Inc.", "title": "Data Analyst", "location": "Boston", "pay": "$90,000",
            "url": "https://example.com/jobs/1", "posted_on": "2027-01-10",
            "description": "Requirements:\n- SQL\n- Tableau", "source": "LinkedIn"}},
        {"method": "POST", "path": "/api/jobs", "body": {"company": "Globex", "title": "Analyst", "stage": 1, "source": "Referral"}},
        {"method": "POST", "path": "/api/jobs", "body": {"company": "", "title": "x"}},
        {"method": "POST", "path": "/api/jobs", "body": {"company": "A", "title": "x", "stage": 2}},
        {"method": "GET", "path": "/api/jobs"},
        {"method": "GET", "path": "/api/jobs/1/move"},  # the server answers 405 here, and so must the phone
        {"method": "PUT", "path": "/api/jobs/2"},
        {"method": "DELETE", "path": "/api/jobs/2/notes"},
        {"method": "POST", "path": "/api/pulse"},
        {"method": "PATCH", "path": "/api/jobs/2", "body": {"stage": 2, "follow_up_on": "2027-02-01"}},
        {"method": "PATCH", "path": "/api/jobs/2", "body": {"follow_up_on": "soon"}},
        {"method": "POST", "path": "/api/jobs/2/notes", "body": {"text": "  emailed recruiter  "}},
        {"method": "POST", "path": "/api/jobs/2/notes", "body": {"text": "   "}},
        {"method": "POST", "path": "/api/jobs/2/move", "body": {"stage": 3}, "at": t3},
        {"method": "POST", "path": "/api/jobs/2/close", "body": {"reason": "rejected"}, "at": t4},
        {"method": "POST", "path": "/api/jobs/2/reopen", "at": t5},
        {"method": "GET", "path": "/api/jobs/2", "at": t5},
        {"method": "POST", "path": "/api/jobs/2/contacts", "at": t5, "body": {
            "name": "Dana Ruiz", "role": "Recruiter", "email": "dana@globex.example", "last_contacted_on": "2027-01-12"}},
        {"method": "PATCH", "path": "/api/jobs/2/contacts/1", "body": {"role": "Talent"}, "at": t5},
        {"method": "POST", "path": "/api/jobs/2/contacts", "body": {"name": "Bad", "email": "nope"}, "at": t5},
        {"method": "POST", "path": "/api/jobs/2/prep", "body": {"text": "Bring references"}, "at": t5},
        {"method": "POST", "path": "/api/jobs/2/prep/defaults", "at": t5},
        {"method": "PATCH", "path": "/api/jobs/2/prep/2", "body": {"done": True}, "at": t5},
        {"method": "POST", "path": "/api/jobs/2/interviews", "at": t5, "body": {
            "starts_at": "2027-01-20T14:30", "minutes": 45, "label": "Phone screen", "place": "Room 4, 1 Main St"}},
        {"method": "PATCH", "path": "/api/jobs/2/interviews/1", "body": {"starts_at": "2027-01-21T09:00"}, "at": t5},
        {"method": "GET", "path": "/api/pulse", "at": t15},
        {"method": "POST", "path": "/api/import", "at": t15, "body": {
            "csv": "company,title,stage,status\nImport Co,Analyst,Screen,active\nImport Two,PM,,\n"}},
        {"method": "POST", "path": "/api/import", "at": t15, "body": {"csv": "company,title\nGood,Row\n,Bad\n"}},
        {"method": "GET", "path": "/api/jobs", "query": "closed=1", "at": t15},
        {"method": "GET", "path": "/api/jobs/2/calendar.ics", "at": t15},
        {"method": "GET", "path": "/api/calendar.ics", "at": t15},
        {"method": "GET", "path": "/api/export.csv", "at": t15},
        {"method": "GET", "path": "/api/backup", "at": t15},
        {"method": "GET", "path": "/api/jobs/999"},
    ]


def restore_script():
    """A backup restored into a fresh store: every kind of record, then the whole state read back."""
    job = {"id": 7, "company": "Restored Co", "title": "Engineer", "location": "Remote", "pay": "",
           "url": "", "posted_on": "", "description": "- Python", "stage": 2, "max_stage": 3,
           "closed_reason": None, "follow_up_on": "2027-02-05", "stage_changed_at": T0 - 3 * DAY,
           "created_at": T0 - 5 * DAY, "updated_at": T0 - 3 * DAY, "source": "Referral"}
    backup = {"app": "jobledger", "version": 1, "exported_at": T0 - DAY,
              "jobs": [job],
              "events": [{"id": 1, "job_id": 7, "at": T0 - 5 * DAY, "kind": "created", "text": "Applied."},
                         {"id": 2, "job_id": 7, "at": T0 - 3 * DAY, "kind": "stage", "text": "Moved from Applied to Screen."}],
              "contacts": [{"id": 1, "job_id": 7, "name": "Dana", "role": "Recruiter", "email": "d@example.com",
                            "last_contacted_on": "2027-01-10"}],
              "prep": [{"id": 1, "job_id": 7, "text": "Read the posting", "done": 0, "position": 1}],
              "interviews": [{"id": 1, "job_id": 7, "starts_at": "2027-02-05T10:00", "minutes": 30, "label": "Panel", "place": ""}],
              "resume": "- Python\n- SQL\n"}
    bad = json.loads(json.dumps(backup))
    del bad["jobs"][0]["title"]
    return [
        {"method": "POST", "path": "/api/restore", "body": backup},
        {"method": "GET", "path": "/api/jobs/7"},
        {"method": "GET", "path": "/api/jobs", "query": "closed=1"},
        {"method": "GET", "path": "/api/backup"},
        {"method": "GET", "path": "/api/jobs/7/calendar.ics"},
        {"method": "POST", "path": "/api/restore", "body": {"app": "other", "version": 1}},
        {"method": "POST", "path": "/api/restore", "body": bad},
        {"method": "GET", "path": "/api/jobs/7"},
    ]


@unittest.skipUnless(NODE, "needs node")
class Parity(unittest.TestCase):
    def server(self, ops):
        clock = Clock()
        app = make_app(clock=clock, tz=dt.timezone.utc)
        out = []
        try:
            for op in ops:
                if "at" in op:
                    clock.t = op["at"]
                out.append(call(app, op))
        finally:
            app.state.db.close()
        return out

    def engine(self, ops):
        # ts_eval.mjs takes a list of argument lists, so wrap the one input object in a one-element call.
        out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/engine/parity_harness.ts"), "run"],
                             input=json.dumps([[{"start": T0, "ops": ops}]]), capture_output=True, text=True,
                             timeout=180, cwd=ROOT, env={**os.environ, "TZ": "UTC"})
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)[0]

    def compare(self, ops):
        want = self.server(ops)
        got = self.engine(ops)
        self.assertEqual(len(got), len(want))
        for n, (op, a, b) in enumerate(zip(ops, want, got), start=1):
            with self.subTest(step=n, method=op["method"], path=op["path"]):
                self.assertEqual(b, a)

    def test_scripted_session(self):
        self.compare(script())

    def test_restore_into_a_fresh_store(self):
        self.compare(restore_script())

    def test_wrong_methods_are_refused(self):
        """A wrong method on a route the server restricts is a 405 from both, before any handler runs —
        never silently run as GET. Routes the server leaves open (no methods=) accept any method, so they
        are not in this list."""
        self.compare([
            {"method": "GET", "path": "/api/jobs/1/move"},
            {"method": "PUT", "path": "/api/jobs"},
            {"method": "GET", "path": "/api/import"},
            {"method": "PATCH", "path": "/api/jobs/1/notes"},
            {"method": "POST", "path": "/api/resume"},
            {"method": "DELETE", "path": "/api/posting"},
            {"method": "GET", "path": "/api/jobs/1/contacts"},
        ])


if __name__ == "__main__":
    unittest.main()
