"""Browser tests for the Google Play build (dist/play): no service worker is registered, the
server-connect / install-instructions / API-key / sync panels are hidden (N-5, Req. 6), the
free-tier Pro gate fires at addJob in the Play build only (Req. 5), and no update check runs
there (Req. 2, Issue #405). Skipped when Playwright or the built files are missing."""
import functools, http.server, json, re, subprocess, tempfile, threading, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAY = ROOT / "dist" / "play"
PHONE = ROOT / "dist" / "app"
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None


# Every HTTPS host literal in the built Play bundle has a reason. The TODO
# entries are embedded in shared code/interface text but are not Play egress.
PLAY_HOSTS = {
    "calendar.google.com": "User-tapped calendar links carry the event details to Google Calendar.",
    "api.github.com": "Shared release-check code literal (src/update.ts); the Play build never calls it (checkUpdateAtBoot returns early, Issue #405).",
    "api.anthropic.com": "Shared wording-suggestion code literal; that feature is unavailable in Play and makes no request.",
    "your-computer.tail1234.ts.net": "Example server-address placeholder in shared UI; Play does not connect to it.",
}

# Direct fetch() call sites are tracked separately because a call can use a
# computed URL and therefore add no https:// literal of its own.
PLAY_FETCH_CALLS = {
    "fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });":
        "The in-page API transport uses relative /api paths handled locally in the Play build.",
}

# The public GitHub Releases feed the server/phone/demo builds check for updates.
GITHUB_RELEASES_RE = re.compile(r"api\.github\.com/repos/jasonzawacki-arch/jobledger/releases")


class PlayBundleEgress(unittest.TestCase):
    """Keep the built Play bundle's URL literals and direct fetch call sites visible."""

    def test_whats_new_v1_exists_and_is_within_play_limit(self):
        listing = (ROOT / "docs" / "play-listing-copy.md").read_text(encoding="utf-8")
        match = re.search(r"^## What's new \(v1\)\s*\n(.*?)(?=^## |\Z)", listing, re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(match, "listing must include a What's new (v1) section")
        self.assertLessEqual(len(match.group(1).strip()), 500, "What's new (v1) must be at most 500 characters")

    def test_promo_line_exists_and_is_short(self):
        listing = (ROOT / "docs" / "play-listing-copy.md").read_text(encoding="utf-8")
        match = re.search(r"^## Promo line\s*\n(.*?)(?=^## |\Z)", listing, re.MULTILINE | re.DOTALL)
        self.assertIsNotNone(match, "listing must include a promo line")
        self.assertTrue(match.group(1).strip(), "promo line must not be empty")
        self.assertLessEqual(len(match.group(1).strip()), 170, "promo line must be short")

    def test_built_bundle_hosts_and_fetch_sites_match_policy(self):
        subprocess.run(["npm", "run", "build"], cwd=ROOT, check=True, capture_output=True, text=True)
        bundle = (PLAY / "index.html").read_text(encoding="utf-8")
        policy = (ROOT / "src" / "privacy.html").read_text(encoding="utf-8")

        hosts = set(re.findall(r"https://([a-zA-Z0-9.-]+)", bundle))
        fetch_sites = set(re.findall(r"\bfetch\s*\([^;]*?\);", bundle, re.DOTALL))
        policy_hosts = set(re.findall(r"https://([a-zA-Z0-9.-]+)", policy))

        self.assertTrue(fetch_sites, "no fetch( call sites were extracted from the built Play bundle")
        self.assertEqual(
            hosts,
            set(PLAY_HOSTS),
            "built Play HTTPS hosts differ from tests/test_play.py allow list; "
            f"missing allow-list entries: {sorted(hosts - set(PLAY_HOSTS))}; "
            f"stale allow-list entries: {sorted(set(PLAY_HOSTS) - hosts)}",
        )
        self.assertEqual(
            hosts,
            policy_hosts,
            "built Play HTTPS hosts and src/privacy.html differ; "
            f"missing from privacy policy: {sorted(hosts - policy_hosts)}; "
            f"missing from built bundle: {sorted(policy_hosts - hosts)}",
        )
        unexplained_sites = sorted(fetch_sites - set(PLAY_FETCH_CALLS))
        self.assertFalse(
            unexplained_sites,
            "unreviewed fetch( call sites in built Play bundle: " + repr(unexplained_sites),
        )


class Static:
    """Serves a folder like a Capacitor host would: plain files, nothing else (no /api)."""

    def __init__(self, folder):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(folder))
        handler.log_message = lambda *a: None
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown(); self.httpd.server_close()


def track_update_checks(pg):
    """Route the GitHub Releases feed and return the list of requests the page made to it.
    Every request is aborted, so a run that does check stays offline and shows no banner."""
    hits = []

    def handle(route):
        hits.append(route.request.url)
        route.abort()

    pg.route(GITHUB_RELEASES_RE, handle)
    return hits


def add_jobs(pg, n, start=0):
    """Add n jobs through the in-page engine (same /api the UI uses)."""
    return pg.evaluate("""([n, start]) => Promise.all(
      Array.from({length: n}, (_, i) => fetch('/api/jobs', {method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({company: 'Co ' + (start + i), title: 'Role'})})
        .then(r => r.json().then(j => ({status: r.status, job: j}))))
    )""", [n, start])


def job_count(pg):
    return pg.evaluate("fetch('/api/jobs?closed=1').then(r => r.json()).then(j => j.length)")


def wait_saved(pg, n):
    """Wait until the Play build's IndexedDB record holds n jobs. The engine answers /api writes
    before its IndexedDB save commits, so a reload right after the adds can race that save."""
    pg.wait_for_function("""n => new Promise(res => {
      const r = indexedDB.open('jobledger');
      r.onerror = () => res(false);
      r.onsuccess = () => {
        const q = r.result.transaction('state').objectStore('state').get('data');
        q.onerror = () => res(false);
        q.onsuccess = () => res(((q.result || {}).jobs || []).length === n);
      };
    })""", arg=n, polling=100, timeout=10000)


def import_csv(pg, csv_text):
    """POST a CSV to /api/import through the in-page engine; returns {status, body}."""
    return pg.evaluate("""csv => fetch('/api/import', {method: 'POST',
      headers: {'Content-Type': 'application/json'}, body: JSON.stringify({csv})})
      .then(r => r.json().then(j => ({status: r.status, body: j})))""", csv_text)


def backup_counts(pg):
    """Job/event counts and company names from the app's own backup (the persisted dataset)."""
    return pg.evaluate("""fetch('/api/backup').then(r => r.text()).then(t => {
      const b = JSON.parse(t);
      return {jobs: b.jobs.length, events: b.events.length,
              companies: b.jobs.map(j => j.company)}; })""")


def csv_of(n, prefix="Imp"):
    return "company,title\n" + "".join(f"{prefix} Co {i},Role {i}\n" for i in range(n))


def backup_of(n, prefix="Bak"):
    """A valid JobLedger backup holding n jobs, shaped like the one the Data tab's restore picker reads."""
    jobs = [{
        "id": i + 1, "company": f"{prefix} Co {i}", "title": f"Role {i}",
        "location": "", "pay": "", "url": "", "posted_on": "", "description": "",
        "stage": 0, "max_stage": 0, "closed_reason": None, "follow_up_on": None,
        "stage_changed_at": 1.0, "created_at": 1.0, "updated_at": 1.0,
    } for i in range(n)]
    return {"app": "jobledger", "version": 1, "jobs": jobs, "events": [],
            "contacts": [], "prep": [], "interviews": [], "resume": ""}


def demo_page_with(n):
    """The built demo page, with its sample-data snapshot swapped for one holding n jobs, so the
    demo shell can boot past the Play free tier. made_at is now, so the demo engine's date shift
    is 0 and the n jobs are shown as they are. Callers skip when dist/preview.html is missing."""
    preview = (ROOT / "dist" / "preview.html").read_text(encoding="utf-8")
    snap = {"made_at": time.time(),
            "backup": {**backup_of(n, prefix="Demo"), "exported_at": time.time()}}
    page, count = re.subn(
        r"window\.__JL_SNAPSHOT__ = .*?</script>",
        lambda _m: "window.__JL_SNAPSHOT__ = " + json.dumps(snap) + ";</script>",
        preview, count=1, flags=re.S,
    )
    if count != 1:
        raise AssertionError("dist/preview.html no longer carries a window.__JL_SNAPSHOT__ script")
    return page


# Issue #560: the free-tier counter and the Add job gate warning live in the shared src/app.ts
# (the counter is a hint in the toolbar under BUILD === 'play') and src/pro.ts (gateMessage /
# restoreGateMessage), both used by the Play, phone, demo and server shells. These are the exact
# strings the Play build renders; the other shells must never carry them.
COUNTER_TEXT = "free tier:"        # the counter's prefix, e.g. "Free tier: 3/20 applications"
COUNTER_OF_20 = "of 20"             # the readable form: 'n of 20'
COUNTER_RATIO_RE = re.compile(r"free tier:\s*\d+\s*/\s*20", re.I)
WARNING_MARKER = "free tier tracks"  # "The free tier tracks 20 applications ..." from gateMessage


def assert_free_tier_absent(tc, where, toolbar, body):
    """Neither the counter line nor the gate warning leaks into a non-Play shell."""
    toolbar_l, body_l = toolbar.lower(), body.lower()
    tc.assertNotIn(COUNTER_TEXT, toolbar_l, f"the {where} must not render the Play free-tier counter")
    tc.assertNotIn(COUNTER_TEXT, body_l, f"the {where} must not carry the free-tier counter")
    tc.assertNotIn(COUNTER_OF_20, body_l, f"the {where} must not carry 'of 20' text")
    tc.assertNotIn(WARNING_MARKER, body_l, f"the {where} must not carry the free-tier warning")


@unittest.skipUnless(sync_playwright and (PLAY / "index.html").exists(), "needs playwright and `npm run build`")
class Play(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=__import__("os").environ.get("CHROMIUM") or None)
        cls.site = Static(PLAY)

    @classmethod
    def tearDownClass(cls):
        cls.site.stop(); cls.browser.close(); cls.pw.stop()

    def setUp(self):
        self.errors = []
        self.ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, service_workers="allow")

    def tearDown(self):
        self.ctx.close()

    def open(self):
        pg = self.ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.site.base)
        pg.wait_for_selector(".board")
        return pg

    def test_no_service_worker_registered(self):
        pg = self.open()
        pg.wait_for_timeout(500)
        regs = pg.evaluate("navigator.serviceWorker.getRegistrations().then(r => r.length)")
        self.assertEqual(regs, 0, "the Play build must not register a service worker")
        self.assertFalse(self.errors, self.errors)

    def test_consumer_panels_hidden(self):
        pg = self.open()
        pg.click("[data-view=data]")
        pg.wait_for_selector("text=Your data")
        body = pg.evaluate("document.body.innerText")
        for gone in ["Where your data is kept", "Wording suggestions", "Install on your phone",
                     "Sync with Google Drive", "Turn on sync"]:
            self.assertNotIn(gone, body, f"panel should be hidden in the Play build: {gone}")
        for kept in ["Your data", "Follow-up reminders", "Restore from a backup"]:
            self.assertIn(kept, body, f"panel should stay in the Play build: {kept}")
        self.assertFalse(self.errors, self.errors)

    def test_free_tier_cap_at_add_job(self):
        pg = self.open()
        res = add_jobs(pg, 20)
        self.assertTrue(all(r["status"] == 201 for r in res), res)
        # the 21st add is rejected with the free-tier message
        pg.click("[data-add]")
        pg.fill("input[name=company]", "Over the cap"); pg.fill("input[name=title]", "Role")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".toast.on")
        self.assertIn("free tier", pg.evaluate("document.querySelector('.toast').textContent").lower())
        self.assertEqual(job_count(pg), 20)
        self.assertFalse(self.errors, self.errors)

    def test_cap_counts_closed_jobs(self):
        pg = self.open()
        res = add_jobs(pg, 20)
        first = res[0]["job"]["id"]
        closed = pg.evaluate("""id => fetch('/api/jobs/' + id + '/close',
          {method: 'POST', headers: {'Content-Type': 'application/json'},
           body: JSON.stringify({reason: 'rejected'})}).then(r => r.status)""", first)
        self.assertEqual(closed, 200)
        # 19 active, 20 tracked: closing does not free a slot
        denied = pg.evaluate("""fetch('/api/jobs', {method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({company: 'Sneaky', title: 'Role'})})
          .then(r => r.json().then(j => ({status: r.status, error: j.error})))""")
        self.assertEqual(denied["status"], 400)
        self.assertIn("free tier", denied["error"].lower())
        self.assertFalse(self.errors, self.errors)

    def test_board_shows_free_tier_counter(self):
        pg = self.open()
        add_jobs(pg, 3)
        wait_saved(pg, 3)  # the engine's IndexedDB save is fire-and-forget; reloading earlier can drop a job
        pg.reload(); pg.wait_for_selector(".board")
        self.assertIn("free tier: 3/20", pg.evaluate("document.querySelector('.toolbar').innerText").lower())

    def test_csv_import_over_cap_is_atomic_19_plus_3(self):
        # Issue #24: 19 tracked + a 3-row import must reject BEFORE mutating anything.
        pg = self.open()
        self.assertTrue(all(r["status"] == 201 for r in add_jobs(pg, 19)))
        before = backup_counts(pg)
        self.assertEqual((before["jobs"], before["events"]), (19, 19))
        res = import_csv(pg, csv_of(3))
        self.assertEqual(res["status"], 400, res)
        self.assertIn("free tier", res["body"]["error"].lower())
        after = backup_counts(pg)
        self.assertEqual((after["jobs"], after["events"]), (19, 19),
                         "a rejected import must leave jobs and events untouched")
        self.assertFalse(any(c.startswith("Imp") for c in after["companies"]))
        # Nothing hidden in memory either: a reload and a later successful add
        # (the 20th slot) must not persist any of the rejected rows.
        wait_saved(pg, 19)
        pg.reload(); pg.wait_for_selector(".board")
        self.assertEqual(job_count(pg), 19)
        self.assertTrue(all(r["status"] == 201 for r in add_jobs(pg, 1, start=100)))
        after2 = backup_counts(pg)
        self.assertEqual(after2["jobs"], 20)
        self.assertFalse(any(c.startswith("Imp") for c in after2["companies"]))
        self.assertFalse(self.errors, self.errors)

    def test_csv_import_over_cap_is_atomic_from_zero_21(self):
        pg = self.open()
        res = import_csv(pg, csv_of(21))
        self.assertEqual(res["status"], 400, res)
        self.assertIn("free tier", res["body"]["error"].lower())
        counts = backup_counts(pg)
        self.assertEqual((counts["jobs"], counts["events"]), (0, 0))
        pg.reload(); pg.wait_for_selector(".board")
        self.assertEqual(job_count(pg), 0)
        self.assertFalse(self.errors, self.errors)

    def test_csv_import_exactly_remaining_capacity_succeeds(self):
        pg = self.open()
        self.assertTrue(all(r["status"] == 201 for r in add_jobs(pg, 19)))
        res = import_csv(pg, csv_of(1))
        self.assertEqual(res["status"], 201, res)
        self.assertEqual(res["body"]["imported"], 1)
        self.assertEqual(job_count(pg), 20)
        self.assertFalse(self.errors, self.errors)

    def test_csv_import_malformed_csv_changes_nothing(self):
        pg = self.open()
        self.assertTrue(all(r["status"] == 201 for r in add_jobs(pg, 2)))
        bad = "company,title,status\nGood Co,Role,active\nBad Co,Role,bogus\n"
        res = import_csv(pg, bad)
        self.assertEqual(res["status"], 400, res)
        counts = backup_counts(pg)
        self.assertEqual((counts["jobs"], counts["events"]), (2, 2))
        self.assertFalse(any(c == "Good Co" for c in counts["companies"]))
        self.assertFalse(self.errors, self.errors)

    def test_restore_over_cap_warns_but_keeps_every_job(self):
        # Issue #172: a free user on the Play build can restore a backup over the cap. The confirm
        # step names the count and says adding new jobs then needs Pro; the restore itself keeps
        # every job, and only a new add is refused.
        pg = self.open()
        pg.click("[data-view=data]")
        pg.wait_for_selector("text=Restore from a backup")
        pg.set_input_files("[data-restore-file]", files=[{
            "name": "backup.json", "mimeType": "application/json",
            "buffer": json.dumps(backup_of(25)).encode("utf-8"),
        }])
        pg.wait_for_selector(".confirm")
        confirm = " ".join(pg.evaluate("document.querySelector('.confirm').innerText").lower().split())
        self.assertIn("25", confirm, "the confirm step must name the backup's job count")
        self.assertIn("free tier", confirm)
        self.assertIn("adding new jobs needs pro", confirm)
        pg.click("[data-restore-yes]")
        pg.wait_for_function("() => fetch('/api/jobs?closed=1').then(r => r.json()).then(j => j.length === 25)")
        counts = backup_counts(pg)
        self.assertEqual(counts["jobs"], 25, "the restore keeps every job in the backup")
        self.assertEqual(len(counts["companies"]), 25)
        self.assertTrue(all(c.startswith("Bak") for c in counts["companies"]))
        denied = pg.evaluate("""fetch('/api/jobs', {method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({company: 'Sneaky', title: 'Role'})})
          .then(r => r.json().then(j => ({status: r.status, error: j.error})))""")
        self.assertEqual(denied["status"], 400)
        self.assertIn("free tier", denied["error"].lower())
        self.assertFalse(self.errors, self.errors)

    def test_free_tier_text_and_gate_warning_are_play_only(self):
        # Issue #560: app.ts renders the interface for the server, the phone app, the demo and the
        # Play build alike, so the "Free tier: <n>/20 applications" line on the board and the
        # "The free tier tracks 20 applications ..." warning the Add job gate raises (pro.ts) must
        # reach the Play build only. Each shell is booted with 25 jobs — one past the cap so a leak
        # lands the exact text on the page — and none may carry the counter or the warning; the
        # Play shell then has to show the same counter over 25/20 and raise the gate warning on the
        # 26th add.

        # ---- phone app: 25 jobs on the built static bundle, no gate anywhere
        phone = Static(PHONE)
        try:
            ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, service_workers="allow")
            try:
                pg = ctx.new_page()
                pg.on("pageerror", lambda e: self.errors.append(str(e)))
                pg.goto(phone.base); pg.wait_for_selector(".board")
                self.assertTrue(all(r["status"] == 201 for r in add_jobs(pg, 25)), "the phone build adds 25 jobs whole")
                wait_saved(pg, 25)
                pg.reload(); pg.wait_for_selector(".card")
                self.assertEqual(job_count(pg), 25, "the phone build holds 25 jobs")
                assert_free_tier_absent(self, "phone build",
                    pg.evaluate("document.querySelector('.toolbar').innerText"),
                    pg.evaluate("document.body.innerText"))
            finally:
                ctx.close()
        finally:
            phone.stop()

        # ---- demo shell: 25 jobs from a swapped sample-data snapshot, nothing saved, no gate
        if not (ROOT / "dist" / "preview.html").exists():
            self.skipTest("run preview/build_preview.py to cover the demo shell")
        f = Path(tempfile.mkdtemp()) / "demo25.html"
        f.write_text(demo_page_with(25), encoding="utf-8")
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844})
        try:
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: self.errors.append(str(e)))
            pg.goto(f.as_uri()); pg.wait_for_selector(".board .card")
            assert_free_tier_absent(self, "demo shell",
                pg.evaluate("document.querySelector('.toolbar').innerText"),
                pg.evaluate("document.body.innerText"))
        finally:
            ctx.close()

        # ---- server shell: the built UI served by a real Tracker, 25 rows in the database
        from tests.test_api import Server
        srv = Server()
        try:
            for i in range(25):
                st, _ = srv.call("POST", "/api/jobs", {"company": f"SRV Co {i}", "title": "Role"})
                self.assertEqual(st, 201)
            ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, service_workers="block")
            try:
                pg = ctx.new_page()
                pg.on("pageerror", lambda e: self.errors.append(str(e)))
                track_update_checks(pg)  # the server build's daily feed check stays offline
                pg.goto(srv.base + "/"); pg.wait_for_selector(".board .card")
                assert_free_tier_absent(self, "server build",
                    pg.evaluate("document.querySelector('.toolbar').innerText"),
                    pg.evaluate("document.body.innerText"))
            finally:
                ctx.close()
        finally:
            srv.stop()

        # ---- Play build: the same 25 jobs, this time over a restored backup (a free user can hold
        #      more than the cap), must show the counter and raise the gate warning on the next add.
        pg = self.open()
        pg.click("[data-view=data]")
        pg.wait_for_selector("text=Restore from a backup")
        pg.set_input_files("[data-restore-file]", files=[{
            "name": "backup.json", "mimeType": "application/json",
            "buffer": json.dumps(backup_of(25)).encode("utf-8"),
        }])
        pg.wait_for_selector(".confirm")
        pg.click("[data-restore-yes]")
        pg.wait_for_function("() => fetch('/api/jobs?closed=1').then(r => r.json()).then(j => j.length === 25)")
        pg.click("[data-view=board]")
        pg.wait_for_selector(".board .card")
        toolbar = pg.evaluate("document.querySelector('.toolbar').innerText").lower()
        self.assertRegex(toolbar, COUNTER_RATIO_RE, "the Play build shows the counter as free tier: 25/20")
        pg.click("[data-add]")
        pg.fill("input[name=company]", "Over the cap"); pg.fill("input[name=title]", "Role")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".toast.on")
        self.assertIn(WARNING_MARKER, pg.evaluate("document.querySelector('.toast').textContent").lower(),
                      "the Play build raises the Add job gate warning")
        self.assertEqual(job_count(pg), 25, "the refused add did not touch the count")
        self.assertFalse(self.errors, self.errors)

    def test_csv_import_unrestricted_in_phone_build(self):
        # The phone PWA shares the engine but is never gated: a 21-row import succeeds whole.
        site = Static(PHONE)
        try:
            pg = self.ctx.new_page()
            pg.on("pageerror", lambda e: self.errors.append(str(e)))
            pg.goto(site.base); pg.wait_for_selector(".board")
            res = import_csv(pg, csv_of(21))
            self.assertEqual(res["status"], 201, res)
            self.assertEqual(res["body"]["imported"], 21)
            self.assertEqual(job_count(pg), 21)
            self.assertFalse(self.errors, self.errors)
        finally:
            site.stop()

    def test_gate_is_play_only(self):
        # the phone PWA build shares the engine but is never gated
        site = Static(PHONE)
        try:
            pg = self.ctx.new_page()
            pg.on("pageerror", lambda e: self.errors.append(str(e)))
            pg.goto(site.base); pg.wait_for_selector(".board")
            res = add_jobs(pg, 21)
            self.assertTrue(all(r["status"] == 201 for r in res), res)
            self.assertEqual(job_count(pg), 21)
            self.assertNotIn("Free tier:", pg.evaluate("document.querySelector('.toolbar').innerText"))
            self.assertFalse(self.errors, self.errors)
        finally:
            site.stop()

    def test_play_build_makes_no_update_request(self):
        # Issue #405: Play policy forbids a sideloaded self-update, so the Play build must not
        # reach the GitHub Releases feed at all — not even the throttled launch check — and no
        # "Update available" banner may be created.
        pg = self.ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        hits = track_update_checks(pg)
        pg.goto(self.site.base)
        pg.wait_for_selector(".board")
        pg.wait_for_timeout(900)  # the launch check would have fired by now in a build that checks
        self.assertEqual(hits, [], "the Play build must not request the GitHub Releases feed")
        self.assertIsNone(pg.query_selector("#update-banner"), "the Play build must not create an update banner")
        self.assertIsNone(pg.evaluate("localStorage.getItem('jobledger.update.lastCheck')"),
                          "the Play build must return before recording an update-check attempt")
        self.assertFalse(self.errors, self.errors)

    def test_phone_build_still_checks_the_feed_once(self):
        # The gate is Play-only: the phone build makes its one launch check, as before.
        site = Static(PHONE)
        # The phone build registers a service worker, and a request a worker controls is not
        # routable by page.route(); block it so the check stays visible and offline.
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, service_workers="block")
        try:
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: self.errors.append(str(e)))
            hits = track_update_checks(pg)
            pg.goto(site.base)
            pg.wait_for_selector(".board")
            pg.wait_for_timeout(900)
            self.assertEqual(len(hits), 1, f"the phone build's launch check makes one feed request, got: {hits}")
            self.assertIsNone(pg.query_selector("#update-banner"), "an unreachable feed shows no banner")
            self.assertFalse(self.errors, self.errors)
        finally:
            ctx.close(); site.stop()


PRIVACY = ROOT / "dist" / "app" / "privacy.html"


@unittest.skipUnless(PRIVACY.exists(), "needs `npm run build`")
class PrivacyPage(unittest.TestCase):
    """The Play listing's privacy policy must ship with the hosted phone app
    (Pages uploads dist/app, so it lands at /jobledger/privacy.html). §6 item 13."""

    def test_published_and_names_egress_paths(self):
        text = PRIVACY.read_text(encoding="utf-8")
        for claim in [
            "No ads, no analytics, no tracking",
            "stored on your phone",
            "Add to Google Calendar",   # the one user-initiated network egress in the Play build
            "no Google Drive sync",      # Req. 6: hidden in v1
            "no wording-suggestion requests",  # N-5: API-key panel removed from Play
        ]:
            self.assertIn(claim, text, f"privacy page must state: {claim}")
        self.assertNotIn("AI-powered", text)

