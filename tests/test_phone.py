"""Browser tests for the phone app (dist/app, served as plain static files with no JobLedger server) and the
demo preview. Skipped when Playwright or the built files are missing."""
import functools, http.server, json, os, re, shutil, sys, tempfile, threading, time, unittest
import struct
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
APP = ROOT / "dist" / "app"
SW = ROOT / "src" / "pwa" / "sw-phone.js"
SHELL = ROOT / "src" / "pwa" / "sw.js"
MANIFEST = ROOT / "src" / "pwa" / "manifest.webmanifest"
TEMPLATE = ROOT / "src" / "index.template.html"
from tests._browser import browser_required, sync_playwright

from jobledger.db import Database
from jobledger.service import Tracker


class Static:
    """Serves a folder like GitHub Pages would: plain files, nothing else (no /api)."""

    def __init__(self, folder):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(folder))
        handler.log_message = lambda *a: None
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown(); self.httpd.server_close()


class ServiceWorkerSource(unittest.TestCase):
    """Source checks on the phone service worker that need no browser (Issue #117)."""

    def test_offline_asset_miss_fails_cleanly(self):
        # An asset that is not in the install list, requested offline, used to reject fetch() out of
        # respondWith -> an unhandled error and a broken resource. It now surfaces as Response.error().
        src = SW.read_text()
        self.assertIn(".catch(() => Response.error())", src)
        self.assertIn("e.respondWith(caches.match(e.request).then((r) => r || fetch(e.request)).catch(() => Response.error()))", src)

    def test_asset_handling_never_fills_the_cache(self):
        # Only the install list is cached; a successful live fetch is passed through, never stored.
        src = SW.read_text()
        assets = src.split("e.respondWith(caches.match(e.request)", 1)[1]
        self.assertNotIn("caches.open", assets)
        self.assertNotIn("c.put", assets)

    def test_install_list_is_unchanged(self):
        src = SW.read_text()
        self.assertIn("const FILES = ['./', './index.html', './manifest.webmanifest', './icon-192.png', "
                      "'./icon-512.png', './icon-maskable-512.png'];",
                      src)

    def test_precache_covers_every_file_the_page_needs(self):
        # Issue #1253: the page's manifest, icon link and manifest icons must all be in the install list,
        # or a first offline launch has no copy of them. Read from source, so it needs no build.
        install = set(re.findall(r"'([^']+)'", re.search(r"const FILES = \[([^\]]*)\]", SW.read_text()).group(1)))
        page = TEMPLATE.read_text()
        needed = {"./", "./index.html"}
        needed |= {"./" + href for href in re.findall(r'<link rel="(?:manifest|icon)" href="([^"]+)"', page)}
        needed |= {"./" + icon["src"] for icon in json.loads(MANIFEST.read_text())["icons"]}
        self.assertFalse(needed - install, f"the page needs files that are not precached: {sorted(needed - install)}")

    def test_shell_worker_precaches_the_app_root(self):
        # The server's worker keeps the one page it serves ("/") so it opens when the server is unreachable.
        src = SHELL.read_text()
        self.assertIn("const CACHE = 'jobledger-shell-__V__';", src)
        self.assertIn("c.add('/')", src)


class BuiltManifest(unittest.TestCase):
    """Install metadata and image files must agree in the built phone package."""

    @unittest.skipUnless((APP / "manifest.webmanifest").exists(), "needs `npm run build`")
    def test_built_manifest_screenshots_and_existing_entries(self):
        manifest = json.loads((APP / "manifest.webmanifest").read_text())
        self.assertEqual(manifest["categories"], ["productivity", "business"])
        self.assertGreaterEqual(len(manifest["screenshots"]), 2)
        for shot in manifest["screenshots"]:
            self.assertIn(shot["form_factor"], ("narrow", "wide"))
            image = APP / shot["src"]
            self.assertTrue(image.is_file(), f"missing built screenshot: {shot['src']}")
            data = image.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            width, height = struct.unpack(">II", data[16:24])
            self.assertEqual(shot["sizes"], f"{width}x{height}")
        self.assertEqual(manifest["icons"], [
            {"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ])
        self.assertEqual(manifest["shortcuts"], [
            {"name": "Add job", "url": "./?add=1", "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"}]},
            {"name": "Pulse", "url": "./?tab=pulse", "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"}]},
        ])


INSTALL_CHECK = r"""
// Runs the built dist/app/sw.js against a fake cache and network: icon-512 is a 404, everything else is served.
const vm = require('node:vm');
const fs = require('node:fs');
const base = 'http://phone.test/app/';
const served = new Map([[base + 'index.html', '<html>app</html>'], [base, '<html>app</html>'],
  [base + 'manifest.webmanifest', '{}'], [base + 'icon-192.png', 'a'], [base + 'icon-maskable-512.png', 'b']]);
const stores = new Map();
let offline = false;
const net = async (url) => { if (offline) throw new TypeError('offline'); return served.has(url) ? new Response(served.get(url)) : new Response('', { status: 404 }); };
const caches = {
  open: async (name) => { if (!stores.has(name)) stores.set(name, new Map()); const m = stores.get(name);
    const add = async (u) => { const url = new URL(u, base).href; const r = await net(url); if (!r.ok) throw new TypeError('bad ' + r.status); m.set(url, r); };
    return { add, addAll: (list) => Promise.all(list.map(add)), // like Cache.addAll: rejects if any entry fails
      put: async (u, r) => { m.set(new URL(u, base).href, r); } }; },
  match: async (req) => { const key = typeof req === 'string' ? new URL(req, base).href : req.url; for (const m of stores.values()) if (m.has(key)) return m.get(key).clone(); },
  keys: async () => [...stores.keys()],
  delete: async (name) => stores.delete(name),
};
const handlers = {};
const self = { addEventListener: (t, f) => { handlers[t] = f; }, skipWaiting: async () => { self.skipped = true; },
  clients: { claim: async () => {} }, registration: { scope: base } };
const ctx = { self, caches, fetch: (r) => net(typeof r === 'string' ? r : r.url), Response, URL, location: new URL(base + 'sw.js'), console };
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const run = (type, ev) => { const waits = []; handlers[type]({ ...ev, waitUntil: (p) => waits.push(p), respondWith: (p) => { ev.responded = p; } }); return Promise.all(waits); };
const out = {};
stores.set('jobledger-app-old', new Map([[base + 'index.html', new Response('old')]]));
(async () => {
  await run('install', {});
  out.skipped = !!self.skipped;
  out.cacheNames = [...stores.keys()].filter((k) => k !== 'jobledger-app-old');
  await run('activate', {});
  out.oldCacheKept = stores.has('jobledger-app-old');
  const ev = { request: { url: base, method: 'GET', mode: 'navigate' }, respondWith: (p) => { ev.responded = p; } };
  offline = true;
  handlers.fetch(ev);
  out.offlineNavigation = await ev.responded.then((r) => r.text());
  console.log(JSON.stringify(out));
})().catch((err) => { console.error(err); process.exit(1); });
"""


class ServiceWorkerInstall(unittest.TestCase):
    """Runs the built phone worker in node: install with one icon missing, then offline navigation (Issue #216)."""

    @unittest.skipUnless((APP / "sw.js").exists() and shutil.which("node"), "needs `node` and `npm run build`")
    def test_install_tolerates_a_missing_icon(self):
        import subprocess
        proc = subprocess.run(["node", "-e", INSTALL_CHECK, str(APP / "sw.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertTrue(out["skipped"])  # install finished, so the new worker takes over
        self.assertEqual(len(out["cacheNames"]), 1)
        self.assertRegex(out["cacheNames"][0], r"^jobledger-app-.+")  # the cache name carries the build version
        self.assertEqual(out["offlineNavigation"], "<html>app</html>")
        self.assertFalse(out["oldCacheKept"])  # activate deletes the previous version's cache


@browser_required(APP / "index.html")
class OfflineLaunch(unittest.TestCase):
    """Issue #1253: the phone app opens with the network off, and a new build replaces the old cache."""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close(); cls.pw.stop()

    def setUp(self):
        # A private copy of the build, so the build-swap test can rewrite its worker without touching dist/.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = Path(folder.name) / "app"
        shutil.copytree(APP, self.app)
        self.site = Static(self.app)
        self.addCleanup(self.site.stop)
        self.ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, service_workers="allow")
        self.addCleanup(self.ctx.close)
        # The launch update check reads the public releases feed; an empty feed keeps it silent, and it is
        # the only request the page makes outside its own files.
        self.ctx.route(re.compile(r"api\.github\.com/"),
                       lambda route: route.fulfill(status=200, content_type="application/json", body="[]"))

    def wait_for_control(self, pg):
        # The worker takes over the page only after install has cached the app, so going offline first would prove nothing.
        pg.wait_for_function("() => !!navigator.serviceWorker.controller")

    def cache_names(self, pg):
        return pg.evaluate("async () => (await caches.keys()).filter((k) => k.startsWith('jobledger-app-'))")

    def test_board_renders_offline_after_one_online_load(self):
        pg = self.ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(self.site.base)
        pg.wait_for_selector(".board")
        self.wait_for_control(pg)
        failed = []
        pg.on("requestfailed", lambda r: failed.append(r.url))
        self.ctx.set_offline(True)
        pg.reload()
        pg.wait_for_selector(".board", timeout=5000)
        self.assertEqual(failed, [], "an offline launch must not fail any request")
        self.assertEqual(errors, [])

    def test_new_build_deletes_the_old_cache(self):
        pg = self.ctx.new_page()
        pg.goto(self.site.base)
        pg.wait_for_selector(".board")
        self.wait_for_control(pg)
        [old] = self.cache_names(pg)
        # A new build is a worker whose cache name carries the new build id; its bytes differ, so it installs and activates.
        worker = self.app / "sw.js"
        new = old + "-next"
        worker.write_text(worker.read_text().replace(f"'{old}'", f"'{new}'", 1))
        pg.reload()
        deadline = time.monotonic() + 10
        while self.cache_names(pg) != [new] and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(self.cache_names(pg), [new], "activate must delete the previous build's cache")


@browser_required(APP / "index.html")
class Phone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
        cls.site = Static(APP)

    @classmethod
    def tearDownClass(cls):
        cls.site.stop(); cls.browser.close(); cls.pw.stop()

    def setUp(self):
        self.errors = []
        self.ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, accept_downloads=True, service_workers="allow")
        self.api_calls = []
        # the phone app must never call a JobLedger server
        self.ctx.route("**/api/**", lambda route: (self.api_calls.append(route.request.url), route.abort()))

    def tearDown(self):
        self.ctx.close()

    def open(self):
        pg = self.ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.site.base)
        pg.wait_for_selector(".board")
        return pg

    def add(self, pg, company, title, stage="Applied"):
        pg.click("[data-add]")
        pg.fill("input[name=company]", company); pg.fill("input[name=title]", title)
        pg.select_option("select[name=stage]", label=stage)
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        pg.click("[data-go=board]")

    def saved_record(self, pg):
        """The phone database's data record, read the way the engine does."""
        return pg.evaluate("""() => new Promise((resolve, reject) => {
            const req = indexedDB.open('jobledger', 1);
            req.onupgradeneeded = () => req.result.createObjectStore('state');
            req.onsuccess = () => {
                const get = req.result.transaction('state', 'readonly').objectStore('state').get('data');
                get.onsuccess = () => resolve(get.result);
                get.onerror = () => reject(get.error);
            };
            req.onerror = () => reject(req.error);
        })""")

    def test_data_is_saved_on_the_phone(self):
        pg = self.open()
        pg.wait_for_selector("[data-first-run]")  # the first-run block replaced "Nothing tracked yet" (Issue #73)
        self.assertEqual(pg.locator("[data-fill-link]").count(), 0)  # needs the server
        self.add(pg, "Initech", "Data Analyst")
        pg.click(".card >> text=Initech")
        pg.fill("textarea[name=text]", "Spoke with Dana"); pg.click("[data-note-form] button")
        pg.wait_for_selector(".tl >> text=Spoke with Dana")
        pg.fill("[data-interview-form] input[name=starts_at]", "2031-05-06T14:30"); pg.fill("[data-interview-form] input[name=label]", "Panel")
        pg.click("[data-interview-form] button[type=submit]"); pg.wait_for_selector("text=Panel")
        pg.wait_for_timeout(300)  # let the save finish
        pg.reload(); pg.wait_for_selector(".board .card")
        self.assertIn("Initech", pg.inner_text(".board"))
        pg.click(".card >> text=Initech")
        pg.wait_for_selector(".tl >> text=Spoke with Dana")
        self.assertIn("Panel", pg.inner_text("section:has(h3:text('Interviews'))"))
        pg.click("[data-view=data]")
        self.assertIn("saved on this device", pg.inner_text("section:has(h3:text('Your data'))"))
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_add_interview_prefills_the_next_weekday(self):
        # Issue #311 (DESIGN W1, fewer taps): the add-interview form opens with the next weekday at
        # 10:00 local and 45 minutes are already selected, so the follow-up after a Screen is one tap on a real date. The
        # clock is stubbed so the day is fixed: Friday and Saturday land on Monday (the weekend is
        # skipped), midweek lands on the next day. The day and time stay editable, and submitting the
        # prefill unchanged saves a real interview whose calendar link still works.
        cases = [
            (datetime(2026, 1, 2, tzinfo=timezone.utc), "2026-01-05T10:00"),  # Friday -> Monday
            (datetime(2026, 1, 3, tzinfo=timezone.utc), "2026-01-05T10:00"),  # Saturday -> Monday
            (datetime(2026, 1, 7, tzinfo=timezone.utc), "2026-01-08T10:00"),  # Wednesday -> Thursday
        ]
        for when, want in cases:
            with self.subTest(day=when.date().isoformat()):
                ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, timezone_id="UTC",
                                               accept_downloads=True, service_workers="allow")
                ctx.route("**/api/**", lambda route: route.abort())  # engine only, no real server
                # Freeze the page clock: new Date() (and Date.now()) read the fixed day in UTC, which
                # is the context's own time zone, so the prefill's local date is the fixed date.
                ctx.add_init_script(script=(
                    "(() => { const RealDate = Date; const fixed = %d;"
                    " class FakeDate extends RealDate {"
                    " constructor(...a) { if (a.length === 0) { super(fixed); } else { super(...a); } }"
                    " static now() { return fixed; } }"
                    " window.Date = FakeDate; })();" % int(when.timestamp() * 1000)
                ))
                pg = ctx.new_page()
                pg.on("pageerror", lambda e: self.errors.append(str(e)))
                try:
                    pg.goto(self.site.base); pg.wait_for_selector(".board")
                    self.add(pg, "Initech", "Analyst")
                    pg.click(".card >> text=Initech")
                    pg.wait_for_selector("[data-interview-form]")
                    field = "[data-interview-form] input[name=starts_at]"
                    self.assertEqual(pg.get_attribute(field, "type"), "datetime-local")
                    self.assertEqual(pg.input_value(field), want)
                    length = "[data-interview-form] select[name=minutes]"
                    self.assertEqual(pg.input_value(length), "45")
                    # the person can change both the day and the time before saving
                    pg.fill(field, "2026-06-01T09:15")
                    self.assertEqual(pg.input_value(field), "2026-06-01T09:15")
                    pg.fill(field, want)
                    # submitting unchanged saves a valid interview with that time
                    pg.click("[data-interview-form] button[type=submit]")
                    pg.wait_for_selector("section:has(h3:text('Interviews')) .fu")
                    saved = pg.evaluate("async () => (await (await fetch('/api/jobs/1')).json()).interviews[0].starts_at")
                    self.assertEqual(saved, want)
                    saved_minutes = pg.evaluate("async () => (await (await fetch('/api/jobs/1')).json()).interviews[0].minutes")
                    self.assertEqual(saved_minutes, 45)
                    # the calendar link still works for the prefilled, unchanged interview
                    self.assertGreater(
                        pg.locator("section:has(h3:text('Interviews')) a:has-text('Add to Google Calendar')").count(), 0)
                finally:
                    ctx.close()
        self.assertEqual(self.errors, [])

    def test_data_tab_shows_the_date_of_the_last_backup(self):
        # Issue #212: all the data is on the phone, so the Data tab says when the user last made a
        # backup and nudges calmly when there is none or it is stale. A successful download records
        # the day. With no jobs there is nothing to protect, so nothing shows.
        pg = self.open()
        pg.click("[data-view=data]")
        pg.wait_for_selector("[data-backup]")
        self.assertEqual(pg.locator(".backup-remind").count(), 0)  # no jobs yet
        self.assertEqual(pg.locator(".backup-when").count(), 0)
        pg.click("[data-view=board]")  # [data-add] lives on the board, not the Data tab
        self.add(pg, "Initech", "Analyst")
        pg.click("[data-view=data]")
        pg.wait_for_selector(".backup-remind")
        self.assertIn("Download a backup", pg.inner_text(".backup-remind"))
        self.assertEqual(pg.locator(".backup-when").count(), 0)  # never backed up
        with pg.expect_download() as dl:
            pg.click("[data-backup]")  # a real backup of the phone's own data
        self.assertTrue(json.loads(Path(dl.value.path()).read_text())["jobs"])
        pg.wait_for_selector(".backup-when")
        self.assertIn("Last backup:", pg.inner_text(".backup-when"))
        self.assertEqual(pg.locator(".backup-remind").count(), 0)  # just backed up
        stored = pg.evaluate("localStorage.getItem('jobledger.lastBackup')")
        self.assertRegex(stored, r"^\d{4}-\d{2}-\d{2}$")
        # the stored day survives a relaunch and is what the tab reads
        pg.reload(); pg.wait_for_selector("[data-view=data]")
        pg.click("[data-view=data]")
        pg.wait_for_selector(".backup-when")
        stale = pg.evaluate("(() => { const t = new Date(); t.setDate(t.getDate() - 20);"
                            " return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`; })()")
        pg.evaluate("(v) => localStorage.setItem('jobledger.lastBackup', v)", stale)
        pg.click("[data-view=board]"); pg.click("[data-view=data]")
        pg.wait_for_selector(".backup-remind")
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_backup_age_shows_on_board_and_pulse_and_banner_waits_for_14_days(self):
        # Issue #49: the last backup reads "N days ago" on the board, Pulse and Data tab. A non-blocking
        # banner appears once the backup is 14 or more days old, the phone has a job, and the data changed
        # since that backup. Dismissing it hides it for 7 days. A fresh backup, or none since the last
        # change, never shows it.
        pg = self.open()
        pg.click("[data-view=board]")
        self.add(pg, "Initech", "Analyst")
        pg.click("[data-view=data]")
        pg.wait_for_selector("[data-backup]")
        with pg.expect_download():
            pg.click("[data-backup]")
        pg.wait_for_selector(".backup-when")
        self.assertIn("today", pg.inner_text(".backup-when"))
        self.assertIsNotNone(pg.evaluate("localStorage.getItem('jobledger.lastBackup.at')"))
        self.assertEqual(pg.locator("#backup-banner").count(), 0)  # just backed up
        pg.click("[data-view=board]")
        self.assertIn("Last backup: today", pg.inner_text(".backup-age"))
        # Put the backup 15 days back. The add above saved the data today, after that backup: a change.
        pg.evaluate("""() => {
            const t = new Date(Date.now() - 15 * 86400000);
            const day = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`;
            localStorage.setItem('jobledger.lastBackup', day);
            localStorage.setItem('jobledger.lastBackup.at', String(t.getTime()));
        }""")
        pg.reload(); pg.wait_for_selector("#backup-banner")
        self.assertIn("15 days ago", pg.inner_text(".backup-age"))
        self.assertIn("Download a backup", pg.inner_text("#backup-banner"))
        pg.click("#backup-banner [data-backup-hide]")
        pg.wait_for_selector("#backup-banner", state="detached")
        hide_until = int(pg.evaluate("localStorage.getItem('jobledger.backupBanner.hideUntil')"))
        self.assertGreater(hide_until, int(pg.evaluate("Date.now()")) + 6 * 86400000)  # 7 days, not longer
        pg.reload(); pg.wait_for_selector("[data-view=board]")
        self.assertEqual(pg.locator("#backup-banner").count(), 0)  # still hidden after a relaunch
        pg.evaluate("localStorage.setItem('jobledger.backupBanner.hideUntil', '0')")
        pg.reload(); pg.wait_for_selector("#backup-banner")
        # Nothing changed since the backup: a backup recorded after the last save shows no banner.
        pg.evaluate("localStorage.setItem('jobledger.lastBackup.at', String(Date.now() + 60000))")
        pg.reload(); pg.wait_for_selector("[data-view=board]")
        self.assertEqual(pg.locator("#backup-banner").count(), 0)
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def stub_storage(self, persist):
        """Stubs navigator.storage before the page loads: persist is a JS function body, or None for no storage API.
        window.__persistCalls counts the calls to persist()."""
        if persist is None:
            stub = "Object.defineProperty(navigator, 'storage', { configurable: true, value: undefined });"
        else:
            stub = ("Object.defineProperty(navigator, 'storage', { configurable: true, value: { persist() {"
                    " window.__persistCalls++; return (" + persist + "); } } });")
        self.ctx.add_init_script("window.__persistCalls = 0; " + stub)

    def check_keep_hint(self, persist, calls, hint):
        # Issue #231: the browser is asked once, after the first successful save, and the Data tab says
        # whether it kept the data. The export button stays one tap away either way.
        self.stub_storage(persist)
        pg = self.open()
        self.add(pg, "Initech", "Analyst")
        if calls:
            pg.wait_for_function("window.__persistCalls > 0")
        self.add(pg, "Globex", "Engineer")  # a second save must not ask again
        pg.wait_for_timeout(300)
        self.assertEqual(pg.evaluate("window.__persistCalls"), calls)
        pg.click("[data-view=data]")
        pg.wait_for_selector(".keep-hint")
        self.assertEqual(pg.inner_text(".keep-hint"), hint)
        self.assertEqual(pg.locator("[data-backup]").count(), 1)
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_storage_granted_keeps_data_and_says_so(self):
        self.check_keep_hint("Promise.resolve(true)", 1, "Your data is protected from automatic clean-up.")

    def test_storage_denied_says_the_browser_may_clear_data(self):
        self.check_keep_hint("Promise.resolve(false)", 1,
                             "Your browser may clear this data if the phone runs low on space. Export a backup now and then.")

    def test_missing_storage_api_says_the_browser_may_clear_data(self):
        self.check_keep_hint(None, 0,
                             "Your browser may clear this data if the phone runs low on space. Export a backup now and then.")

    def test_erase_everything_on_this_phone(self):
        # Erase everything on this phone: a two-step confirm that names the job count and offers a backup
        # first. Cancel (the default focus) changes nothing; Erase empties the board, the saved record and
        # the last-backup date, and the board falls back to its first-run empty state.
        pg = self.open()
        self.add(pg, "Initech", "Analyst"); self.add(pg, "Globex", "Lead")
        pg.click("[data-view=data]")
        pg.click("[data-erase]")
        pg.wait_for_selector("[data-erase-no]")
        self.assertIn("2 jobs", pg.inner_text(".confirm"))
        self.assertEqual(pg.evaluate("document.activeElement.getAttribute('data-erase-no')"), "")
        pg.click("[data-erase-no]")
        pg.wait_for_selector("[data-erase]")
        self.assertEqual(pg.locator(".confirm").count(), 0)
        self.assertEqual(len(self.saved_record(pg)["jobs"]), 2)  # cancel changed nothing
        pg.click("[data-erase]")
        with pg.expect_download():
            pg.click("[data-backup]")  # download a backup first: the confirm stays open
        pg.wait_for_selector("[data-erase-yes]")
        self.assertIsNotNone(pg.evaluate("localStorage.getItem('jobledger.lastBackup')"))
        pg.click("[data-erase-yes]")
        pg.wait_for_selector("#toast >> text=Everything on this phone is erased.")
        pg.wait_for_selector("[data-first-run]")
        pg.wait_for_timeout(300)  # let the save finish
        record = self.saved_record(pg)
        for key in ("jobs", "events", "contacts", "prep", "interviews"):
            self.assertEqual(record[key], [], key)
        self.assertEqual(record["resume"], "")
        self.assertIsNone(pg.evaluate("localStorage.getItem('jobledger.lastBackup')"))
        self.assertIsNone(pg.evaluate("localStorage.getItem('jobledger.data')"))
        pg.reload(); pg.wait_for_selector("[data-first-run]")  # and it stays erased after a relaunch
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_unreadable_phone_record_is_kept_and_the_app_boots(self):
        # Item #109: a partial record (an interrupted write) used to reach local.ts and blank the app,
        # and the next save overwrote it. It is now refused at load, kept whole, and offered back.
        pg = self.open()
        self.add(pg, "Initech", "Analyst")
        pg.wait_for_timeout(300)
        bad = {"app": "jobledger", "version": 1}  # no jobs or events: what a half-finished write leaves
        pg.evaluate("""(bad) => new Promise((resolve, reject) => {
            const req = indexedDB.open('jobledger', 1);
            req.onupgradeneeded = () => req.result.createObjectStore('state');
            req.onsuccess = () => {
                const db = req.result, tx = db.transaction('state', 'readwrite');
                tx.objectStore('state').put(bad, 'data');
                tx.oncomplete = () => { db.close(); resolve(true); };
                tx.onerror = () => reject(tx.error);
            };
            req.onerror = () => reject(req.error);
        })""", bad)
        pg.reload()
        pg.wait_for_selector("#corrupt-banner")  # one line, not a blank page
        self.assertIn("could not be read", pg.inner_text("#corrupt-banner"))
        pg.wait_for_selector("[data-first-run]")  # it starts empty rather than guessing
        # the bad record is still where it was, untouched, and kept under its own key
        self.assertEqual(pg.evaluate("""() => new Promise((resolve, reject) => {
            const req = indexedDB.open('jobledger', 1);
            req.onupgradeneeded = () => req.result.createObjectStore('state');
            req.onsuccess = () => {
                const get = req.result.transaction('state', 'readonly').objectStore('state').get('data');
                get.onsuccess = () => resolve(get.result);
                get.onerror = () => reject(get.error);
            };
            req.onerror = () => reject(req.error);
        })"""), bad)
        self.assertEqual(json.loads(pg.evaluate("localStorage.getItem('jobledger.data.corrupt')")), bad)
        # the page offers the copy back as a download, unchanged
        with pg.expect_download() as dl:
            pg.click("[data-corrupt-download]")
        self.assertEqual(dl.value.suggested_filename, "jobledger-unreadable-data.txt")
        self.assertEqual(json.loads(Path(dl.value.path()).read_text()), bad)
        # using the app again saves over the bad record; the kept copy survives that
        self.add(pg, "Hooli", "PM")
        pg.wait_for_timeout(300)
        self.assertEqual(json.loads(pg.evaluate("localStorage.getItem('jobledger.data.corrupt')")), bad)
        pg.reload(); pg.wait_for_selector(".card >> text=Hooli")
        self.assertEqual(pg.locator("#corrupt-banner").count(), 0)  # a good record loads quietly
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_unreadable_banner_dismiss_meets_the_touch_floor_on_the_phone(self):
        # Item #1033: .update-dismiss gets a 48px floor at 560px and below; the unreadable-data
        # banner's dismiss (.corrupt-dismiss) must match it, and look the same on desktop.
        pg = self.open()
        self.add(pg, "Initech", "Analyst")
        pg.wait_for_timeout(300)
        bad = {"app": "jobledger", "version": 1}  # the same partial record the test above seeds
        pg.evaluate("""(bad) => new Promise((resolve, reject) => {
            const req = indexedDB.open('jobledger', 1);
            req.onupgradeneeded = () => req.result.createObjectStore('state');
            req.onsuccess = () => {
                const db = req.result, tx = db.transaction('state', 'readwrite');
                tx.objectStore('state').put(bad, 'data');
                tx.oncomplete = () => { db.close(); resolve(true); };
                tx.onerror = () => reject(tx.error);
            };
            req.onerror = () => reject(req.error);
        })""", bad)
        pg.reload()
        pg.wait_for_selector("#corrupt-banner")
        box = pg.locator(".corrupt-dismiss").bounding_box()
        self.assertGreaterEqual(box["width"], 48, "unreadable-data dismiss width at 390px")
        self.assertGreaterEqual(box["height"], 48, "unreadable-data dismiss height at 390px")
        # desktop keeps its look: the 48px floor is phone-only, so the padding and minimums stay as they were
        pg.set_viewport_size({"width": 1280, "height": 800})
        desk = pg.locator(".corrupt-dismiss").evaluate("""el => { const s = getComputedStyle(el);
            return [s.paddingTop, s.paddingRight, s.paddingBottom, s.paddingLeft, s.minWidth, s.minHeight]; }""")
        self.assertEqual(desk, ["4px", "6px", "4px", "6px", "auto", "auto"])
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_a_good_local_storage_copy_is_used_when_the_phone_record_is_bad(self):
        # load() tries the other store before giving up: a partial IndexedDB record must not hide a
        # readable localStorage one, and the partial record is still kept and reported.
        pg = self.open()
        now = int(time.time())
        good = {"app": "jobledger", "version": 1, "resume": "", "events": [], "contacts": [], "prep": [], "interviews": [],
                "jobs": [{"id": 1, "company": "Fallback", "title": "Analyst", "location": "", "pay": "", "url": "",
                          "posted_on": "", "description": "", "source": "", "stage": 1, "max_stage": 1,
                          "closed_reason": None, "follow_up_on": None, "stage_changed_at": now,
                          "created_at": now, "updated_at": now}]}
        bad = {"app": "jobledger", "version": 1, "jobs": "not a list", "events": []}
        pg.evaluate("""([good, bad]) => new Promise((resolve, reject) => {
            localStorage.setItem('jobledger.data', JSON.stringify(good));
            const req = indexedDB.open('jobledger', 1);
            req.onupgradeneeded = () => req.result.createObjectStore('state');
            req.onsuccess = () => {
                const db = req.result, tx = db.transaction('state', 'readwrite');
                tx.objectStore('state').put(bad, 'data');
                tx.oncomplete = () => { db.close(); resolve(true); };
                tx.onerror = () => reject(tx.error);
            };
            req.onerror = () => reject(req.error);
        })""", [good, bad])
        pg.reload()
        pg.wait_for_selector(".card >> text=Fallback")
        self.assertIn("could not be read", pg.inner_text("#corrupt-banner"))
        self.assertEqual(json.loads(pg.evaluate("localStorage.getItem('jobledger.data.corrupt')")), bad)
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_newer_fallback_survives_a_transient_idb_failure(self):
        # Item #108: after an IndexedDB write failure the edits land only in localStorage, but load()
        # used to return the older IndexedDB record whenever one existed, silently losing them.
        pg = self.open()
        self.add(pg, "Initech", "Analyst")
        pg.wait_for_timeout(300)
        self.assertEqual([j["company"] for j in self.saved_record(pg)["jobs"]], ["Initech"])
        self.assertIsNone(pg.evaluate("localStorage.getItem('jobledger.data')"))  # a good save leaves no fallback
        # the next writes fail at IndexedDB, the way a transient failure does
        pg.evaluate("""() => {
            IDBObjectStore.prototype.put = function () { throw new DOMException('transient failure', 'UnknownError'); };
        }""")
        self.add(pg, "Hooli", "PM")
        pg.wait_for_timeout(300)
        fallback = json.loads(pg.evaluate("localStorage.getItem('jobledger.data')"))
        self.assertEqual([j["company"] for j in fallback["jobs"]], ["Initech", "Hooli"])
        self.assertEqual([j["company"] for j in self.saved_record(pg)["jobs"]], ["Initech"])  # phone record is older
        # a fresh launch loads the newer fallback, not the stale phone record
        pg.reload(); pg.wait_for_selector(".card >> text=Hooli")
        board = pg.inner_text(".board")
        self.assertIn("Initech", board); self.assertIn("Hooli", board)
        self.assertEqual(pg.locator(".board .card").count(), 2)
        # and the next successful phone save retires the fallback
        self.add(pg, "Globex", "QA")
        pg.wait_for_timeout(300)
        self.assertEqual([j["company"] for j in self.saved_record(pg)["jobs"]], ["Initech", "Hooli", "Globex"])
        self.assertIsNone(pg.evaluate("localStorage.getItem('jobledger.data')"))
        self.assertIsNone(pg.evaluate("localStorage.getItem('jobledger.data.at')"))
        pg.reload(); pg.wait_for_selector(".card >> text=Globex")
        board = pg.inner_text(".board")
        self.assertIn("Initech", board); self.assertIn("Hooli", board)
        self.assertEqual(pg.locator(".board .card").count(), 3)
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_rejected_patch_changes_nothing_in_the_phone_engine(self):
        # Item #37: the engine used to assign the fields onto the row before move() rejected the stage,
        # so PATCH {company: 'Changed', stage: 9} answered 400 with company already changed.
        pg = self.open()
        self.add(pg, "Initech", "Analyst")
        res = pg.evaluate("""async () => {
            const get = async () => (await fetch('/api/jobs/1')).json();
            const patch = async (body) => {
                const r = await fetch('/api/jobs/1', {method: 'PATCH', body: JSON.stringify(body)});
                return {status: r.status, body: await r.json()};
            };
            const before = await get();
            const badStage = await patch({company: 'Changed', stage: 9});
            const afterBadStage = await get();
            const badField = await patch({title: 'Changed', follow_up_on: 'tomorrow'});
            const afterBadField = await get();
            const good = await patch({company: 'Changed', stage: 2});
            return {before, badStage, afterBadStage, badField, afterBadField, good};
        }""")
        self.assertEqual(res["badStage"]["status"], 400)
        self.assertIn("stage", res["badStage"]["body"]["error"])
        after = res["afterBadStage"]
        self.assertEqual((after["company"], after["title"], after["stage"]), ("Initech", "Analyst", res["before"]["stage"]))
        self.assertEqual(after["updated_at"], res["before"]["updated_at"])  # not even a timestamp write
        self.assertEqual(after["events"], res["before"]["events"])  # and no stage event
        self.assertEqual(res["badField"]["status"], 400)
        self.assertIn("follow_up_on", res["badField"]["body"]["error"])
        last = res["afterBadField"]
        self.assertEqual((last["title"], last["follow_up_on"]), ("Analyst", None))
        # a patch that is entirely valid still applies, fields and stage together
        self.assertEqual((res["good"]["status"], res["good"]["body"]["company"], res["good"]["body"]["stage"]), (200, "Changed", 2))
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_csv_import_undoes_only_the_formula_guard(self):
        # Issue #168: export prefixes a quote only when a cell starts with = + - or @ (the formula
        # guard), but import took a leading quote off every cell. A company named 'Tis Hiring lost
        # its apostrophe and a title starting with = or - its first character. Importing a file and
        # then importing its export must give back exactly the text that was typed.
        pg = self.open()
        res = pg.evaluate("""async () => {
            const send = async (body) => {
                const r = await fetch('/api/import', {method: 'POST', body: JSON.stringify(body)});
                return {status: r.status, body: await r.json()};
            };
            const first = await send({csv: "company,title\\n'Tis Hiring,=Lead Analyst\\nPlain,-Dash Role\\n"});
            const jobs = await (await fetch('/api/jobs?closed=1')).json();
            // the export's own file goes back in, the way a reader re-imports their own CSV
            const csv = await (await fetch('/api/export.csv')).text();
            const second = await send({csv});
            const after = await (await fetch('/api/jobs?closed=1')).json();
            return {first, jobs, csv, second, after};
        }""")
        self.assertEqual((res["first"]["status"], res["first"]["body"]), (201, {"imported": 2, "skipped": 0}))
        self.assertEqual(sorted((j["company"], j["title"]) for j in res["jobs"]),
                         [("'Tis Hiring", "=Lead Analyst"), ("Plain", "-Dash Role")])
        self.assertIn("'Tis Hiring,'=Lead Analyst", res["csv"])  # not a formula: written as typed
        self.assertIn("Plain,'-Dash Role", res["csv"])  # guarded on the way out
        # Issue #170: rows already in the list are skipped, so the export's own rows are not added twice
        self.assertEqual((res["second"]["status"], res["second"]["body"]), (201, {"imported": 0, "skipped": 2}))
        self.assertEqual(sorted((j["company"], j["title"]) for j in res["after"]),
                         [("'Tis Hiring", "=Lead Analyst"), ("Plain", "-Dash Role")])
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_matcher_and_search_run_on_the_phone(self):
        pg = self.open()
        pg.click("[data-view=data]")
        pg.fill("textarea[name=text]", "- Built weekly sales dashboards in Excel and SQL\n- Wrote Python scripts to clean data")
        pg.click("[data-resume-form] button[type=submit]")
        pg.wait_for_selector("#toast >> text=Resume saved")
        pg.click("[data-view=board]")
        self.add(pg, "Initech", "Analyst")
        pg.click(".card >> text=Initech")
        pg.click("[data-edit]")
        pg.fill("textarea[name=description]", "Requirements:\n- Strong SQL skills\n- Experience with Tableau")
        pg.click("form[data-form=edit] button[type=submit]")
        pg.wait_for_selector(".req")
        reqs = pg.inner_text(".panel:has(h3:text('How the posting matches'))")
        self.assertIn("Strong SQL skills", reqs); self.assertIn("Match", reqs); self.assertIn("Gap", reqs)
        pg.click("[data-go=board]")
        pg.fill("[data-search]", "tableau")
        pg.wait_for_selector(".search-count >> text=1 job match")
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_backup_moves_between_phone_and_server(self):
        pg = self.open()
        self.add(pg, "Initech", "Analyst")
        pg.click(".card >> text=Initech")
        pg.fill("[data-interview-form] input[name=starts_at]", "2031-05-06T14:30")
        pg.click("[data-interview-form] button[type=submit]"); pg.wait_for_selector("section:has(h3:text('Interviews')) .fu")
        pg.click("[data-view=data]")
        with pg.expect_download() as dl:
            pg.click("[data-backup]")
        backup = json.loads(Path(dl.value.path()).read_text())
        # the server can restore what the phone saved
        t = Tracker(Database())
        t.restore(backup)
        self.assertEqual([j["company"] for j in t.list_jobs()], ["Initech"])
        self.assertEqual(t.get_job(t.list_jobs()[0]["id"])["interviews"][0]["starts_at"], "2031-05-06T14:30")
        # and the phone can restore what the server saved
        t2 = Tracker(Database())
        j = t2.add_job({"company": "Hooli", "title": "PM", "stage": 1, "source": "Referral"})
        t2.add_contact(j["id"], {"name": "Dana", "email": "dana@hooli.example"})
        t2.add_default_prep(j["id"])
        f = Path(tempfile.mkdtemp()) / "server-backup.json"
        f.write_text(json.dumps(t2.backup()))
        pg.set_input_files("[data-restore-file]", str(f))
        pg.click("[data-restore-yes]")
        pg.click("[data-view=board]")
        pg.wait_for_selector(".card >> text=Hooli")
        self.assertNotIn("Initech", pg.inner_text(".board"))
        pg.click(".card >> text=Hooli")
        self.assertIn("Dana", pg.inner_text("section:has(h3:text('People'))"))
        self.assertIn("via Referral", pg.inner_text(".hero"))
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_csv_and_calendar_files(self):
        pg = self.open()
        f = Path(tempfile.mkdtemp()) / "jobs.csv"
        f.write_text('company,title,stage,status,source\nAcme,"Analyst, Data",Interview,active,LinkedIn\nGlobex,PM,Applied,rejected,\n')
        pg.click("[data-view=data]")
        pg.set_input_files("[data-import-file]", str(f))
        pg.wait_for_selector("#toast >> text=Imported 2 jobs")
        with pg.expect_download() as dl:
            pg.click("[data-export-csv]")
        out = Path(dl.value.path()).read_text()
        self.assertIn('"Analyst, Data"', out); self.assertIn("rejected", out)
        t = Tracker(Database())  # the server reads the phone's export
        self.assertEqual(t.import_csv(out)["imported"], 2)
        with pg.expect_download() as dl:
            pg.click("[data-ics-all]")
        ics = Path(dl.value.path()).read_text()
        self.assertIn("BEGIN:VEVENT", ics)
        self.assertRegex(ics, r"DTSTART:\d{8}T\d{6}Z")  # an exact moment, so any calendar app places it right
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_wording_suggestion_goes_straight_to_anthropic(self):
        seen = {}

        def anthropic(route):
            seen["headers"] = route.request.headers
            seen["body"] = json.loads(route.request.post_data)
            route.fulfill(status=200, content_type="application/json", headers={"access-control-allow-origin": "*"},
                          body=json.dumps({"content": [{"type": "text", "text": "Built weekly dashboards in Excel and SQL for the sales team."}]}))
        self.ctx.route("https://api.anthropic.com/**", anthropic)
        pg = self.open()
        pg.click("[data-view=data]")
        pg.fill("textarea[name=text]", "- Built weekly sales dashboards in Excel and SQL")
        pg.click("[data-resume-form] button[type=submit]")
        pg.wait_for_selector("#toast >> text=Resume saved")
        pg.fill("[data-key-form] input[name=key]", "sk-ant-test-key"); pg.click("[data-key-form] button[type=submit]")
        pg.wait_for_selector("#toast >> text=Key saved")
        pg.click("[data-view=board]")
        self.add(pg, "Initech", "Analyst")
        pg.click(".card >> text=Initech"); pg.click("[data-edit]")
        pg.fill("textarea[name=description]", "Requirements:\n- Build dashboards in SQL")
        pg.click("form[data-form=edit] button[type=submit]")
        pg.click("[data-suggest]")
        pg.wait_for_selector(".sug >> text=for the sales team")
        self.assertEqual(seen["headers"]["x-api-key"], "sk-ant-test-key")
        self.assertIn("Resume line: Built weekly sales dashboards in Excel and SQL", seen["body"]["messages"][0]["content"])
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_works_offline_after_first_visit(self):
        pg = self.open()
        self.add(pg, "Initech", "Analyst")
        pg.evaluate("navigator.serviceWorker.ready")
        pg.wait_for_function("navigator.serviceWorker.controller !== null || (location.reload(), false)", timeout=10000)
        pg.wait_for_timeout(300)
        self.ctx.set_offline(True)
        pg.reload(); pg.wait_for_selector(".card >> text=Initech")
        self.ctx.set_offline(False)
        self.assertEqual(self.api_calls, [])

    def test_connect_to_your_server_and_back(self):
        from tests.test_api import Server
        site = self.site.base.rstrip("/")
        srv = Server(token="pw", origins=[site])
        try:
            pg = self.open()
            self.ctx.unroute("**/api/**")  # this test talks to a real server on purpose
            self.add(pg, "OnPhone", "Kept locally")
            pg.click("[data-view=data]")
            self.assertIn(site, pg.inner_text("[data-where-form]"))  # tells you what to put in JL_ORIGINS
            pg.fill("[data-where-form] input[name=server]", "http://localhost:1")  # nothing there
            pg.click("[data-where-form] button[type=submit]")
            pg.wait_for_selector("[data-where-form] .err >> text=No JobLedger server answered")
            pg.fill("[data-where-form] input[name=server]", srv.base.replace("127.0.0.1", "localhost"))
            pg.click("[data-where-form] button[type=submit]")
            pg.wait_for_selector("[data-token-form]")  # the server asks for its password
            pg.fill("input[name=token]", "pw"); pg.click("[data-token-form] button[type=submit]")
            pg.wait_for_selector(".board")
            self.assertNotIn("OnPhone", pg.inner_text(".board"))
            pg.click("[data-add]")
            self.assertEqual(pg.locator("[data-fill-link]").count(), 1)  # the server can read links
            pg.click("[data-cancel-form]")
            self.add(pg, "OnServer", "Saved remotely")
            self.assertEqual([j["company"] for j in srv.app.state.tracker.list_jobs()], ["OnServer"])
            pg.click("[data-view=data]")
            self.assertIn("Using your JobLedger server", pg.inner_text("[data-where-form]"))
            pg.click("[data-use-phone]")
            pg.wait_for_selector(".card >> text=OnPhone")
            self.assertNotIn("OnServer", pg.inner_text(".board"))
            self.assertEqual(self.errors, [])
        finally:
            srv.stop()

    def test_job_deleted_on_the_server_says_so_on_the_phone(self):
        # Issue #1192: the phone talks to a real server here, so a delete made through the API behind
        # the page's back is the same stale-view case the server build has.
        from tests.test_api import Server
        site = self.site.base.rstrip("/")
        srv = Server(token="pw", origins=[site])
        try:
            pg = self.open()
            pg.evaluate("([url]) => { localStorage.setItem('jobledger.server', url); localStorage.setItem('jobledger.token', 'pw'); }", [srv.base])
            self.ctx.unroute("**/api/**")  # this test talks to a real server on purpose
            pg.reload()
            pg.wait_for_selector(".board")
            self.add(pg, "Gone Co", "Analyst")
            pg.click(".card >> text=Gone Co")
            pg.wait_for_selector(".hero h2")
            job_id = next(x["id"] for x in json.loads(srv.call("GET", "/api/jobs", token="pw")[1]) if x["company"] == "Gone Co")
            self.assertEqual(srv.call("DELETE", "/api/jobs/%d" % job_id, token="pw")[0], 204)
            pg.evaluate("window.dispatchEvent(new Event('jobledger:data'))")
            pg.wait_for_selector(".board")
            pg.wait_for_selector("#toast >> text=That job is gone.")
            self.assertEqual(pg.locator(".hero h2").count(), 0)
            self.assertEqual(self.errors, [])
        finally:
            srv.stop()

    def test_note_on_a_job_deleted_on_the_server_says_it_is_gone(self):
        # Issue #1192: the stale phone view answers a save with the plain sentence, not a raw 404.
        from tests.test_api import Server
        site = self.site.base.rstrip("/")
        srv = Server(token="pw", origins=[site])
        try:
            pg = self.open()
            pg.evaluate("([url]) => { localStorage.setItem('jobledger.server', url); localStorage.setItem('jobledger.token', 'pw'); }", [srv.base])
            self.ctx.unroute("**/api/**")  # this test talks to a real server on purpose
            pg.reload()
            pg.wait_for_selector(".board")
            self.add(pg, "Gone Co", "Analyst")
            pg.click(".card >> text=Gone Co")
            pg.wait_for_selector(".hero h2")
            job_id = next(x["id"] for x in json.loads(srv.call("GET", "/api/jobs", token="pw")[1]) if x["company"] == "Gone Co")
            self.assertEqual(srv.call("DELETE", "/api/jobs/%d" % job_id, token="pw")[0], 204)
            pg.fill("[data-note-form] textarea[name=text]", "Called them")
            pg.click("[data-note-form] button")
            pg.wait_for_selector("#toast >> text=That job is gone.")
            self.assertNotIn("Not found", pg.inner_text("#toast"))
            self.assertEqual(self.errors, [])
        finally:
            srv.stop()

    def test_hosted_demo_leaves_the_app_alone(self):
        if not (APP / "demo" / "index.html").exists():
            self.skipTest("run python preview/build_preview.py")
        pg = self.open()
        self.add(pg, "Initech", "Analyst")
        pg.evaluate("navigator.serviceWorker.ready")
        pg.goto(self.site.base + "demo/"); pg.wait_for_selector(".pv")
        # Issue #140: the demo board also shows one stage at a time on the phone; Northwind is in Interview.
        pg.click('[data-jump="3"]')
        self.assertIn("Northwind", pg.inner_text(".board"))  # sample data, not mine
        self.ctx.set_offline(True)
        pg.goto(self.site.base); pg.wait_for_selector(".card >> text=Initech")  # the offline copy is still the app
        self.ctx.set_offline(False)
        self.assertNotIn("Northwind", pg.inner_text(".board"))
        self.assertEqual(self.api_calls, [])

    def test_demo_shows_no_backup_line_and_stores_nothing(self):
        # Issue #212: the demo's sample data is not the user's and its backup button cannot download,
        # so it never records a backup date and never nudges — even with a date left in storage.
        if not (APP / "demo" / "index.html").exists():
            self.skipTest("run python preview/build_preview.py")
        pg = self.open()
        pg.evaluate("localStorage.setItem('jobledger.lastBackup', '2020-01-01')")
        pg.goto(self.site.base + "demo/"); pg.wait_for_selector(".pv")
        pg.click("[data-view=data]"); pg.wait_for_selector("[data-backup]")
        self.assertEqual(pg.locator(".backup-when").count(), 0)
        self.assertEqual(pg.locator(".backup-remind").count(), 0)
        pg.click("[data-backup]")
        pg.wait_for_selector("#toast >> text=needs the full app")
        self.assertEqual(pg.evaluate("localStorage.getItem('jobledger.lastBackup')"), "2020-01-01")  # untouched
        self.assertEqual(self.api_calls, [])

    def test_install_files(self):
        pg = self.open()
        manifest = pg.evaluate("fetch('manifest.webmanifest').then(r => r.json())")
        self.assertEqual((manifest["start_url"], manifest["scope"], manifest["display"]), ("./", "./", "standalone"))
        self.assertTrue(all(not i["src"].startswith("/") for i in manifest["icons"]))  # works under any folder
        # Issue #239 and #342: manifest shortcuts use the existing 192px icon.
        self.assertEqual(manifest["id"], "./")
        self.assertEqual(manifest["lang"], "en")
        self.assertEqual(len(manifest["shortcuts"]), 2)
        add_shortcut, pulse_shortcut = manifest["shortcuts"]
        self.assertEqual((add_shortcut["name"], add_shortcut["url"]), ("Add job", "./?add=1"))
        self.assertEqual((pulse_shortcut["name"], pulse_shortcut["url"]), ("Pulse", "./?tab=pulse"))
        self.assertEqual(add_shortcut["icons"][0]["src"], "icon-192.png")
        self.assertEqual(pulse_shortcut["icons"][0]["src"], "icon-192.png")

    def test_due_today_shortcut_opens_pulse_and_cleans_url(self):
        pg = self.ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.site.base + "?tab=pulse")
        pg.wait_for_selector("[data-view=pulse][aria-selected=true]")
        self.assertEqual(pg.evaluate("location.search"), "")
        self.assertEqual(self.errors, [])

    def test_unknown_tab_shortcut_opens_board(self):
        pg = self.ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.site.base + "?tab=nonsense")
        pg.wait_for_selector("[data-view=board][aria-selected=true]")
        self.assertEqual(pg.evaluate("location.search"), "?tab=nonsense")
        self.assertEqual(self.errors, [])

    def test_shortcut_queries_are_cleared_without_a_history_entry(self):
        # Issue #1073: the shortcut parameters are taken out with replaceState, so a cold start with
        # either query adds no back-stack entry. Only the Add job form pushes one, the same entry it
        # pushes when opened from the button, so Back closes the form. The Add job form opens with
        # focus on Company. The cold start is measured against a plain load of the app.
        plain = self.ctx.new_page()
        plain.on("pageerror", lambda e: self.errors.append(str(e)))
        plain.goto(self.site.base)
        plain.wait_for_selector(".board")
        plain_length = plain.evaluate("history.length")
        pulse = self.ctx.new_page()
        pulse.on("pageerror", lambda e: self.errors.append(str(e)))
        pulse.goto(self.site.base + "?tab=pulse")
        pulse.wait_for_selector("[data-view=pulse][aria-selected=true]")
        self.assertEqual(pulse.evaluate("location.search"), "")
        self.assertEqual(pulse.evaluate("history.length"), plain_length)
        add = self.ctx.new_page()
        add.on("pageerror", lambda e: self.errors.append(str(e)))
        add.goto(self.site.base + "?add=1")
        add.wait_for_selector("form[data-form=add]")
        self.assertEqual(add.evaluate("location.search"), "")
        self.assertEqual(add.evaluate("document.activeElement.name"), "company")
        self.assertEqual(add.evaluate("history.length"), plain_length + 1)  # the form's own entry
        self.assertEqual(self.errors, [])

    def test_add_job_shortcut_opens_the_form_once(self):
        # Issue #239: the manifest's Add job shortcut lands on ./?add=1. The form opens on load and
        # the parameter is taken out of the address bar with history.replaceState, so a reload of
        # the cleaned URL does not reopen it. The phone service worker still serves the app for
        # that URL, offline included.
        pg = self.ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.site.base + "?add=1")
        pg.wait_for_selector("form[data-form=add]")
        pg.wait_for_selector(".board")  # the app boots behind the open form
        self.assertEqual(pg.evaluate("location.search"), "")  # the parameter is gone
        self.assertEqual(pg.input_value("input[name=company]"), "")
        # a reload of the cleaned address does not open the form again
        pg.reload()
        pg.wait_for_selector(".board")
        self.assertEqual(pg.locator("form[data-form=add]").count(), 0)
        # the service worker serves the app for the shortcut URL, even offline
        pg.evaluate("navigator.serviceWorker.ready")
        pg.wait_for_function("navigator.serviceWorker.controller !== null || (location.reload(), false)", timeout=10000)
        pg.wait_for_timeout(300)
        self.ctx.set_offline(True)
        pg.goto(self.site.base + "?add=1")
        pg.wait_for_selector(".board")
        pg.wait_for_selector("form[data-form=add]")
        self.ctx.set_offline(False)
        self.assertEqual(self.api_calls, [])
        self.assertEqual(self.errors, [])

    def test_job_form_keyboard_hints(self):
        # Issue #444: the add form's text fields tell the phone keyboard what to do. Company, title and
        # location start capitalised, never offer autofill history, and Enter reads as Next. Pay
        # keeps a text keyboard. The last single-line field (Where you found it) reads Enter as Done.
        pg = self.open()
        pg.click("[data-add]"); pg.wait_for_selector("form[data-form=add]")
        hints = pg.evaluate("""() => Object.fromEntries(['company', 'title', 'location', 'pay', 'source'].map((n) => {
            const el = document.querySelector(`form[data-form=add] input[name=${n}]`);
            return [n, { cap: el.getAttribute('autocapitalize'), ac: el.getAttribute('autocomplete'),
                         enter: el.getAttribute('enterkeyhint'), mode: el.getAttribute('inputmode') }];
        }))""")
        for n in ("company", "title", "location"):
            self.assertEqual(hints[n], {"cap": "words", "ac": "off", "enter": "next", "mode": None}, n)
        self.assertEqual(hints["pay"], {"cap": None, "ac": None, "enter": "next", "mode": "text"})
        self.assertEqual(hints["source"]["enter"], "done")
        self.assertEqual(self.errors, [])
        pg.close()

    def test_paste_posting_button_fills_description(self):
        # clipboard needs explicit grants even in a trusted test context
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844},
                                       permissions=["clipboard-read", "clipboard-write"])
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.site.base); pg.wait_for_selector(".board")
        pg.click("[data-view=data]")
        pg.fill("textarea[name=text]", "- Wrote Python scripts to clean data")
        pg.click("[data-resume-form] button[type=submit]")
        pg.wait_for_selector("#toast >> text=Resume saved")
        pg.click("[data-view=board]")
        pg.evaluate("navigator.clipboard.writeText('Requirements:\\n- Strong SQL skills')")
        pg.click("[data-add]"); pg.wait_for_selector("[data-paste-posting]")
        self.assertIn("matching runs on it", pg.inner_text("form[data-form=add]"))
        pg.click("[data-paste-posting]")
        pg.wait_for_selector("#toast >> text=Pasted")
        self.assertEqual(pg.eval_on_selector("textarea[name=description]", "el => el.value"),
                         "Requirements:\n- Strong SQL skills")
        # pasting is not a no-op: the matcher runs on the pasted text after save
        pg.fill("input[name=company]", "Initech"); pg.fill("input[name=title]", "Analyst")
        pg.click("form[data-form=add] button[type=submit]"); pg.wait_for_selector(".req")
        self.assertIn("Strong SQL skills", pg.inner_text(".panel:has(h3:text('How the posting matches'))"))
        ctx.close()
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_phone_board_shows_one_stage_at_a_time(self):
        # Issue #140 (DESIGN W4): at 390px the board shows one stage at a time, switched from the
        # stage strip, so there is never a sideways scroll on the board itself. A card still moves
        # between stages in two taps via its Move menu, and desktop keeps all five columns.
        pg = self.open()
        # Two jobs, both Applied (stage 1). The add form only offers Saved/Applied as starting
        # stages (STAGES.slice(0, 2)) — later stages come from a move, the same way a user gets there.
        self.add(pg, "Initech", "Analyst")
        self.add(pg, "Hooli", "PM")
        # the phone board has no horizontal overflow anywhere on the page
        self.assertEqual(pg.evaluate("document.documentElement.scrollWidth"), 390)
        self.assertTrue(pg.eval_on_selector(".board", "el => el.scrollWidth <= el.clientWidth"))
        # only one stage is on screen at a time, and it is the stage the last add landed in
        self.assertEqual(pg.locator(".board .col:visible").count(), 1)
        self.assertEqual(pg.locator(".board .col:visible").get_attribute("aria-label"), "Applied")
        self.assertEqual(pg.get_attribute('[data-jump="1"]', "aria-pressed"), "true")
        self.assertIn("Initech", pg.inner_text(".board"))
        self.assertIn("Hooli", pg.inner_text(".board"))

        # two taps: the card's Move button, then the stage it goes to (Screen = 2)
        pg.click('.card:has-text("Hooli") [data-move]')
        pg.click('[data-move-to="2"][data-open]')
        pg.wait_for_selector("#toast >> text=Moved to Screen")
        # the board does not jump stages underneath the moving card: still Applied, showing Initech
        self.assertEqual(pg.locator(".board .col:visible").get_attribute("aria-label"), "Applied")
        self.assertEqual(pg.get_attribute('[data-jump="1"]', "aria-pressed"), "true")
        self.assertIn("Initech", pg.inner_text(".board"))
        self.assertNotIn("Hooli", pg.inner_text(".board"))

        # tapping a stage in the strip switches the visible stage, and only that stage's cards
        pg.click('[data-jump="2"]')
        self.assertEqual(pg.locator(".board .col:visible").count(), 1)
        self.assertEqual(pg.locator(".board .col:visible").get_attribute("aria-label"), "Screen")
        self.assertEqual(pg.get_attribute('[data-jump="2"]', "aria-pressed"), "true")
        self.assertEqual(pg.get_attribute('[data-jump="1"]', "aria-pressed"), "false")
        self.assertIn("Hooli", pg.inner_text(".board"))
        self.assertNotIn("Initech", pg.inner_text(".board"))

        # back to Applied, still only Initech there
        pg.click('[data-jump="1"]')
        self.assertIn("Initech", pg.inner_text(".board"))
        self.assertNotIn("Hooli", pg.inner_text(".board"))

        # an empty stage still shows as one column with its empty message, not a sideways scroll
        pg.click('[data-jump="3"]')
        self.assertEqual(pg.locator(".board .col:visible").get_attribute("aria-label"), "Interview")
        self.assertTrue(pg.eval_on_selector(".board", "el => el.scrollWidth <= el.clientWidth"))
        self.assertNotIn("Initech", pg.inner_text(".board"))
        self.assertNotIn("Hooli", pg.inner_text(".board"))

        # a search stacks every stage at once (a match can be in any column) and still never scrolls
        pg.fill("[data-search]", "initech")
        pg.wait_for_selector(".search-count >> text=1 job match")
        self.assertIn("Initech", pg.inner_text(".board"))
        self.assertTrue(pg.eval_on_selector(".board", "el => el.scrollWidth <= el.clientWidth"))
        pg.click("[data-search-clear]")

        # desktop layout is untouched: all five stages side by side again
        pg.set_viewport_size({"width": 1200, "height": 900})
        self.assertEqual(pg.locator(".board .col:visible").count(), 5)
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_haptics_fire_only_on_confirms_and_steppers(self):
        # RB-1 / item #115: one confirm haptic on save, delete and follow-up; a light tick on a
        # stage move; nothing on passive surfaces (switching tabs). A stubbed navigator.vibrate
        # records each pattern so the test sees exactly which sites fired.
        stub = """
            window.__vibes = [];
            Object.defineProperty(navigator, 'vibrate', {
                configurable: true,
                value: function (pattern) { window.__vibes.push(pattern); return true; },
            });
        """
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844})
        ctx.add_init_script(script=stub)
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.site.base); pg.wait_for_selector(".board")
        pg.click("[data-view=data]"); pg.click("[data-view=board]")
        self.assertEqual(pg.evaluate("window.__vibes.slice()"), [])  # H-4: tabs are a passive surface

        pg.click("[data-add]")
        pg.fill("input[name=company]", "Initech"); pg.fill("input[name=title]", "Analyst")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        self.assertEqual(pg.evaluate("window.__vibes.slice()"), [20])  # H-2: save job

        pg.click('[data-stage="2"]')
        pg.wait_for_selector("#toast >> text=Moved to Screen")
        self.assertEqual(pg.evaluate("window.__vibes.slice()"), [20, 10])  # H-3: stage move is a light tick

        pg.fill("[data-fu]", "2031-05-06")
        pg.wait_for_selector("#toast >> text=Follow-up date set")
        self.assertEqual(pg.evaluate("window.__vibes.slice()"), [20, 10, 20])  # H-2: follow-up set

        pg.click("[data-delete]")
        self.assertEqual(pg.evaluate("window.__vibes.slice()"), [20, 10, 20])  # opening the confirm is not the confirm
        pg.click("[data-delete-yes]")
        pg.wait_for_selector(".board")
        self.assertEqual(pg.evaluate("window.__vibes.slice()"), [20, 10, 20, 20])  # H-2: delete confirmed
        ctx.close()

        # reduced motion silences the whole thing; the toast/visual signal is unchanged
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
        ctx.add_init_script(script=stub)
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.site.base); pg.wait_for_selector(".board")
        self.add(pg, "Initech", "Analyst")
        self.assertEqual(pg.evaluate("window.__vibes.slice()"), [])
        ctx.close()
        self.assertEqual(self.errors, [])


@browser_required(ROOT / "dist" / "preview.html")
class Demo(unittest.TestCase):
    def test_demo_runs_from_a_single_file(self):
        html = (ROOT / "dist" / "preview.html").read_text()
        f = Path(tempfile.mkdtemp()) / "demo.html"
        f.write_text('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"></head><body>' + html + "</body></html>")
        errors = []
        with sync_playwright() as pw:
            b = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
            pg = b.new_page(viewport={"width": 390, "height": 844})
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(f.as_uri()); pg.wait_for_selector(".board .card")
            self.assertIn("Sample data", pg.inner_text(".pv"))
            # Issue #140: the phone board shows one stage at a time; Northwind is in Interview.
            pg.click('[data-jump="3"]')
            pg.click(".card >> text=Northwind"); pg.wait_for_selector(".req")  # the matcher runs in the page
            pg.click("[data-edit]")
            pg.fill("textarea[name=description]", "Requirements:\n- Strong SQL\n- Kubernetes")
            pg.click("form[data-form=edit] button[type=submit]")
            pg.wait_for_selector(".req >> text=Kubernetes")  # edited postings are matched too
            pg.click("[data-view=data]"); pg.click("[data-backup]")
            pg.wait_for_selector("#toast >> text=needs the full app")
            self.assertEqual(pg.evaluate("document.documentElement.scrollWidth"), 390)
            b.close()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
