"""The phone engine (src/engine/local.ts) reimplements every rule in jobledger/service.py by hand.

This runs one scripted sequence of API operations through both the Python server (its ASGI app) and
the TypeScript Engine, on a fixed clock, and compares each response field by field — status, JSON
bodies, and the exact text of downloads — so drift in validation, stage moves, follow-up logic, CSV
import, restore or routing (including method enforcement) shows up here. Skipped without Node, like
tests/test_matcher_parity.py.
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
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_service_parity.py` runs like `unittest discover`
from jobledger.api import make_app  # noqa: E402

NODE = shutil.which("node")
T0 = 1_800_000_000.0  # 2027-01-15 08:00 UTC, the fixed start tests/test_service.py uses


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


def asgi_call(app, method, path, body=None):
    """One request through the Starlette app with no network: returns {status, headers, body}."""
    parts = urlsplit(path)
    raw = b"" if body is None else json.dumps(body).encode()
    scope = {
        "type": "http", "http_version": "1.1", "method": method, "scheme": "http",
        "path": parts.path, "raw_path": parts.path.encode(), "query_string": parts.query.encode(),
        "root_path": "",
        "headers": [(b"host", b"localhost"), (b"content-type", b"application/json"),
                    (b"content-length", str(len(raw)).encode())],
        "server": ("localhost", 80), "client": ("127.0.0.1", 12345),
    }

    async def call():
        res = {"status": 0, "headers": [], "body": b""}
        state = {"sent": False}

        async def receive():
            if not state["sent"]:
                state["sent"] = True
                return {"type": "http.request", "body": raw, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.start":
                res["status"] = message["status"]
                res["headers"] = message.get("headers", [])
            elif message["type"] == "http.response.body":
                res["body"] += message.get("body", b"")

        await app(scope, receive, send)
        return res

    return asyncio.run(call())


def response_value(res):
    """(status, parsed JSON or text) — the same shape the TS harness reports."""
    ctype = ""
    for key, value in res["headers"]:
        if key == b"content-type":
            ctype = value.decode().lower()
    if "application/json" in ctype:
        return res["status"], json.loads(res["body"] or b"null")
    return res["status"], res["body"].decode()


OPS = [
    {"method": "POST", "path": "/api/jobs",
     "body": {"company": "Northwind Analytics", "title": "Data Analyst", "stage": 1, "source": "LinkedIn",
              "location": "Remote", "url": "https://example.com/j1"}},
    {"method": "POST", "path": "/api/jobs", "body": {"company": "Fabrikam Logistics", "title": "Operations Analyst"}},
    {"method": "PATCH", "path": "/api/jobs/1", "body": {"pay": "$85-100k", "follow_up_on": "2027-02-01"}},
    {"method": "POST", "path": "/api/jobs/1/move", "body": {"stage": 2}},
    {"method": "POST", "path": "/api/jobs/1/notes", "body": {"text": "Spoke with the recruiter"}},
    {"method": "POST", "path": "/api/jobs/1/contacts",
     "body": {"name": "Dana Lee", "role": "Recruiter", "email": "dana@example.com"}},
    {"method": "PATCH", "path": "/api/jobs/1/contacts/1", "body": {"last_contacted_on": "2027-01-10"}},
    {"method": "POST", "path": "/api/jobs/1/prep/defaults"},
    {"method": "POST", "path": "/api/jobs/1/prep", "body": {"text": "Bring references"}},
    {"method": "PATCH", "path": "/api/jobs/1/prep/1", "body": {"done": True}},
    {"method": "POST", "path": "/api/jobs/1/interviews",
     "body": {"starts_at": "2027-02-20T10:00", "label": "Panel", "place": "Room 4"}},
    {"method": "POST", "path": "/api/jobs/2/close", "body": {"reason": "rejected"}},
    {"method": "POST", "path": "/api/jobs/2/reopen"},
    {"method": "POST", "path": "/api/import",
     "body": {"csv": "company,title,stage,status\nContoso Health,BI Developer,Screen,active\n"}},
    {"method": "GET", "path": "/api/jobs/1"},
    {"method": "GET", "path": "/api/jobs?closed=1"},
    {"method": "GET", "path": "/api/pulse"},
    {"method": "GET", "path": "/api/jobs/1/calendar.ics"},
    {"method": "GET", "path": "/api/calendar.ics"},
    {"method": "GET", "path": "/api/export.csv"},
    {"method": "GET", "path": "/api/backup"},
    # The router must refuse a method the path does not allow, exactly like Starlette (405), without mutating.
    {"method": "GET", "path": "/api/jobs/1/move"},
    {"method": "GET", "path": "/api/import"},
    {"method": "POST", "path": "/api/pulse"},
    {"method": "DELETE", "path": "/api/jobs/1/notes"},
    {"method": "PUT", "path": "/api/jobs/1"},
    {"method": "GET", "path": "/api/jobs/1"},
]


@unittest.skipUnless(NODE, "needs node")
class ServiceParity(unittest.TestCase):
    def python_responses(self, ops):
        app = make_app(clock=Clock(), tz=dt.timezone.utc)
        try:
            return [response_value(asgi_call(app, op["method"], op["path"], op.get("body"))) for op in ops]
        finally:
            app.state.db.close()

    def ts_responses(self, ops):
        spec = json.dumps({"clock": T0, "ops": ops})
        out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/engine/local.ts"), "__engine__"],
                             input=spec, capture_output=True, text=True, timeout=120, cwd=ROOT,
                             env={**os.environ, "TZ": "UTC"})
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)["responses"]

    def assert_parity(self, ops):
        py, ts = self.python_responses(ops), self.ts_responses(ops)
        self.assertEqual(len(py), len(ts))
        for op, (pstatus, pvalue), t in zip(ops, py, ts):
            where = f"{op['method']} {op['path']}"
            self.assertEqual(t["status"], pstatus, f"{where}: status")
            tvalue = t["json"] if t["json"] is not None else t["text"]
            self.assertEqual(tvalue, pvalue, f"{where}: response")
        return py, ts

    def test_operations_agree(self):
        py, _ = self.assert_parity(OPS)
        # The 405 refusals in the middle must not have changed anything: the last read equals the first get.
        reads = [i for i, op in enumerate(OPS) if op["method"] == "GET" and op["path"] == "/api/jobs/1"]
        self.assertEqual(len(reads), 2)
        self.assertEqual(py[reads[0]][1], py[reads[-1]][1])

    def test_backup_and_restore_agree(self):
        setup = [
            {"method": "POST", "path": "/api/jobs",
             "body": {"company": "Northwind Analytics", "title": "Data Analyst", "stage": 1, "source": "LinkedIn"}},
            {"method": "POST", "path": "/api/jobs/1/move", "body": {"stage": 3}},
            {"method": "POST", "path": "/api/jobs/1/notes", "body": {"text": "Called back"}},
        ]
        app = make_app(clock=Clock(), tz=dt.timezone.utc)
        try:
            for op in setup:
                asgi_call(app, op["method"], op["path"], op.get("body"))
            status, backup = response_value(asgi_call(app, "GET", "/api/backup"))
        finally:
            app.state.db.close()
        self.assertEqual(status, 200)
        # Both sides restore the same backup and then must report the same jobs back.
        self.assert_parity(setup + [
            {"method": "POST", "path": "/api/restore", "body": backup},
            {"method": "GET", "path": "/api/jobs?closed=1"},
        ])


if __name__ == "__main__":
    unittest.main()
