"""Phone setup through Tailscale, with the tailscale command faked."""
import contextlib, io, json, os, re, socket, sqlite3, stat, subprocess, sys, tempfile, unittest
from unittest import mock
from pathlib import Path

# `python3 tests/test_main.py` puts tests/ (not the repo root) on sys.path; add the root so
# `from jobledger...` resolves the same way it does under unittest discover.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jobledger import seed
from jobledger.__main__ import SetupError, load_demo, main, run_check, tailscale_up
from jobledger.db import SCHEMA_VERSION, Database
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


class Backup(unittest.TestCase):
    """`--backup PATH` with a real database file in a temporary folder. No server is started."""

    NOW = 1_800_000_000.0

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "jobs.sqlite3")
        self.out = os.path.join(self.dir.name, "backup.json")

    def seed(self):
        tracker = Tracker(Database(self.db), lambda: self.NOW)
        tracker.add_job({"company": "Acme", "title": "Analyst", "stage": 1})
        tracker.move(tracker.add_job({"company": "Globex", "title": "Clerk", "stage": 1})["id"], 2)
        tracker.set_resume("Ten years of ledgers.")
        return tracker

    def run_backup(self, target):
        """Returns (exit message or None, stdout, fake uvicorn.run)."""
        out = io.StringIO()
        with mock.patch.dict("os.environ", {"JL_DB": self.db}, clear=True), \
                mock.patch.object(sys, "argv", ["jobledger", "--backup", target]), \
                mock.patch("jobledger.__main__.uvicorn.run") as run, \
                contextlib.redirect_stdout(out):
            try:
                main()
            except SystemExit as e:
                return e.code, out.getvalue(), run
        return None, out.getvalue(), run

    def test_written_file_restores_through_tracker(self):
        source = self.seed()
        msg, out, run = self.run_backup(self.out)
        self.assertIsNone(msg)
        self.assertEqual(out, f"Backed up 2 jobs to {self.out}\n")
        run.assert_not_called()  # no port was bound
        with open(self.out, encoding="utf-8") as f:
            data = json.load(f)
        restored = Tracker(Database(), lambda: self.NOW)
        restored.restore(data)
        self.assertEqual(
            [(j["company"], j["stage"]) for j in restored.list_jobs(include_closed=True)],
            [(j["company"], j["stage"]) for j in source.list_jobs(include_closed=True)])
        self.assertEqual(restored.get_resume()["text"], "Ten years of ledgers.")

    def test_folder_gets_the_backup_filename(self):
        self.seed()
        msg, out, _ = self.run_backup(self.dir.name)
        self.assertIsNone(msg)
        # the day is the CLI's real clock (today), so only the shape of the name is fixed here
        m = re.fullmatch(r"Backed up 2 jobs to (.+)\n", out)
        self.assertIsNotNone(m, out)
        self.assertRegex(os.path.basename(m.group(1)), r"^jobledger-backup-\d{4}-\d{2}-\d{2}-2jobs\.json$")
        self.assertEqual(os.path.dirname(m.group(1)), self.dir.name)
        self.assertTrue(os.path.isfile(m.group(1)))

    def test_existing_file_is_never_overwritten(self):
        self.seed()
        with open(self.out, "w", encoding="utf-8") as f:
            f.write("my only copy")
        msg, out, run = self.run_backup(self.out)
        self.assertEqual(msg, f"Not backed up: a file already exists at {self.out}.")
        self.assertEqual(out, "")
        run.assert_not_called()
        with open(self.out, encoding="utf-8") as f:
            self.assertEqual(f.read(), "my only copy")

    def test_missing_database_is_refused_and_not_created(self):
        msg, out, run = self.run_backup(self.out)
        self.assertEqual(msg, f"No database at {self.db}")
        self.assertFalse(os.path.exists(self.db))
        self.assertFalse(os.path.exists(self.out))
        run.assert_not_called()

    def test_backup_file_is_owner_only(self):
        if os.name != "posix":
            self.skipTest("file modes are POSIX only")
        self.seed()
        msg, _, _ = self.run_backup(self.out)
        self.assertIsNone(msg)
        self.assertEqual(stat.S_IMODE(os.stat(self.out).st_mode), 0o600)

    def test_flag_without_a_path_is_refused(self):
        self.seed()
        with mock.patch.dict("os.environ", {"JL_DB": self.db}, clear=True), \
                mock.patch.object(sys, "argv", ["jobledger", "--backup"]):
            with self.assertRaisesRegex(SystemExit, "--backup needs a file name"):
                main()

class Check(unittest.TestCase):
    """`--check` with injected paths and a fake environment. Nothing is started and no database is created."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "jobs.sqlite3")
        self.dist = os.path.join(self.dir.name, "dist", "index.html")
        os.makedirs(os.path.dirname(self.dist))
        with open(self.dist, "w", encoding="utf-8") as f:
            f.write("<!doctype html>")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        Database(self.db).close()  # a real, current database

    def env(self, **kw):
        base = {"JL_DB": self.db, "JL_PORT": str(self.port), "JL_HOST": "127.0.0.1", "JL_TOKEN": "s3cret-value"}
        base.update(kw)
        return {k: v for k, v in base.items() if v is not None}

    def check(self, env, dist=None):
        """Returns (exit code, stdout lines). Patches the server so a start would be seen."""
        out = io.StringIO()
        with mock.patch("jobledger.__main__.uvicorn.run") as run, \
                mock.patch("jobledger.__main__.make_app") as make, \
                contextlib.redirect_stdout(out):
            code = run_check(env, self.dist if dist is None else dist)
        run.assert_not_called()
        make.assert_not_called()
        return code, out.getvalue().splitlines()

    def test_all_ok(self):
        code, lines = self.check(self.env())
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 4)
        self.assertTrue(all(line.startswith("OK ") for line in lines), lines)
        self.assertIn(f"schema version {SCHEMA_VERSION} is current", lines[0])
        self.assertIn(f"port: {self.port}", lines[2])
        self.assertIn("JL_TOKEN is set", lines[3])

    def test_token_is_never_printed(self):
        _, lines = self.check(self.env(JL_TOKEN="s3cret-value"))
        self.assertNotIn("s3cret-value", "\n".join(lines))

    def test_token_unset_is_reported_not_required(self):
        code, lines = self.check(self.env(JL_TOKEN=None))
        self.assertEqual(code, 0)
        self.assertTrue(lines[3].startswith("OK JL_TOKEN is not set"), lines)

    def test_missing_database_is_a_problem_and_is_not_created(self):
        code, lines = self.check(self.env(JL_DB=os.path.join(self.dir.name, "nope.sqlite3")))
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("PROBLEM database: no database at"), lines)
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "nope.sqlite3")))
        self.assertTrue(all(line.startswith("OK ") for line in lines[1:]), lines)

    def test_unreadable_database_is_a_problem(self):
        with open(self.db, "wb") as f:
            f.write(b"this is not sqlite at all" * 100)
        code, lines = self.check(self.env())
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("PROBLEM database:"), lines)

    def test_database_from_newer_jobledger_is_a_problem(self):
        con = sqlite3.connect(self.db)
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        con.commit()
        con.close()
        code, lines = self.check(self.env())
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("PROBLEM database:") and "Update JobLedger" in lines[0], lines)

    def test_missing_build_is_a_problem(self):
        code, lines = self.check(self.env(), dist=os.path.join(self.dir.name, "nobuild", "index.html"))
        self.assertEqual(code, 1)
        self.assertTrue(lines[1].startswith("PROBLEM build:") and "npm run build" in lines[1], lines)
        self.assertTrue(lines[0].startswith("OK "), lines)

    def test_busy_port_is_a_problem(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            port = other.getsockname()[1]
            code, lines = self.check(self.env(JL_PORT=str(port)))
        self.assertEqual(code, 1)
        self.assertTrue(lines[2].startswith(f"PROBLEM port: {port} is already in use"), lines)

    def test_invalid_port_is_a_problem_and_not_echoed(self):
        code, lines = self.check(self.env(JL_PORT="70000"))
        self.assertEqual(code, 1)
        self.assertTrue(lines[2].startswith("PROBLEM port: JL_PORT must be a number from 1 to 65535"), lines)
        self.assertNotIn("70000", lines[2])

    def test_every_problem_is_printed_and_exit_is_one(self):
        code, lines = self.check(self.env(JL_DB=os.path.join(self.dir.name, "none.sqlite3"), JL_PORT="abc"),
                                   dist=os.path.join(self.dir.name, "x.html"))
        self.assertEqual(code, 1)
        self.assertEqual([line.split(" ", 1)[0] for line in lines], ["PROBLEM", "PROBLEM", "PROBLEM", "OK"])

    def test_main_check_flag_runs_checks_and_exits(self):
        out = io.StringIO()
        with mock.patch.dict("os.environ", self.env(), clear=True), \
                mock.patch.object(sys, "argv", ["jobledger", "--check"]), \
                mock.patch("jobledger.__main__.DIST_INDEX", self.dist), \
                mock.patch("jobledger.__main__.uvicorn.run") as run, \
                contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as cm:
                main()
        self.assertEqual(cm.exception.code, 0)
        run.assert_not_called()
        self.assertEqual(len(out.getvalue().splitlines()), 4)



if __name__ == "__main__":
    unittest.main()
