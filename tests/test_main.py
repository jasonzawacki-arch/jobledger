"""Phone setup through Tailscale, with the tailscale command faked."""
import contextlib, io, json, subprocess, sys, unittest
from unittest import mock
from pathlib import Path

# `python3 tests/test_main.py` puts tests/ (not the repo root) on sys.path; add the root so
# `from jobledger...` resolves the same way it does under unittest discover.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jobledger import seed
from jobledger.__main__ import SetupError, load_demo, tailscale_up
from jobledger.db import Database
from jobledger.service import Tracker


def fake(status=None, status_rc=0, serve_rc=0, serve_err=""):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if cmd[1] == "status":
            return subprocess.CompletedProcess(cmd, status_rc, json.dumps(status) if status is not None else "", "")
        return subprocess.CompletedProcess(cmd, serve_rc, "", serve_err)
    return run, calls


RUNNING = {"BackendState": "Running", "Self": {"DNSName": "Laptop.tail1234.ts.net."}}
which = lambda name: "/usr/bin/tailscale"


class Tailscale(unittest.TestCase):
    def test_success(self):
        run, calls = fake(RUNNING)
        name, off = tailscale_up(8123, run=run, which=which)
        self.assertEqual(name, "laptop.tail1234.ts.net")
        self.assertEqual(calls[-1], ["/usr/bin/tailscale", "serve", "--bg", "--https=443", "http://127.0.0.1:8123"])
        self.assertEqual(off, calls[-1] + ["off"])

    def test_not_installed(self):
        run, calls = fake(RUNNING)
        with self.assertRaisesRegex(SetupError, "not installed"):
            tailscale_up(8000, run=run, which=lambda n: None)
        self.assertEqual(calls, [])

    def test_not_connected(self):
        for st, rc in (({"BackendState": "NeedsLogin"}, 0), (None, 1)):
            run, calls = fake(st, status_rc=rc)
            with self.assertRaisesRegex(SetupError, "not connected"):
                tailscale_up(8000, run=run, which=which)
            self.assertEqual(len(calls), 1)  # never tried to serve

    def test_no_dns_name(self):
        run, _ = fake({"BackendState": "Running", "Self": {}})
        with self.assertRaisesRegex(SetupError, "MagicDNS"):
            tailscale_up(8000, run=run, which=which)

    def test_serve_fails_shows_why(self):
        run, _ = fake(RUNNING, serve_rc=1, serve_err="HTTPS is not enabled for your tailnet")
        with self.assertRaisesRegex(SetupError, "(?s)turn on HTTPS.*not enabled for your tailnet"):
            tailscale_up(8000, run=run, which=which)


class DemoGuard(unittest.TestCase):
    def setUp(self):
        self.now = 1_800_000_000.0
        self.tracker = Tracker(Database(), lambda: self.now)

    def test_real_board_is_left_alone(self):
        self.tracker.add_job({"company": "Real Co", "title": "Analyst", "stage": 1})
        before = self.tracker.list_jobs(include_closed=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            load_demo(self.tracker)
        self.assertEqual(self.tracker.list_jobs(include_closed=True), before)
        self.assertIn("Database is not empty; skipping demo data.", out.getvalue())

    def test_empty_board_twice_adds_once(self):
        with contextlib.redirect_stdout(io.StringIO()):
            load_demo(self.tracker)
            count = len(self.tracker.list_jobs(include_closed=True))
            load_demo(self.tracker)
        self.assertGreater(count, 0)
        self.assertEqual(len(self.tracker.list_jobs(include_closed=True)), count)

    def test_clock_restored_after_load(self):
        clock = self.tracker.clock
        with contextlib.redirect_stdout(io.StringIO()):
            load_demo(self.tracker)
        self.assertIs(self.tracker.clock, clock)

    def test_clock_restored_when_a_seed_row_raises(self):
        clock = self.tracker.clock
        bad = seed.DEMO[:2] + [("Broken Co",)]  # the second good row moves the clock, then this one fails to unpack
        with mock.patch("jobledger.__main__.DEMO", bad), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(ValueError):
                load_demo(self.tracker)
        self.assertIs(self.tracker.clock, clock)


if __name__ == "__main__":
    unittest.main()
