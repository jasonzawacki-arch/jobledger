"""Run with: python -m jobledger   (env: JL_DB, JL_TOKEN, JL_HOST, JL_PORT, JL_HOSTS, JL_TZ, JL_ORIGINS; flags: --demo, --tailscale, --backup PATH, --check)"""
from __future__ import annotations

import datetime as dt
import errno
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import zoneinfo
from pathlib import Path

import uvicorn

from .api import make_app
from .db import SCHEMA_VERSION, Database, private_db_files
from .seed import DAY, DEMO, DEMO_POSTINGS, DEMO_RESUME
from .service import Tracker


def load_demo(tracker) -> None:
    if tracker.list_jobs(include_closed=True):
        print("Database is not empty; skipping demo data.")
        return
    real = tracker.clock
    now = real()
    try:  # the loop swaps the clock for past dates; a bad seed row must not leave the tracker on one
        for company, title, location, pay, stage, ago, closed, follow, note in DEMO:
            tracker.clock = lambda t=now - ago * DAY: t
            j = tracker.add_job({"company": company, "title": title, "location": location, "pay": pay, "stage": min(stage, 1), "description": DEMO_POSTINGS.get(company, "")})
            for s in range(2, stage + 1):
                tracker.clock = lambda t=now - ago * DAY + s * 3 * DAY: min(t, now)
                tracker.move(j["id"], s)
            if note:
                tracker.add_note(j["id"], note)
            if closed:
                tracker.close(j["id"], closed)
            if follow is not None:
                tracker.clock = real
                d = dt.datetime.fromtimestamp(now + follow * DAY, tracker.tz).date().isoformat()
                tracker.update_job(j["id"], {"follow_up_on": d})
        tracker.clock = real
        srcs = ["LinkedIn", "Referral", "Company site", "LinkedIn", "Indeed", "Recruiter"]
        for i, j in enumerate(tracker.list_jobs(include_closed=True)):
            tracker.update_job(j["id"], {"source": srcs[i % len(srcs)]})
            if j["stage"] == 3 and not j["closed_reason"]:
                day = dt.datetime.fromtimestamp(now + 3 * DAY, tracker.tz).date()
                tracker.add_interview(j["id"], {"starts_at": f"{day.isoformat()}T10:00", "minutes": 60, "label": "Final round with the hiring manager",
                                                "place": "https://meet.example.com/demo"})
        if not tracker.get_resume()["text"]:
            tracker.set_resume(DEMO_RESUME)
    finally:
        tracker.clock = real


def time_zone():
    name = os.environ.get("JL_TZ", "").strip()
    if not name:
        return None  # this computer's own time zone
    try:
        return zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        sys.exit(f"JL_TZ={name!r} is not a time zone name like America/New_York")


class SetupError(Exception):
    pass


def _serve_443_taken(st, target: str) -> bool:
    """True when `tailscale serve status` shows a handler on HTTPS port 443 that doesn't proxy to `target`.
    Best effort: if the status can't be read, 443 counts as free."""
    if st.returncode != 0:
        return False
    on_443 = False
    for line in (st.stdout or "").splitlines():
        words = line.split()
        if not words or line.startswith("#"):
            continue
        if words[0].startswith("https://"):
            on_443 = words[0][len("https://"):].partition(":")[2] in ("", "443")  # a new site starts here
        elif on_443 and target not in words:
            return True  # serving something else on 443; `serve --bg --https=443` would replace it
    return False


def tailscale_up(port: int, run=subprocess.run, which=shutil.which) -> tuple[str, list[str]]:
    """Serve http://127.0.0.1:<port> over HTTPS to your own Tailscale devices.
    Returns the HTTPS host name and the command that turns it off again."""
    exe = which("tailscale")
    if not exe:
        raise SetupError("Tailscale is not installed on this computer. Get it at https://tailscale.com/download, sign in, and try again.")
    st = run([exe, "status", "--json"], capture_output=True, text=True)
    try:
        info = json.loads(st.stdout or "{}")
    except ValueError:
        info = {}
    if st.returncode != 0 or info.get("BackendState") != "Running":
        raise SetupError("Tailscale is not connected. Open Tailscale on this computer, sign in, and try again.")
    name = (info.get("Self") or {}).get("DNSName", "").rstrip(".").lower()
    if not name:
        raise SetupError("Tailscale did not report this computer's name. Turn on MagicDNS in the Tailscale admin console.")
    target = f"http://127.0.0.1:{port}"
    if _serve_443_taken(run([exe, "serve", "status"], capture_output=True, text=True), target):
        raise SetupError("Tailscale already serves something else on HTTPS port 443 on this computer. "
                         "Turn that off first or run JobLedger without --tailscale.")
    cmd = [exe, "serve", "--bg", "--https=443", target]
    sv = run(cmd, capture_output=True, text=True)
    if sv.returncode != 0:
        out = (sv.stderr or sv.stdout or "").strip()
        raise SetupError("Tailscale could not start HTTPS. If it mentions HTTPS certificates, turn on HTTPS in the "
                         "Tailscale admin console (DNS page) and try again." + (f"\n\n{out}" if out else ""))
    return name, cmd + ["off"]


def parse_port(raw: str) -> int | None:
    try:
        port = int(raw)
    except ValueError:
        return None
    return port if 1 <= port <= 65535 else None


def port_from_env() -> int:
    port = parse_port(os.environ.get("JL_PORT", "8000"))
    if port is None:
        sys.exit("JL_PORT must be a number from 1 to 65535")
    return port


def port_in_use(host: str, port: int) -> bool:
    """True when another program already holds host:port. SO_REUSEADDR matches uvicorn, so a port
    that only has old closed connections still counts as free."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError as e:
            return e.errno == errno.EADDRINUSE
    return False


DIST_INDEX = Path(__file__).resolve().parent.parent / "dist" / "index.html"  # the built UI, as api.py finds it


def check_database(db_path: str) -> tuple[bool, str]:
    """Opens the database read-only, so a check never creates or changes it."""
    if not os.path.exists(db_path):
        return False, (f"database: no database at {db_path}. Start JobLedger once (python -m jobledger) to create it, "
                       "or set JL_DB to the right file.")
    try:
        con = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
    except sqlite3.Error as e:
        return False, f"database: could not open {db_path} ({e}). Check that the file is there and readable."
    try:
        v = con.execute("PRAGMA user_version").fetchone()[0]
    except sqlite3.Error as e:
        return False, (f"database: {db_path} could not be read ({e}). Close any other program using it, "
                       "or check that it is a JobLedger database.")
    finally:
        con.close()
    if v > SCHEMA_VERSION:
        return False, (f"database: {db_path} is schema {v}, from a newer JobLedger (this one reads {SCHEMA_VERSION}). "
                       "Update JobLedger.")
    if v == SCHEMA_VERSION:
        return True, f"database: {db_path} opens read-only; schema version {v} is current."
    return True, (f"database: {db_path} opens read-only; schema version {v}. "
                  f"JobLedger upgrades it to {SCHEMA_VERSION} when it starts.")


def check_build(index) -> tuple[bool, str]:
    if os.path.isfile(index):
        return True, f"build: {index} is there."
    return False, f"build: {index} is missing. Run `npm run build` in the JobLedger folder."


def check_port(env) -> tuple[bool, str]:
    raw = env.get("JL_PORT", "8000")
    port = parse_port(raw)
    if port is None:
        return False, "port: JL_PORT must be a number from 1 to 65535. Set it to a number such as 8000, or remove it."
    host = env.get("JL_HOST", "127.0.0.1")
    if port_in_use(host, port):
        return False, f"port: {port} is already in use. Close the other JobLedger or set JL_PORT to another number."
    return True, f"port: {port} on {host} is free."


def check_token(env) -> tuple[bool, str]:
    """Reported, never required. The value itself is never printed."""
    if env.get("JL_TOKEN"):
        return True, "JL_TOKEN is set (value not shown)."
    return True, "JL_TOKEN is not set: anyone who can reach the address can use JobLedger. Set it to require a password."


def run_check(env, dist_index) -> int:
    """`--check`: prints one OK or PROBLEM line per setting, in order, and returns 1 if any is a PROBLEM.
    Starts nothing and creates nothing."""
    results = [
        check_database(env.get("JL_DB", "jobledger.sqlite3")),
        check_build(dist_index),
        check_port(env),
        check_token(env),
    ]
    for ok, text in results:
        print(("OK " if ok else "PROBLEM ") + text)
    return 0 if all(ok for ok, _ in results) else 1


def take_backup(db_path: str, target: str) -> str:
    """`--backup PATH`: write the backup file without starting the server. PATH is a file, or a folder
    that gets backup_filename(). An existing file is never overwritten, and a missing database is not created."""
    if not os.path.exists(db_path):
        sys.exit(f"No database at {db_path}")
    tracker = Tracker(Database(db_path), tz=time_zone())
    if os.path.isdir(target):
        target = os.path.join(target, tracker.backup_filename())
    data = tracker.backup()
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # owner-only, and never over an existing file
    except FileExistsError:
        sys.exit(f"Not backed up: a file already exists at {target}.")
    except OSError as e:
        sys.exit(f"Not backed up: could not create {target} ({e.strerror}).")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
    except BaseException:
        os.remove(target)  # no half-written file left behind to be mistaken for a good backup
        raise
    n = len(data["jobs"])
    print(f"Backed up {n} job{'' if n == 1 else 's'} to {target}")
    return target


def main() -> None:
    if "--check" in sys.argv:  # before anything binds a port or opens a database for writing
        sys.exit(run_check(os.environ, DIST_INDEX))
    if "--backup" in sys.argv:  # runs before the port is looked at: a backup never needs one
        i = sys.argv.index("--backup")
        if i + 1 == len(sys.argv) or sys.argv[i + 1].startswith("--"):
            sys.exit("--backup needs a file name or a folder, for example: --backup ~/jobledger-backups")
        take_backup(os.environ.get("JL_DB", "jobledger.sqlite3"), sys.argv[i + 1])
        return
    host, port = os.environ.get("JL_HOST", "127.0.0.1"), port_from_env()
    if port_in_use(host, port):
        sys.exit(f"Port {port} is already in use. Close the other JobLedger or set JL_PORT to another number.")
    token = os.environ.get("JL_TOKEN") or None
    hosts = os.environ.get("JL_HOSTS", "").split(",")
    stop = None
    if "--tailscale" in sys.argv:
        try:
            name, stop = tailscale_up(port)
        except SetupError as e:
            sys.exit(str(e))
        hosts.append(name)  # only your own Tailscale devices can reach this name
        print(f"Phone address: https://{name}")
        print("  On your phone: install Tailscale, sign in with the same account, open that address in Chrome,")
        print("  then tap the menu (three dots) and Install app.")
        if not token:
            print("  Tip: set JL_TOKEN too, so a shared or lost device on your tailnet still needs it.")
    origins = [o for o in os.environ.get("JL_ORIGINS", "").split(",") if o.strip()]
    db_path = os.environ.get("JL_DB", "jobledger.sqlite3")
    loosened = private_db_files(db_path)
    if loosened:
        print("Database file was readable by other users; set it to owner-only (0600): " + ", ".join(loosened))
    try:
        app = make_app(db_path, token, hosts=hosts, tz=time_zone(), origins=origins)
    except ValueError as e:
        sys.exit(f"{e}. Set JL_TOKEN to a password, then start again.")
    if origins:
        print("Phone apps allowed to connect: " + ", ".join(origins))
    if "--demo" in sys.argv:
        load_demo(app.state.tracker)
    print(f"JobLedger on http://{host}:{port}" + ("  (token required)" if token else ""))
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    finally:
        if stop:
            subprocess.run(stop, capture_output=True)  # stop serving HTTPS once JobLedger stops
            print("Stopped the Tailscale HTTPS address.")


if __name__ == "__main__":
    main()
