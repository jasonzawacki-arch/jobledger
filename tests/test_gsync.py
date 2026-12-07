"""Google Drive sync in the phone app, against a stand-in for Google (sign-in and Drive are faked in the browser):
not offered without a client ID or in the demo, turn on, jobs sync between devices both ways, deletes travel,
records from two devices with the same id are renumbered on the first Combine (each to an id no other record in
that table or in Drive holds, even with 300 conflicting events, Issue #507), restored child records get distinct
ids so an unrelated remote item at the same small id cannot replace them, conflicting edits resolve per-record
last-writer-wins (ties go to the remote copy, as mergeItems() implements), expired access shows a Sync
button, a copy in Drive that does not parse stops the sync with a message and uploads nothing, and a sync file
deleted in Drive (before or during a sync) is created again. Skipped when Playwright or the built files are missing.

Standalone-run prerequisite: the demo check in test_not_offered_without_client_id_or_in_demo loads
`demo/` served next to the phone app, and that folder only exists after `python preview/build_preview.py`
(which itself needs `npm run build` first). Run `npm run build && python preview/build_preview.py` before
running this module on its own. CI's browser job does exactly that, then runs this module with the others."""
import json, os, re, sys, unittest
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # `tests` is importable when run as a script
from tests.test_phone import APP, ROOT, Static, sync_playwright
from tests._browser import browser_required

FAKE_GSI = """window.google = { accounts: { oauth2: {
  initTokenClient(cfg) { return { requestAccessToken(o) { window.__gsi = (window.__gsi || 0) + 1;
    setTimeout(() => cfg.callback({ access_token: 'tok' + Date.now(), expires_in: window.__expIn || 3600 }), 20); } }; },
  revoke(t, cb) { cb && cb(); } } } };"""
CORS = {"access-control-allow-origin": "*", "access-control-allow-headers": "authorization, content-type", "access-control-allow-methods": "GET, POST, PATCH, OPTIONS"}


class FakeDrive:
    def __init__(self):
        self.files = {}
        self.vanish_on_patch = False  # the next PATCH finds the file deleted, as if removed mid-sync

    def items(self):
        f = [x for x in self.files.values() if x["name"] == "jobledger-sync.json"]
        return json.loads(f[0]["body"])["items"] if f else {}

    def raw(self):
        """The sync file's exact bytes in the fake Drive, or None when it is gone."""
        f = [x for x in self.files.values() if x["name"] == "jobledger-sync.json"]
        return f[0]["body"] if f else None

    def seed(self, items):
        """Put the sync file in the fake Drive as another device left it."""
        self.files["f0"] = {"name": "jobledger-sync.json",
                            "body": json.dumps({"app": "jobledger", "version": 1, "at": 0, "items": items})}

    def corrupt(self, body):
        """Replace the sync file's bytes with something that does not parse, as a cut-off or garbled download."""
        for f in self.files.values():
            if f["name"] == "jobledger-sync.json":
                f["body"] = body
                return
        raise AssertionError("no sync file in the fake Drive")

    def delete_sync_file(self):
        """Delete the sync file in the fake Drive, as if the user removed it from Drive."""
        self.files = {k: f for k, f in self.files.items() if f["name"] != "jobledger-sync.json"}

    def route(self, route):
        req = route.request
        u = urlparse(req.url)
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=CORS)
        if not (req.headers.get("authorization") or "").startswith("Bearer tok"):
            return route.fulfill(status=401, headers=CORS, body="{}")
        j = lambda o: route.fulfill(status=200, headers={**CORS, "content-type": "application/json"}, body=json.dumps(o))
        if u.path == "/oauth2/v3/userinfo":
            return j({"email": "tester@example.com"})
        if u.path == "/drive/v3/files" and req.method == "GET":
            name = re.search(r"name='([^']+)'", parse_qs(u.query)["q"][0]).group(1)
            return j({"files": [{"id": i} for i, f in self.files.items() if f["name"] == name]})
        m = re.match(r"^/drive/v3/files/([^/]+)$", u.path)
        if m and req.method == "GET":
            if m.group(1) not in self.files:
                return route.fulfill(status=404, headers=CORS, body="{}")
            return route.fulfill(status=200, headers={**CORS, "content-type": "application/json"}, body=self.files[m.group(1)]["body"])
        m = re.match(r"^/upload/drive/v3/files/([^/]+)$", u.path)
        if m and req.method == "PATCH":
            if self.vanish_on_patch:
                self.vanish_on_patch = False
                self.files.pop(m.group(1), None)
            if m.group(1) not in self.files:
                return route.fulfill(status=404, headers=CORS, body="{}")
            self.files[m.group(1)]["body"] = req.post_data
            return j({"id": m.group(1)})
        if u.path == "/upload/drive/v3/files" and req.method == "POST":
            b = re.search(r"boundary=(\S+)", req.headers["content-type"]).group(1)
            parts = [p for p in req.post_data.split("--" + b) if p.strip() and p.strip() != "--"]
            meta = json.loads(parts[0].split("\r\n\r\n", 1)[1].strip())
            assert meta["parents"] == ["appDataFolder"], meta
            fid = "f%d" % (len(self.files) + 1)
            self.files[fid] = {"name": meta["name"], "body": parts[1].split("\r\n\r\n", 1)[1].rstrip("\r\n")}
            return j({"id": fid})
        return route.fulfill(status=404, headers=CORS, body="{}")


@browser_required(APP / "index.html")
class GoogleDriveSync(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
        cls.site = Static(APP)

    @classmethod
    def tearDownClass(cls):
        cls.site.stop(); cls.browser.close(); cls.pw.stop()

    def setUp(self):
        self.errors, self.ctxs, self.drive = [], [], FakeDrive()

    def tearDown(self):
        for c in self.ctxs:
            c.close()

    def device(self, client=True, exp=3600, base=None, pin=None):
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844})
        self.ctxs.append(ctx)
        init = f"window.GSYNC_CLIENT_ID='test-client';window.__expIn={exp};" if client else "window.GSYNC_CLIENT_ID='';"
        if pin is not None:
            init = f"window.__pin={pin};Date.now=()=>window.__pin;" + init  # frozen clock, advanced by hand
        ctx.add_init_script(init)
        ctx.route("https://accounts.google.com/gsi/client", lambda r: r.fulfill(status=200, content_type="text/javascript", body=FAKE_GSI))
        ctx.route(re.compile(r"^https://www\.googleapis\.com/.*"), self.drive.route)
        ctx.route("**/api/**", lambda r: r.abort())  # never a JobLedger server
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(base or self.site.base)
        pg.wait_for_selector(".pv" if base else ".board")
        return pg

    def add(self, pg, company):
        pg.click("[data-view=board]")
        pg.click("[data-add]")
        pg.fill("input[name=company]", company); pg.fill("input[name=title]", "Analyst")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        pg.click("[data-go=board]")

    def board(self, pg):
        pg.click("[data-view=board]"); pg.wait_for_timeout(200)
        return pg.inner_text(".board")

    def turn_on(self, pg):
        pg.click("[data-view=data]")
        pg.click("[data-gs-on]"); pg.wait_for_timeout(1200)

    def sync_now(self, pg):
        pg.click("[data-view=data]")
        pg.click("[data-gs-now]"); pg.wait_for_timeout(1200)

    def set_remote(self, key, t, v):
        """Rewrite one record in the fake Drive file, as if another device had synced it."""
        for f in self.drive.files.values():
            if f["name"] == "jobledger-sync.json":
                doc = json.loads(f["body"])
                doc["items"][key] = {"t": t, "v": v}
                f["body"] = json.dumps(doc)
                return
        raise AssertionError("no sync file in the fake Drive")

    def del_remote(self, key):
        """Remove one record from the fake Drive file entirely, as if it had never been synced there."""
        for f in self.drive.files.values():
            if f["name"] == "jobledger-sync.json":
                doc = json.loads(f["body"])
                doc["items"].pop(key, None)
                f["body"] = json.dumps(doc)
                return
        raise AssertionError("no sync file in the fake Drive")

    @staticmethod
    def job_record(id, company, at):
        """A job in the shape the phone stores it."""
        return {"id": id, "company": company, "title": "Analyst", "location": "", "pay": "", "url": "",
                "posted_on": "", "description": "", "source": "", "stage": 1, "max_stage": 1,
                "closed_reason": None, "follow_up_on": None, "stage_changed_at": at,
                "created_at": at, "updated_at": at}

    def seed_record(self, pg, record):
        """Save a phone record as the app would have, then reload so the engine loads it."""
        pg.evaluate("""(d) => new Promise((resolve, reject) => {
            const req = indexedDB.open('jobledger', 1);
            req.onupgradeneeded = () => req.result.createObjectStore('state');
            req.onsuccess = () => {
                const db = req.result, tx = db.transaction('state', 'readwrite');
                tx.objectStore('state').put(d, 'data');
                tx.oncomplete = () => { db.close(); resolve(true); };
                tx.onerror = () => reject(tx.error);
            };
            req.onerror = () => reject(req.error);
        })""", record)
        pg.reload()
        pg.wait_for_selector(".board")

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

    def edit_description(self, pg, company, text):
        pg.click("[data-view=board]")
        pg.click(f".card >> text={company}"); pg.click("[data-edit]")
        pg.fill("textarea[name=description]", text)
        pg.click("form[data-form=edit] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        pg.click("[data-go=board]")

    # --- Issue #22: gated-IndexedDB-open harness for the saveMeta race ---
    # Patches IDBFactory.prototype.open in the current document. When armed, the
    # NEXT open returns a fake request whose completion is held until
    # release_idb_gate(); later opens pass through (or fail, in 'fail' mode).
    # Tracker.saved()'s saveMeta open is the first open of an edit's save
    # callback (save()'s data open is queued on its promise chain), so arming
    # just before an edit's submit deterministically holds that saveMeta.
    def install_idb_gate(self, pg):
        pg.evaluate("""() => {
          if (window.__mtGate) return;
          const orig = IDBFactory.prototype.open;
          const gate = window.__mtGate = { orig, mode: 'normal', armed: false, held: null };
          IDBFactory.prototype.open = function(name, version) {
            if (gate.armed) {
              gate.armed = false;
              const fake = { result: undefined, error: null, onsuccess: null, onerror: null,
                             onupgradeneeded: null, onblocked: null, readyState: 'pending' };
              gate.held = { fake, args: [name, version], mode: gate.mode };
              return fake;
            }
            if (gate.mode === 'fail') {
              const fake = { result: undefined, error: null, onsuccess: null, onerror: null,
                             onupgradeneeded: null, onblocked: null, readyState: 'pending' };
              setTimeout(() => { fake.error = new DOMException('forced IndexedDB failure for test', 'AbortError');
                                 if (fake.onerror) fake.onerror(new Event('error')); }, 0);
              return fake;
            }
            return gate.orig.call(this, name, version);
          };
        }""")

    def arm_idb_gate(self, pg, mode="normal"):
        pg.evaluate(f"() => {{ window.__mtGate.mode = '{mode}'; window.__mtGate.armed = true; }}")

    def release_idb_gate(self, pg):
        released = pg.evaluate("""() => {
          const gate = window.__mtGate; if (!gate || !gate.held) return false;
          const held = gate.held; gate.held = null;
          if (held.mode === 'fail') {
            held.fake.error = new DOMException('forced IndexedDB failure for test', 'AbortError');
            if (held.fake.onerror) held.fake.onerror(new Event('error'));
            return true;
          }
          const real = gate.orig.call(indexedDB, held.args[0], held.args[1]);
          real.onupgradeneeded = (e) => { held.fake.result = real.result; if (held.fake.onupgradeneeded) held.fake.onupgradeneeded(e); };
          real.onsuccess = (e) => { held.fake.result = real.result; if (held.fake.onsuccess) held.fake.onsuccess(e); };
          real.onerror = (e) => { held.fake.error = real.error; if (held.fake.onerror) held.fake.onerror(e); };
          return true;
        }""")
        self.assertTrue(released, "expected a gated IndexedDB open to be held")

    def persisted_mt(self, pg):
        return pg.evaluate("""() => new Promise((resolve, reject) => {
          const req = indexedDB.open('jobledger', 1);
          req.onsuccess = () => { const db = req.result;
            try { const get = db.transaction('state', 'readonly').objectStore('state').get('mt');
                  get.onsuccess = () => resolve(get.result || {});
                  get.onerror = () => reject(String(get.error)); }
            catch (e) { reject(String(e)); } };
          req.onerror = () => reject(String(req.error));
        })""")

    def gated_edit_then_restore(self, pg, backup, mode="normal"):
        """Arm the gate, edit Acme (its saveMeta is held), restore `backup`
        (its saveMeta({}) is not held), settle, then release the gate."""
        pg.click("[data-view=board]")
        pg.click(".card >> text=Acme"); pg.click("[data-edit]")
        pg.fill("textarea[name=description]", "gated pre-restore edit")
        self.arm_idb_gate(pg, mode)
        pg.click("form[data-form=edit] button[type=submit]")
        pg.wait_for_selector(".hero h2")  # the edit happened; its saveMeta is held at open()
        pg.click("[data-go=board]")
        pg.click("[data-view=data]")
        pg.set_input_files("[data-restore-file]", str(backup))
        pg.click("[data-restore-yes]")
        pg.wait_for_selector("#toast >> text=Restored")
        pg.wait_for_timeout(600)  # the restore's saveMeta({}) settles (unfixed code)
        self.release_idb_gate(pg)
        pg.wait_for_timeout(1000)  # the held write (and any write queued behind it) settles

    def test_not_offered_without_client_id_or_in_demo(self):
        pg = self.device(client=False)
        pg.click("[data-view=data]")
        self.assertEqual(pg.locator("[data-gs-on]").count(), 0)
        demo = self.device(base=self.site.base + "demo/")  # the hosted demo, next to the phone app
        demo.wait_for_selector(".board"); demo.click("[data-view=data]")
        self.assertEqual(demo.locator("[data-gs-on]").count(), 0)  # the demo never asks anyone to sign in
        self.assertEqual(self.errors, [])

    def test_two_devices(self):
        a = self.device()
        self.add(a, "Acme"); self.add(a, "Zeta")
        self.turn_on(a)
        panel = a.inner_text("section:has(h3:text('Sync with Google Drive'))")
        self.assertIn("tester@example.com", panel)
        self.assertEqual(sorted(k for k in self.drive.items() if k.startswith("jobs:")), ["jobs:1", "jobs:2"])

        b = self.device()
        self.turn_on(b)
        self.assertEqual(b.locator("[data-gs-ch]").count(), 0)  # nothing on B yet: no question
        self.assertIn("Acme", self.board(b)); self.assertIn("Zeta", self.board(b))

        # B adds a job: unique id, syncs on its own; A picks it up with Sync now
        self.add(b, "Beta"); b.wait_for_timeout(5500)
        ids = [int(k.split(":")[1]) for k in self.drive.items() if k.startswith("jobs:")]
        self.assertTrue(max(ids) > 10**12, ids)
        self.sync_now(a)
        self.assertIn("Beta", self.board(a))

        # A deletes Acme; B loses it too
        a.click(".card >> text=Acme"); a.click("[data-delete]"); a.click("[data-delete-yes]"); a.wait_for_timeout(5500)
        self.assertIsNone(self.drive.items()["jobs:1"]["v"])
        self.sync_now(b)
        self.assertNotIn("Acme", self.board(b))
        self.assertIn("Zeta", self.board(b))

        # C already has jobs with ids 1 and 2: asked first, Combine renumbers them so nothing is overwritten
        c = self.device()
        self.add(c, "Gamma"); self.add(c, "Eta")
        self.turn_on(c)
        self.assertEqual(c.locator("[data-gs-ch]").count(), 3)
        c.click("[data-gs-ch=combine]"); c.wait_for_timeout(1500)
        board = self.board(c)
        for name in ["Gamma", "Eta", "Zeta", "Beta"]:
            self.assertIn(name, board)
        self.assertNotIn("Acme", board)
        names = sorted(v["v"]["company"] for k, v in self.drive.items().items() if k.startswith("jobs:") and v["v"])
        self.assertEqual(names, ["Beta", "Eta", "Gamma", "Zeta"])
        # Gamma's own history moved with it
        c.click(".card >> text=Gamma"); c.wait_for_selector(".tl")
        self.assertIn("Saved the posting", c.inner_text(".tl"))
        self.assertEqual(self.errors, [])

    def test_combine_renumbers_300_conflicting_events_to_distinct_ids(self):
        # Issue #507: renumber() drew each new id at random from about 1,100 values, so 300 local
        # events whose ids each clashed with a different remote event almost surely shared new ids.
        # Sync items are keyed by table:id, so the second of a pair overwrote the first and the event
        # was lost. The ids now come from a counter, so all 300 survive, each with an id of its own.
        pin = 2000000000000
        remote = {"jobs:1": {"t": pin, "v": self.job_record(1, "Remote Co", pin)}}
        for i in range(1, 301):
            remote["events:%d" % i] = {"t": pin, "v": {"id": i, "job_id": 1, "at": pin, "kind": "note",
                                                          "text": "remote event %d" % i}}
        self.drive.seed(remote)
        b = self.device(pin=pin)
        self.seed_record(b, {
            "app": "jobledger", "version": 1, "resume": "", "contacts": [], "prep": [], "interviews": [],
            "jobs": [self.job_record(1, "Local Co", pin + 1000)],
            "events": [{"id": i, "job_id": 1, "at": pin + 1000, "kind": "note", "text": "local event %d" % i}
                       for i in range(1, 301)],
        })
        self.turn_on(b)
        self.assertEqual(b.locator("[data-gs-ch]").count(), 3)  # this device has data and so does Drive
        b.click("[data-gs-ch=combine]")
        for _ in range(75):  # the Combine uploads the merged set once both copies are applied
            if len([k for k in self.drive.items() if k.startswith("events:")]) == 600:
                break
            b.wait_for_timeout(200)

        events = self.saved_record(b)["events"]
        self.assertEqual(len(events), 600)  # 300 from here and 300 from Drive: none lost
        self.assertEqual(len({e["id"] for e in events}), 600)  # and no two records share an id
        local = [e for e in events if e["text"].startswith("local event ")]
        self.assertEqual(len(local), 300)
        self.assertEqual(len({e["id"] for e in local}), 300)  # the 300 conflicting events kept distinct ids
        self.assertEqual(len([e for e in local if e["id"] > 10**12]), 300)  # the large ids sync hands out
        jobs = {j["company"]: j["id"] for j in self.saved_record(b)["jobs"]}
        self.assertEqual(sorted(jobs), ["Local Co", "Remote Co"])
        self.assertEqual({e["job_id"] for e in local}, {jobs["Local Co"]})  # they moved with their job
        pushed = {v["v"]["text"] for k, v in self.drive.items().items() if k.startswith("events:")}
        self.assertEqual(pushed, {e["text"] for e in events})  # every one of them reached Drive too
        self.assertEqual(self.errors, [])

    def test_combine_moves_child_records_with_a_renumbered_job_and_keeps_identical_records(self):
        # Local job 1 means another job in Drive, so it gets a new id; its contacts, interviews, prep and events
        # must follow it there, and every child with a colliding id is renumbered separately. Job 2 and its event
        # are the same on both sides, so they keep their ids.
        pin = 2000000000000
        shared_job = self.job_record(2, "Shared Co", pin + 5)
        shared_event = {"id": 2, "job_id": 2, "at": pin, "kind": "note", "text": "shared note"}
        remote = {
            "jobs:1": {"t": pin, "v": self.job_record(1, "Remote Co", pin)},
            "jobs:2": {"t": pin, "v": shared_job},
            "events:1": {"t": pin, "v": {"id": 1, "job_id": 1, "at": pin, "kind": "note", "text": "remote note"}},
            "events:2": {"t": pin, "v": shared_event},
            "contacts:1": {"t": pin, "v": {"id": 1, "job_id": 1, "name": "Remote Person", "role": "", "email": "", "last_contacted_on": ""}},
            "interviews:1": {"t": pin, "v": {"id": 1, "job_id": 1, "starts_at": "2030-01-01T10:00", "minutes": 30, "label": "Remote call", "place": ""}},
            "prep:1": {"t": pin, "v": {"id": 1, "job_id": 1, "text": "remote prep", "done": False, "position": 1}},
        }
        self.drive.seed(remote)
        b = self.device(pin=pin)
        self.seed_record(b, {
            "app": "jobledger", "version": 1, "resume": "",
            "jobs": [self.job_record(1, "Local Co", pin + 1000), shared_job],
            "events": [{"id": 1, "job_id": 1, "at": pin + 1000, "kind": "note", "text": "local note"}, shared_event],
            "contacts": [{"id": 1, "job_id": 1, "name": "Local Person", "role": "", "email": "", "last_contacted_on": ""}],
            "interviews": [{"id": 1, "job_id": 1, "starts_at": "2030-02-01T10:00", "minutes": 45, "label": "Local call", "place": ""}],
            "prep": [{"id": 1, "job_id": 1, "text": "local prep", "done": False, "position": 1}],
        })
        self.turn_on(b)
        self.assertEqual(b.locator("[data-gs-ch]").count(), 3)
        b.click("[data-gs-ch=combine]")
        expected = {"jobs": 3, "events": 3, "contacts": 2, "interviews": 2, "prep": 2}  # Drive after the Combine
        for _ in range(75):
            items = self.drive.items()
            if all(len([k for k in items if k.startswith(t + ":")]) == n for t, n in expected.items()):
                break
            b.wait_for_timeout(200)

        data = self.saved_record(b)
        for t in expected:
            ids = [r["id"] for r in data[t]]
            self.assertEqual(len(ids), len(set(ids)), "ids repeat in " + t)  # no id is used twice in any table
        jobs = {j["company"]: j["id"] for j in data["jobs"]}
        self.assertEqual(sorted(jobs), ["Local Co", "Remote Co", "Shared Co"])
        self.assertEqual(jobs["Remote Co"], 1)  # Drive's job 1 keeps id 1
        self.assertEqual(jobs["Shared Co"], 2)  # identical on both sides: keeps its id
        new = jobs["Local Co"]
        self.assertGreater(new, 10**12)  # the local job that conflicted got a fresh id
        self.assertEqual({e["text"]: e["job_id"] for e in data["events"]}, {"remote note": 1, "shared note": 2, "local note": new})
        self.assertEqual([(e["id"], e["text"]) for e in data["events"] if e["text"] == "shared note"], [(2, "shared note")])
        self.assertEqual({c["name"]: c["job_id"] for c in data["contacts"]}, {"Remote Person": 1, "Local Person": new})
        self.assertEqual({i["label"]: i["job_id"] for i in data["interviews"]}, {"Remote call": 1, "Local call": new})
        self.assertEqual({p["text"]: p["job_id"] for p in data["prep"]}, {"remote prep": 1, "local prep": new})
        pushed = self.drive.items()
        self.assertEqual(pushed["jobs:%d" % new]["v"]["company"], "Local Co")  # the renumbered job reached Drive
        self.assertEqual({v["v"]["job_id"] for k, v in pushed.items() if k.startswith("contacts:") and v["v"]["name"] == "Local Person"}, {new})
        self.assertEqual(self.errors, [])

    def test_restore_does_not_clobber_newer_synced_changes(self):
        a = self.device()
        self.add(a, "Acme"); self.add(a, "Zeta")
        self.turn_on(a)
        b = self.device()
        self.turn_on(b)
        bboard = self.board(b)
        self.assertIn("Acme", bboard); self.assertIn("Zeta", bboard)
        # an older backup of A, taken before B's changes
        a.click("[data-view=data]")
        with a.expect_download() as dl:
            a.click("[data-backup]")
        old_backup = Path(dl.value.path())

        # B edits Acme and deletes Zeta, then syncs
        b.click(".card >> text=Acme"); b.click("[data-edit]")
        b.fill("textarea[name=description]", "B's newer posting text")
        b.click("form[data-form=edit] button[type=submit]")
        b.wait_for_selector(".hero h2")
        b.click("[data-go=board]")
        b.click(".card >> text=Zeta"); b.click("[data-delete]"); b.click("[data-delete-yes]")
        b.wait_for_timeout(5500)
        self.assertIn("B's newer posting text", json.dumps(self.drive.items()["jobs:1"]))
        self.assertIsNone(self.drive.items()["jobs:2"]["v"])  # Zeta's deletion reached Drive

        # A restores the older backup with sync on: the confirm must warn about reconciliation
        a.click("[data-view=data]")
        a.set_input_files("[data-restore-file]", str(old_backup))
        confirm = a.inner_text("div.confirm")
        self.assertIn("Sync is on", confirm)
        self.assertIn("newer changes from your other devices win", confirm)
        a.click("[data-restore-yes]")
        a.wait_for_selector("#toast >> text=Restored")
        # the restore schedules no sync and pushes nothing: Drive is untouched
        self.assertIn("B's newer posting text", json.dumps(self.drive.items()["jobs:1"]))
        self.assertIsNone(self.drive.items()["jobs:2"]["v"])

        # A syncs: per-record last-writer-wins — B's newer Acme wins, Zeta stays deleted
        self.sync_now(a)
        self.assertIn("B's newer posting text", json.dumps(self.drive.items()["jobs:1"]))
        self.assertIsNone(self.drive.items()["jobs:2"]["v"])
        board = self.board(a)
        self.assertIn("Acme", board)
        self.assertNotIn("Zeta", board)
        self.assertEqual(self.errors, [])

    def test_restore_rebases_change_times_so_higher_prerestore_local_time_does_not_win(self):
        # Issue #9 (reopened): A's last local edits are NEWER (PIN3) than B's remote
        # edit/deletion (PIN2). Restoring A's older backup (PIN1) must not export the
        # restored records at PIN3: B's newer edit and tombstone must win, while a
        # backup-only record (Solo, absent from Drive) is kept and re-uploaded.
        PIN1, PIN2, PIN3 = 2000000000000, 2000000060000, 2000000120000
        a = self.device(pin=PIN1)
        self.add(a, "Acme"); self.add(a, "Zeta"); self.add(a, "Solo")
        self.turn_on(a)
        a.wait_for_timeout(1500)  # first sync uploads the starting records at PIN1
        items = self.drive.items()
        self.assertEqual(sorted(k for k in items if k.startswith("jobs:")), ["jobs:1", "jobs:2", "jobs:3"])
        for k in ("jobs:1", "jobs:2", "jobs:3"):
            self.assertEqual(items[k]["t"], PIN1, k)

        # a backup of A at PIN1, before B's changes
        a.click("[data-view=data]")
        with a.expect_download() as dl:
            a.click("[data-backup]")
        old_backup = Path(dl.value.path())

        # B's state on Drive at PIN2: Acme edited, Zeta deleted, Solo never reached Drive
        acme_b = dict(self.drive.items()["jobs:1"]["v"]); acme_b["description"] = "B's newer posting text"
        self.set_remote("jobs:1", PIN2, acme_b)
        self.set_remote("jobs:2", PIN2, None)
        self.del_remote("jobs:3")
        self.assertNotIn("jobs:3", self.drive.items())

        # A's clock advances past B: local edits stamp jobs:1 and jobs:2 at PIN3.
        # Do not wait for the auto-sync push; then re-apply B's PIN2 state so Drive
        # deterministically holds it at restore time.
        a.evaluate(f"window.__pin={PIN3}")
        self.edit_description(a, "Acme", "A's later local edit")
        self.edit_description(a, "Zeta", "A's later local edit")
        self.set_remote("jobs:1", PIN2, acme_b)
        self.set_remote("jobs:2", PIN2, None)
        self.del_remote("jobs:3")

        # A restores the old backup: the confirm must still warn about sync reconciliation
        a.click("[data-view=data]")
        a.set_input_files("[data-restore-file]", str(old_backup))
        confirm = a.inner_text("div.confirm")
        self.assertIn("Sync is on", confirm)
        self.assertIn("newer changes from your other devices win", confirm)
        a.click("[data-restore-yes]")
        a.wait_for_selector("#toast >> text=Restored")
        # the restore itself pushes nothing: Drive still holds exactly B's PIN2 state
        items = self.drive.items()
        self.assertEqual(items["jobs:1"]["t"], PIN2)
        self.assertEqual(items["jobs:1"]["v"]["description"], "B's newer posting text")
        self.assertIsNone(items["jobs:2"]["v"])
        self.assertNotIn("jobs:3", items)

        # A syncs: restored records reconcile at t=0, so B wins per record and
        # Zeta stays deleted, while Solo (local-only) is preserved and re-uploaded.
        self.sync_now(a)
        items = self.drive.items()
        self.assertEqual(items["jobs:1"]["v"]["description"], "B's newer posting text")
        self.assertIsNone(items["jobs:2"]["v"])
        self.assertIsNotNone(items["jobs:3"]["v"])
        self.assertEqual(items["jobs:3"]["v"]["company"], "Solo")
        board = self.board(a)
        self.assertIn("Acme", board)
        self.assertNotIn("Zeta", board)
        self.assertIn("Solo", board)
        self.assertEqual(self.errors, [])

    def test_restore_meta_write_wins_over_delayed_prerestore_write(self):
        # Issue #22: a pre-restore saveMeta (high PIN3 timestamps) whose IndexedDB
        # open is delayed until after the restore's saveMeta({}) must not win:
        # persisted mt must end as {} (the PR #21 t=0 rebase), live and after reload.
        PIN1, PIN3 = 2000000000000, 2000000120000
        a = self.device(pin=PIN1)
        self.add(a, "Acme"); self.add(a, "Zeta")
        self.turn_on(a)
        a.click("[data-view=data]")
        with a.expect_download() as dl:
            a.click("[data-backup]")
        backup = Path(dl.value.path())
        a.evaluate(f"window.__pin={PIN3}")
        self.install_idb_gate(a)
        self.gated_edit_then_restore(a, backup)
        self.assertEqual(self.persisted_mt(a), {})
        a.reload(); a.wait_for_selector(".board")  # Tracker.start() reloads mt from the persisted store
        self.assertEqual(self.persisted_mt(a), {})
        self.assertEqual(self.errors, [])

    def test_restore_meta_write_wins_over_delayed_prerestore_write_localstorage_fallback(self):
        # Issue #22, localStorage leg: with IndexedDB failing, saveMeta falls back
        # to localStorage. The same gated saved-then-restored sequence must still
        # end with localStorage 'jobledger.data.mt' == '{}'.
        PIN1, PIN3 = 2000000000000, 2000000120000
        a = self.device(pin=PIN1)
        self.add(a, "Acme")
        a.click("[data-view=data]")
        with a.expect_download() as dl:
            a.click("[data-backup]")
        backup = Path(dl.value.path())
        a.evaluate(f"window.__pin={PIN3}")
        self.install_idb_gate(a)
        self.gated_edit_then_restore(a, backup, mode="fail")
        self.assertEqual(a.evaluate("localStorage.getItem('jobledger.data.mt')"), "{}")
        self.assertEqual(self.errors, [])

    def test_restore_keeps_restored_child_records_distinct_from_remote_ids(self):
        # Issue #43: B restores a backup whose events overlap A's remote ids, then syncs.
        # The restored event must survive even when A's Drive copy has an unrelated event
        # at the same small key (from before unique ids switched on).
        PIN1, PIN2 = 2000000000000, 2000000060000
        a = self.device(pin=PIN1)
        self.add(a, "Acme")
        self.turn_on(a)
        a.wait_for_timeout(1500)
        self.assertEqual(self.drive.items()["events:1"]["v"]["text"], "Saved the posting.")
        a.click("[data-view=data]")
        with a.expect_download() as dl:
            a.click("[data-backup]")
        backup = Path(dl.value.path())

        b = self.device(pin=PIN2)
        self.turn_on(b)
        b.wait_for_timeout(1500)  # B first sync downloads A's data

        # A's remote events:1 becomes a different record (an old note, after ids stopped matching).
        unrelated = dict(self.drive.items()["events:1"]["v"])
        unrelated["text"] = "an unrelated legacy event from A"
        self.set_remote("events:1", PIN1, unrelated)

        # B restores the backup (child records renumber to fresh ids with sync on) and syncs.
        b.click("[data-view=data]")
        b.set_input_files("[data-restore-file]", str(backup))
        b.click("[data-restore-yes]")
        b.wait_for_selector("#toast >> text=Restored")
        self.sync_now(b)

        # The restored event survived: Acme's timeline still shows the original created note.
        b.click("[data-view=board]")
        b.click(".card >> text=Acme")
        self.assertIn("Saved the posting.", b.inner_text(".tl"))
        self.assertEqual(self.errors, [])

    def test_conflicting_edits_resolve_per_record_lww_tie_goes_remote(self):
        PIN1, PIN2 = 2000000000000, 2000000060000
        a = self.device(pin=PIN1)
        self.add(a, "Acme")
        self.turn_on(a)
        a.wait_for_timeout(1500)  # first sync uploads the starting records
        a.click("[data-view=board]")  # turn_on leaves the page on the Data view
        a.evaluate(f"window.__pin={PIN2}")  # time moves on, so the edit below out-ranks the upload
        a.click(".card >> text=Acme"); a.click("[data-edit]")
        a.fill("textarea[name=description]", "local text")
        a.click("form[data-form=edit] button[type=submit]")
        a.wait_for_timeout(5500)  # auto-sync pushes the edit; its change time is PIN2
        rec = self.drive.items()["jobs:1"]
        self.assertEqual(rec["t"], PIN2)
        self.assertEqual(rec["v"]["description"], "local text")

        # The other device synced an OLDER edit to the same record: this device wins,
        # and the merged (local) version is pushed back up to Drive.
        old = dict(rec["v"]); old["description"] = "remote older text"
        self.set_remote("jobs:1", PIN2 - 30000, old)
        self.sync_now(a)
        rec = self.drive.items()["jobs:1"]
        self.assertEqual(rec["t"], PIN2)
        self.assertEqual(rec["v"]["description"], "local text")

        # A tie on the change time: the remote copy wins, and this device applies it locally.
        tie = dict(self.drive.items()["jobs:1"]["v"]); tie["description"] = "remote tie text"
        self.set_remote("jobs:1", PIN2, tie)
        self.sync_now(a)
        a.click("[data-view=board]")  # sync_now leaves the page on the Data view
        a.click(".card >> text=Acme"); a.click("[data-edit]")
        self.assertEqual(a.input_value("textarea[name=description]"), "remote tie text")
        self.assertEqual(self.errors, [])

    def test_failed_apply_save_does_not_stop_later_edits_from_syncing(self):
        # A pulled change whose save rejects once must not leave the sync stuck in its applying
        # state: no jobledger:data on the failed apply, and the next edit still reaches sync.changed().
        a = self.device()
        self.add(a, "Acme")
        self.turn_on(a)
        a.wait_for_timeout(1500)  # first sync uploads the starting records
        a.evaluate("""() => {
          window.__failSave = false; window.__failSaveFired = false; window.__dataEvents = 0; window.__changed = 0;
          const stringify = JSON.stringify;
          JSON.stringify = function (v, ...rest) {  // save() rejects on the one whole-dataset write after arming
            if (window.__failSave && v && Array.isArray(v.jobs)) {
              window.__failSave = false; window.__failSaveFired = true;
              throw new Error('forced save failure for test');
            }
            return stringify.call(this, v, ...rest);
          };
          window.addEventListener('jobledger:data', () => window.__dataEvents++);
          const s = window.__JL_SYNC__, changed = s.changed.bind(s);
          s.changed = () => { window.__changed++; changed(); };
        }""")
        self.set_remote("jobs:9001", 2000000000000, self.job_record(9001, "Remote Co", 2000000000000))
        a.evaluate("window.__failSave = true")
        self.sync_now(a)  # the pull applies the remote job; its save rejects
        self.assertTrue(a.evaluate("window.__failSaveFired"))
        self.assertEqual(a.evaluate("window.__dataEvents"), 0)

        self.edit_description(a, "Acme", "edit after the failed save")
        a.wait_for_timeout(600)
        self.assertGreaterEqual(a.evaluate("window.__changed"), 1)
        self.assertEqual(a.evaluate("window.__dataEvents"), 0)
        self.assertEqual(self.errors, [])

    def test_expired_access_shows_sync_button(self):
        a = self.device(exp=30)  # 30 s minus the 60 s margin: expired at once
        self.turn_on(a)
        self.add(a, "Initech"); a.wait_for_timeout(500)
        chip = a.locator("#gsc")
        self.assertTrue(chip.is_visible())
        before = a.evaluate("window.__gsi")
        chip.click(); a.wait_for_timeout(1200)
        self.assertEqual(a.evaluate("window.__gsi"), before + 1)
        self.assertIn("Initech", [v["v"]["company"] for k, v in self.drive.items().items() if k.startswith("jobs:") and v["v"]])
        self.assertNotIn("tok", a.evaluate("JSON.stringify(localStorage)"))
        self.assertEqual(self.errors, [])

    def sync_panel(self, pg):
        return pg.locator("section.panel").filter(has_text="Sync with Google Drive").inner_text()

    def test_corrupt_remote_file_aborts_sync_and_uploads_nothing(self):
        # A copy in Drive that does not parse must stop the sync with a visible message. Before, the read
        # returned null and the merge uploaded this device's data over the other device's history.
        a = self.device()
        self.add(a, "Acme")
        self.turn_on(a)
        a.wait_for_timeout(1500)  # first sync uploads Acme
        self.drive.corrupt('{"app": "jobledger", "version": 1, "at": 0, "items": {"jobs:1": {"t": 1')
        corrupt = self.drive.raw()
        self.add(a, "Globex")  # a local change that a merge would upload
        self.sync_now(a)
        self.assertIn("could not be read", self.sync_panel(a))
        self.assertEqual(self.drive.raw(), corrupt)
        a.wait_for_timeout(4500)  # the change-triggered sync also stops, not uploads
        self.assertEqual(self.drive.raw(), corrupt)
        self.assertEqual(self.errors, [])

    def test_deleted_remote_file_is_recreated_on_next_sync(self):
        # The file was deleted in Drive: the saved file id is stale. Sync must clear it, find nothing,
        # and create the file again with this device's data instead of failing on every sync.
        a = self.device()
        self.add(a, "Acme")
        self.turn_on(a)
        a.wait_for_timeout(1500)  # first sync uploads Acme
        self.drive.delete_sync_file()
        self.add(a, "Initech")
        self.sync_now(a)
        self.assertNotIn("Sync failed", self.sync_panel(a))
        companies = sorted(v["v"]["company"] for k, v in self.drive.items().items() if k.startswith("jobs:") and v["v"])
        self.assertEqual(companies, ["Acme", "Initech"])
        new_id = [k for k, f in self.drive.files.items() if f["name"] == "jobledger-sync.json"]
        self.assertEqual(len(new_id), 1)
        saved = a.evaluate("JSON.parse(localStorage.getItem('jobledger.gsync')).fileId")
        self.assertEqual(saved, new_id[0])
        self.assertEqual(self.errors, [])

    def test_file_deleted_during_upload_is_recreated(self):
        # The file is there for the read and gone for the write (a 404 on PATCH): the saved id is
        # cleared, the sync runs again from find(), and the data is uploaded to a new file.
        a = self.device()
        self.add(a, "Acme")
        self.turn_on(a)
        a.wait_for_timeout(1500)  # first sync uploads Acme
        self.drive.vanish_on_patch = True
        self.add(a, "Initech")
        self.sync_now(a)
        self.assertNotIn("Sync failed", self.sync_panel(a))
        companies = sorted(v["v"]["company"] for k, v in self.drive.items().items() if k.startswith("jobs:") and v["v"])
        self.assertEqual(companies, ["Acme", "Initech"])
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
