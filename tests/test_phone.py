"""Browser tests for the phone app (dist/app, served as plain static files with no JobLedger server) and the
demo preview. Skipped when Playwright or the built files are missing."""
import functools, http.server, json, os, shutil, sys, tempfile, threading, time, unittest
import struct
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
APP = ROOT / "dist" / "app"
SW = ROOT / "src" / "pwa" / "sw-phone.js"
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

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
                      "'./icon-512.png', './icon-maskable-512.png'];"
                      , src)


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


@unittest.skipUnless(sync_playwright and (APP / "index.html").exists(), "needs playwright and `npm run build`")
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

    def saved_at(self, pg):
        """The saved_at written beside that record: the time save() stamps every successful write."""
        return pg.evaluate("""() => new Promise((resolve, reject) => {
            const req = indexedDB.open('jobledger', 1);
            req.onupgradeneeded = () => req.result.createObjectStore('state');
            req.onsuccess = () => {
                const get = req.result.transaction('state', 'readonly').objectStore('state').get('saved_at');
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

    def test_older_tab_save_is_refused_and_the_newer_record_is_intact(self):
        # Issue #555: save() was last-write-wins, so a second tab (or a webview beside a tab) holding
        # an older copy overwrote every edit the first window had made, silently.
        # Two tabs here are two store instances over the one IndexedDB. Each remembers the saved_at
        # it loaded. The second tab loads the record as it stands, the first window then saves an
        # edit, and the second tab's own save is refused: the stored record and its saved_at stay
        # exactly as the first window wrote them, and the second tab shows one calm line with Reload.
        first = self.open()
        self.add(first, "Initech", "Analyst")
        first.wait_for_timeout(300)  # let the save finish before the second tab reads it
        second = self.open()  # a second store instance over the same record
        second.wait_for_selector(".card >> text=Initech")
        loaded_at = self.saved_at(second)
        self.assertIsInstance(loaded_at, int)
        # the first window saves an edit the second tab has not seen
        self.add(first, "Globex", "Engineer")
        first.wait_for_timeout(300)
        newer_at = self.saved_at(first)
        self.assertGreater(newer_at, loaded_at)
        # the second tab's next change is refused instead of overwriting that edit
        self.add(second, "Hooli", "PM")
        second.wait_for_timeout(300)
        record = self.saved_record(second)
        self.assertEqual([j["company"] for j in record["jobs"]], ["Initech", "Globex"])
        self.assertEqual(self.saved_at(second), newer_at)
        # one calm line, role=status, with a Reload that brings the newer record in
        second.wait_for_selector("#stale-banner")
        self.assertEqual(second.get_attribute("#stale-banner", "role"), "status")
        self.assertEqual(second.inner_text("#stale-banner span"),
                         "Your jobs changed in another window. Reload to see them.")
        second.click("[data-stale-reload]")
        second.wait_for_selector(".card >> text=Initech")
        board = second.inner_text(".board")
        self.assertIn("Initech", board); self.assertIn("Globex", board)
        self.assertNotIn("Hooli", board)
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_rejected_patch_changes_nothing_in_the_phone_engine(self):