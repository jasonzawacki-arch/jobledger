"""Issue #186: a delete offers Undo, and Undo puts the whole job back.

The rule (service), the HTTP contract, the browser flow (the live region's Undo button, its
six-second floor, keyboard activation, and the expiry leaving nothing behind) and the phone
engine's free-tier count, which has to treat the restored job as the job that was already
tracked. Skipped where Playwright or the built files are missing."""
import json, os, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jobledger.db import Database
from jobledger.service import NotFound, Tracker, ValidationError
from tests.test_api import Server, j

DIST = ROOT / "dist" / "index.html"
PLAY = ROOT / "dist" / "play"
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None


class Service(unittest.TestCase):
    def setUp(self):
        self.db = Database()
        self.t = Tracker(self.db)

    def tearDown(self):
        self.db.close()

    def full_job(self):
        """A job with everything a delete takes with it: history, a person, a checklist, an interview."""
        t = self.t
        job = t.add_job({"company": "Acme", "title": "Analyst", "stage": 1, "source": "Referral"})
        t.move(job["id"], 2)
        t.add_note(job["id"], "Spoke with Dana")
        t.add_contact(job["id"], {"name": "Dana Lee", "email": "dana@example.com"})
        t.add_default_prep(job["id"])
        t.add_interview(job["id"], {"starts_at": "2031-05-06T14:30", "label": "Panel", "place": "Room 4"})
        return job["id"]

    def test_delete_hands_the_job_back_and_undo_restores_it_whole(self):
        t, i = self.t, self.full_job()
        before = t.get_job(i)
        snap = json.loads(json.dumps(t.delete_job(i)))
        self.assertEqual(snap["job"]["id"], i)
        self.assertEqual(len(snap["events"]), len(before["events"]))
        self.assertEqual(len(snap["prep"]), len(before["prep"]))
        with self.assertRaises(NotFound):
            t.get_job(i)
        for table in ("events", "contacts", "prep_items", "interviews"):
            left = self.db.conn.execute(f"SELECT COUNT(*) FROM {table} WHERE job_id = ?", (i,)).fetchone()[0]
            self.assertEqual(left, 0, table)  # the delete took all of it, not just the job row
        back = t.restore_job(snap)
        self.assertEqual((back["id"], back["company"], back["stage"], back["source"]), (i, "Acme", 2, "Referral"))
        self.assertEqual(sorted(e["text"] for e in back["events"]), sorted(e["text"] for e in before["events"]))
        self.assertEqual([(c["name"], c["email"]) for c in back["contacts"]], [("Dana Lee", "dana@example.com")])
        self.assertEqual([p["text"] for p in back["prep"]], [p["text"] for p in before["prep"]])
        self.assertEqual([(v["label"], v["starts_at"]) for v in back["interviews"]], [("Panel", "2031-05-06T14:30")])
        self.assertEqual([x["id"] for x in t.list_jobs()], [i])  # back on the board, under its own id

    def test_a_snapshot_restores_once(self):
        t, i = self.t, self.full_job()
        snap = json.loads(json.dumps(t.delete_job(i)))
        t.restore_job(snap)
        with self.assertRaises(ValidationError):
            t.restore_job(snap)  # the job is back: never a second copy of it
        self.assertEqual([x["id"] for x in t.list_jobs()], [i])

    def test_a_bad_snapshot_restores_nothing(self):
        t, i = self.t, self.full_job()
        snap = json.loads(json.dumps(t.delete_job(i)))
        bad = [None, [], {}, {"job": {}}, {**snap, "events": "nope"},
               {**snap, "job": {**snap["job"], "stage": 9}},
               {**snap, "job": {**snap["job"], "id": 999}},
               {**snap, "contacts": [{**snap["contacts"][0], "name": ""}]}]
        for b in bad:
            with self.assertRaises(ValidationError, msg=repr(b)[:80]):
                t.restore_job(json.loads(json.dumps(b)))
        self.assertEqual(t.list_jobs(), [])
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0)
        self.assertEqual(t.restore_job(snap)["id"], i)  # the good snapshot still restores afterwards


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.s = Server()
    @classmethod
    def tearDownClass(cls): cls.s.stop()

    def test_delete_answers_with_the_job_and_restore_puts_it_back(self):
        c = self.s.call
        st, job = j(c("POST", "/api/jobs", {"company": "Undo Co", "title": "Analyst", "stage": 1}))
        self.assertEqual(st, 201)
        i = job["id"]
        j(c("POST", f"/api/jobs/{i}/notes", {"text": "Spoke with Dana"}))
        j(c("POST", f"/api/jobs/{i}/contacts", {"name": "Dana"}))
        st, snap = j(c("DELETE", f"/api/jobs/{i}"))
        self.assertEqual(st, 200)
        self.assertEqual(snap["job"]["id"], i)
        self.assertEqual(c("GET", f"/api/jobs/{i}")[0], 404)
        st, back = j(c("POST", "/api/jobs/restore", snap))
        self.assertEqual((st, back["id"], back["stage"]), (201, i, 1))
        self.assertEqual([e["text"] for e in back["events"]], ["Spoke with Dana", "Applied."])
        self.assertEqual(back["contacts"][0]["name"], "Dana")
        self.assertEqual(j(c("POST", "/api/jobs/restore", snap))[0], 400)  # once only
        bad = json.loads(json.dumps(snap))
        bad["job"]["id"] = i + 100
        bad["job"]["stage"] = 9
        self.assertEqual(j(c("POST", "/api/jobs/restore", bad))[0], 400)
        self.assertEqual(c("GET", f"/api/jobs/{i + 100}")[0], 404)  # the refused snapshot added nothing


@unittest.skipUnless(sync_playwright and DIST.exists(), "needs playwright and `npm run build`")
class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close(); cls.pw.stop()

    def setUp(self):
        self.s = Server()
        self.errors = []
        self.ctxs = []

    def tearDown(self):
        for ctx in self.ctxs:
            ctx.close()
        self.s.stop()

    def page(self):
        ctx = self.browser.new_context(viewport={"width": 1280, "height": 900})
        self.ctxs.append(ctx)
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.s.base + "/")
        pg.wait_for_selector(".board")
        return pg

    def add(self, pg, company, title):
        pg.click("[data-add]")
        pg.fill("input[name=company]", company); pg.fill("input[name=title]", title)
        pg.select_option("select[name=stage]", label="Applied")
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        pg.click("[data-go=board]")

    def listed(self, company):
        _, raw = self.s.call("GET", "/api/jobs?closed=1")
        return next(x for x in json.loads(raw) if x["company"] == company)

    def test_delete_offers_undo_that_restores_the_whole_job(self):
        # Issue #186: a confirmed delete used to be final. The toast now offers Undo; the button
        # sits in the live region and takes focus (so a keyboard user can press it and a screen
        # reader reads the offer), it is still there six seconds later, and activating it puts the
        # job back under its own id with its events, people, checklist and interviews.
        pg = self.page()
        self.add(pg, "Undo Co", "Analyst")
        pg.click(".card >> text=Undo Co")
        pg.fill("textarea[name=text]", "Spoke with Dana")
        pg.click("[data-note-form] button"); pg.wait_for_selector(".tl >> text=Spoke with Dana")
        pg.fill("[data-contact-form] input[name=name]", "Dana Lee")
        pg.click("[data-contact-form] button"); pg.wait_for_selector("text=Dana Lee")
        pg.fill("[data-interview-form] input[name=starts_at]", "2031-05-06T14:30")
        pg.fill("[data-interview-form] input[name=label]", "Panel")
        pg.click("[data-interview-form] button[type=submit]"); pg.wait_for_selector("text=Panel")
        pg.click("[data-prep-defaults]"); pg.wait_for_selector("[data-prep]")
        job = self.listed("Undo Co")
        pg.click("[data-delete]"); pg.click("[data-delete-yes]")
        pg.wait_for_selector(".board")
        self.assertEqual(pg.locator(".card").count(), 0)
        pg.wait_for_function("document.querySelector('#toast .undo') !== null")
        self.assertEqual(pg.get_attribute("#toast", "role"), "status")  # announced by the live region
        self.assertEqual(pg.get_attribute("#toast", "aria-live"), "polite")
        self.assertTrue(pg.evaluate("document.activeElement.matches('#toast .undo')"),
                        "the Undo button must hold focus so the keyboard reaches it")
        pg.wait_for_timeout(6000)
        self.assertTrue(pg.locator("#toast .undo").is_visible(), "Undo must stay offered for six seconds")
        pg.keyboard.press("Enter")  # keyboard activation, not a click
        pg.wait_for_selector(".hero h2")
        got = json.loads(self.s.call("GET", f"/api/jobs/{job['id']}")[1])
        self.assertEqual((got["id"], got["company"], got["stage"]), (job["id"], "Undo Co", job["stage"]))
        self.assertIn("Spoke with Dana", [e["text"] for e in got["events"]])
        self.assertEqual(got["contacts"][0]["name"], "Dana Lee")
        self.assertEqual(got["interviews"][0]["starts_at"], "2031-05-06T14:30")
        self.assertEqual(len(got["prep"]), 6)
        self.assertEqual(self.errors, [])

    def test_delete_undo_offer_expires_leaving_nothing_restorable(self):
        # The other half of the acceptance: once the toast goes, there is no Undo and the deleted
        # job is nowhere restorable — not on the board, not in a backup, not in the stored history.
        pg = self.page()
        self.add(pg, "Gone Co", "Analyst")
        pg.click(".card >> text=Gone Co"); pg.wait_for_selector("[data-delete]")
        job = self.listed("Gone Co")
        pg.click("[data-delete]"); pg.click("[data-delete-yes]")
        pg.wait_for_selector("#toast .undo")
        pg.wait_for_function("!document.getElementById('toast').classList.contains('on')", timeout=15000)
        self.assertEqual(pg.locator("#toast .undo").count(), 0, "the expired offer must not stay clickable")
        self.assertEqual(self.s.call("GET", f"/api/jobs/{job['id']}")[0], 404)
        backup = json.loads(self.s.call("GET", "/api/backup")[1])
        self.assertNotIn(job["id"], [x["id"] for x in backup["jobs"]])
        self.assertEqual([e for e in backup["events"] if e["job_id"] == job["id"]], [],
                         "the removed job's history leaked into saved data")
        self.assertEqual((self.errors, []), ([],))


@unittest.skipUnless(sync_playwright and (PLAY / "index.html").exists(), "needs playwright and `npm run build`")
class PlayUndo(unittest.TestCase):
    """The phone engine's delete/undo, and the free tier counting the restored job once."""

    @classmethod
    def setUpClass(cls):
        from tests.test_play import Static
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
        cls.site = Static(PLAY)

    @classmethod
    def tearDownClass(cls):
        cls.site.stop(); cls.browser.close(); cls.pw.stop()

    def setUp(self):
        self.errors = []
        self.ctx = self.browser.new_context(viewport={"width": 390, "height": 844})

    def tearDown(self):
        self.ctx.close()

    def open(self):
        pg = self.ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.site.base)
        pg.wait_for_selector(".board")
        return pg

    def test_delete_then_undo_counts_the_restored_job_once(self):
        from tests.test_play import add_jobs, job_count, wait_saved
        pg = self.open()
        res = add_jobs(pg, 20)
        target = res[0]["job"]["id"]
        snap = pg.evaluate("id => fetch('/api/jobs/' + id, {method: 'DELETE'}).then(r => r.json())", target)
        self.assertEqual(snap["job"]["id"], target)
        self.assertEqual(job_count(pg), 19)
        back = pg.evaluate("""snap => fetch('/api/jobs/restore', {method: 'POST',
          headers: {'Content-Type': 'application/json'}, body: JSON.stringify(snap)})
          .then(r => r.json().then(b => ({status: r.status, job: b}))) """, snap)
        self.assertEqual(back["status"], 201)
        self.assertEqual(back["job"]["id"], target)
        self.assertEqual([e["kind"] for e in back["job"]["events"]], ["created"])  # its history came back too
        self.assertEqual(job_count(pg), 20)
        # counted once: the tier is exactly full again, so the next add is still refused
        denied = pg.evaluate("""fetch('/api/jobs', {method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({company: 'Over the cap', title: 'Role'})})
          .then(r => r.json().then(b => ({status: r.status, error: b.error}))) """)
        self.assertEqual(denied["status"], 400)
        self.assertIn("free tier", denied["error"].lower())
        # and the same snapshot cannot come back twice
        again = pg.evaluate("""snap => fetch('/api/jobs/restore', {method: 'POST',
          headers: {'Content-Type': 'application/json'}, body: JSON.stringify(snap)}).then(r => r.status) """, snap)
        self.assertEqual(again, 400)
        wait_saved(pg, 20)
        pg.reload(); pg.wait_for_selector(".board")
        self.assertEqual(job_count(pg), 20)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
