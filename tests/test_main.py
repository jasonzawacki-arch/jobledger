"""Phone setup through Tailscale, with the tailscale command faked."""
import contextlib, io, json, socket, subprocess, sys, tempfile, unittest
from unittest import mock
from pathlib import Path

# `python3 tests/test_main.py` puts tests/ (not the repo root) on sys.path; add the root so
# `from jobledger...` resolves the same way it does under unittest discover.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jobledger import seed
from jobledger.__main__ import SetupError, load_demo, main, tailscale_up
from jobledger.db import Database
from jobledger.service import Tracker


def fake(status=None, status_rc=0, serve_rc=0, serve_err="", serve_status="No serve config", serve_status_rc=0):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if cmd[1] == "status":
            return subprocess.CompletedProcess(cmd, status_rc, json.dumps(status) if status is not None else "", "")
        if cmd[1:3] == ["serve", "status"]:
            return subprocess.CompletedProcess(cmd, serve_status_rc, serve_status, "")
        return subprocess.CompletedProcess(cmd, serve_rc, "", serve_err)
    return run, calls


RUNNING = {"BackendState": "Running", "Self": {"DNSName": "Laptop.tail1234.ts.net."}}
which = lambda name: "/usr/bin/tailscale"
SERVE = ["/usr/bin/tailscale", "serve", "--bg", "--https=443", "http://127.0.0.1:8123"]


class Tailscale(unittest.TestCase):
    def test_success(self):
        run, calls = fake(RUNNING)
        name, off = tailscale_up(8123, run=run, which=which)
        self.assertEqual(name, "laptop.tail1234.ts.net")
        self.assertEqual(calls[-1], SERVE)
        self.assertEqual(off, calls[-1] + ["off"])

    def test_443_taken_by_another_app_is_refused(self):
        taken = ("https://laptop.tail1234.ts.net (tailnet only)\n"
                 "|-- / proxy http://127.0.0.1:9000\n")
        run, calls = fake(RUNNING, serve_status=taken)
        with self.assertRaisesRegex(SetupError, "already serves something else on HTTPS port 443"):
            tailscale_up(8123, run=run, which=which)
        self.assertNotIn(SERVE, calls)
        self.assertFalse(any("--bg" in c for c in calls))

    def test_443_pointing_at_this_port_is_fine(self):
        ours = "https://laptop.tail1234.ts.net (tailnet only)\n|-- / proxy http://127.0.0.1:8123\n"
        run, calls = fake(RUNNING, serve_status=ours)
        name, _ = tailscale_up(8123, run=run, which=which)
        self.assertEqual(name, "laptop.tail1234.ts.net")
        self.assertEqual(calls[-1], SERVE)

    def test_other_port_does_not_count_as_443(self):
        other = "https://laptop.tail1234.ts.net:8443 (tailnet only)\n|-- / proxy http://127.0.0.1:9000\n"
        run, calls = fake(RUNNING, serve_status=other)
        tailscale_up(8123, run=run, which=which)
        self.assertEqual(calls[-1], SERVE)

    def test_serve_status_failure_is_treated_as_free(self):
        run, calls = fake(RUNNING, serve_status="", serve_status_rc=1)
        name, _ = tailscale_up(8123, run=run, which=which)
        self.assertEqual(name, "laptop.tail1234.ts.net")
        self.assertEqual(calls[-1], SERVE)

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


class Startup(unittest.TestCase):
    """`main` with uvicorn and the Tailscale helper faked: nothing actually listens or serves."""

    def start(self, env, argv=("jobledger",)):
        """Run main() with env; returns (exit message or None, fake uvicorn.run, fake tailscale_up)."""
        ts = mock.Mock(return_value=("laptop.tail1234.ts.net", ["off"]))
        with mock.patch.dict("os.environ", env, clear=True), \
                mock.patch.object(sys, "argv", list(argv)), \
                mock.patch("jobledger.__main__.make_app", return_value=mock.Mock()), \
                mock.patch("jobledger.__main__.uvicorn.run") as run, \
                mock.patch("jobledger.__main__.tailscale_up", ts), \
                mock.patch("jobledger.__main__.subprocess.run"), \
                contextlib.redirect_stdout(io.StringIO()):
            try:
                main()
            except SystemExit as e:
                return e.code, run, ts
        return None, run, ts

    def test_port_must_be_a_number(self):
        for raw in ("abc", "", "80.5"):
            msg, run, ts = self.start({"JL_PORT": raw})
            self.assertEqual(msg, "JL_PORT must be a number from 1 to 65535")
            run.assert_not_called()

    def test_port_out_of_range(self):
        for raw in ("0", "65536", "-1"):
            msg, run, ts = self.start({"JL_PORT": raw})
            self.assertEqual(msg, "JL_PORT must be a number from 1 to 65535")
            run.assert_not_called()

    def test_bad_port_is_refused_before_tailscale(self):
        msg, run, ts = self.start({"JL_PORT": "abc"}, argv=("jobledger", "--tailscale"))
        self.assertEqual(msg, "JL_PORT must be a number from 1 to 65535")
        ts.assert_not_called()

    def test_busy_port_is_refused_before_tailscale(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            port = other.getsockname()[1]
            msg, run, ts = self.start({"JL_PORT": str(port), "JL_HOST": "127.0.0.1"}, argv=("jobledger", "--tailscale"))
        self.assertEqual(msg, f"Port {port} is already in use. Close the other JobLedger or set JL_PORT to another number.")
        ts.assert_not_called()
        run.assert_not_called()

    def test_busy_default_port_message_names_8000(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as other:
            try:
                other.bind(("127.0.0.1", 8000))
            except OSError:
                self.skipTest("port 8000 is in use on this machine")
            other.listen()
            msg, run, ts = self.start({"JL_HOST": "127.0.0.1"})
        self.assertEqual(msg, "Port 8000 is already in use. Close the other JobLedger or set JL_PORT to another number.")
        run.assert_not_called()

    def test_free_port_starts_the_server(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        msg, run, ts = self.start({"JL_PORT": str(port), "JL_HOST": "127.0.0.1"})
        self.assertIsNone(msg)
        self.assertEqual(run.call_args.kwargs["port"], port)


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


class Durability(unittest.TestCase):
    def test_file_database_is_wal_with_synchronous_normal(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(str(Path(d) / "ledger.db"))
            try:
                self.assertEqual(db.conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
                self.assertEqual(db.conn.execute("PRAGMA synchronous").fetchone()[0], 1)  # 1 = NORMAL
            finally:
                db.close()

    def test_memory_database_synchronous_is_unchanged(self):
        db = Database()
        try:
            self.assertEqual(db.conn.execute("PRAGMA synchronous").fetchone()[0], 2)  # 2 = FULL, SQLite's default
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
