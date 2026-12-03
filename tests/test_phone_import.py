"""Phone-app tests for skipping CSV rows that are already in the list (Issue #170) and refusing a
backup whose times are out of range (Issue #214).

The phone engine refuses to add a row whose company, title and url match a job already there, so
importing the same file twice adds nothing and the toast says how many rows it skipped. The
free-tier gate counts only the rows that will be added, so a re-import is never refused for a full
list. Skipped when Playwright or the built app is missing.
"""
import os, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
APP = ROOT / "dist" / "app"
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

from tests.test_phone import Static


@unittest.skipUnless(sync_playwright and (APP / "index.html").exists(), "needs playwright and `npm run build`")
class ImportSkip(unittest.TestCase):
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
        self.api_calls = []
        self.ctx = self.browser.new_context(viewport={"width": 390, "height": 844})
        # the phone app must never call a JobLedger server
        self.ctx.route("**/api/**", lambda route: (self.api_calls.append(route.request.url), route.abort()))

    def tearDown(self):
        self.ctx.close()

    def open(self):
        pg = self.ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.site.base)
        pg.wait_for_selector(".board")
        pg.click("[data-view=data]")
        return pg

    @staticmethod
    def file(text):
        """A fresh path each time: a file input whose value has not changed does not fire change again."""
        f = Path(tempfile.mkdtemp()) / "jobs.csv"
        f.write_text(text)
        return f

    def import_file(self, pg, text):
        pg.set_input_files("[data-import-file]", str(self.file(text)))

    def jobs(self, pg):
        """The saved phone record's jobs, so a skipped row is proven absent from what was stored."""
        pg.wait_for_timeout(300)  # let the save finish
        return pg.evaluate("""() => new Promise((resolve, reject) => {
            const req = indexedDB.open('jobledger', 1);
            req.onupgradeneeded = () => req.result.createObjectStore('state');
            req.onsuccess = () => {
                const get = req.result.transaction('state', 'readonly').objectStore('state').get('data');
                get.onsuccess = () => resolve(get.result ? get.result.jobs : []);
                get.onerror = () => reject(get.error);
            };
            req.onerror = () => reject(req.error);
        })""")

    def companies(self, pg):
        return [j["company"] for j in self.jobs(pg)]

    def test_second_import_of_the_same_file_adds_nothing(self):
        pg = self.open()
        text = ("company,title,url\n"
                "Acme,Data Analyst,https://acme.example/jobs/1\n"
                "Globex,  Product Manager ,\n")
        self.import_file(pg, text)
        pg.wait_for_selector("#toast >> text=Imported 2 jobs")
        self.assertEqual(self.companies(pg), ["Acme", "Globex"])
        # the same file again: every row is already there, so nothing doubles
        self.import_file(pg, text)
        pg.wait_for_selector("#toast >> text=Imported 0 jobs, skipped 2 already in your list")
        self.assertEqual(self.companies(pg), ["Acme", "Globex"])
        # company, title and url match trimmed and case-insensitive; the genuinely new row is added
        self.import_file(pg, "company,title,url\n"
                             "  ACME ,data analyst,HTTPS://Acme.Example/jobs/1\n"
                             "Initech,QA Engineer,\n")
        pg.wait_for_selector("#toast >> text=Imported 1 job, skipped 1 already in your list")
        self.assertEqual(self.companies(pg), ["Acme", "Globex", "Initech"])
        # a bad row still refuses the whole file: the duplicate in row 2 does not double, and
        # nothing from this file lands — the all-or-nothing import the skip had to keep
        self.import_file(pg, "company,title,url\n"
                             "ACME,Data Analyst,https://acme.example/jobs/1\n"
                             "Hooli,PM,javascript:x\n")
        pg.wait_for_selector("[data-import-error]")
        self.assertIn("Row 3: URL must start with http:// or https://", pg.inner_text("[data-import-error]"))
        self.assertEqual(self.companies(pg), ["Acme", "Globex", "Initech"])
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_free_tier_gate_counts_only_rows_that_will_be_added(self):
        pg = self.open()
        # The free tier caps the Play build at 20 applications, closed jobs counted. The phone app is
        # never gated, so this page turns the Play mode on — the one thing addJob and the import gate
        # read — to exercise the cap here.
        pg.evaluate("window.__JL_MODE__ = 'play'")
        rows = "".join(f"Company {i},Role {i},\n" for i in range(20))
        text = "company,title,url\n" + rows
        self.import_file(pg, text)
        pg.wait_for_selector("#toast >> text=Imported 20 jobs")
        self.assertEqual(len(self.jobs(pg)), 20)
        # a full list still takes its own file back: every row is skipped, so the gate is never asked
        # to make room for rows that will not be added
        self.import_file(pg, text)
        pg.wait_for_selector("#toast >> text=Imported 0 jobs, skipped 20 already in your list")
        self.assertEqual(len(self.jobs(pg)), 20)
        # a row that really is new is still refused when the list is full, and nothing is added
        self.import_file(pg, "company,title\nNew Co,New Role\n")
        pg.wait_for_selector("[data-import-error]")
        self.assertIn("you only have room for 0 more", pg.inner_text("[data-import-error]"))
        self.assertEqual(len(self.jobs(pg)), 20)
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_restore_refuses_out_of_range_times_and_keeps_data(self):
        # Issue #214: the phone engine's restore used to accept any number for a job's timestamps or
        # an event's `at`, so a hand-edited backup carrying null, a negative or a year-3000 value fed
        # view() and rendered as 'Invalid Date' or negative days. The two twins (here and
        # jobledger/service.py) now refuse a time outside [0, 4102444800] (2100-01-01), name the
        # field, and keep the phone's own data untouched. The boundary number itself is accepted.
        pg = self.open()
        res = pg.evaluate("""async () => {
            const call = async (method, path, body) => {
                const r = await fetch(path, {method, body: body === undefined ? undefined : JSON.stringify(body)});
                const text = await r.text();
                return {status: r.status, body: text ? JSON.parse(text) : null};
            };
            await call('POST', '/api/jobs', {company: 'Keep', title: 'Me', stage: 1});
            const good = JSON.parse(await (await fetch('/api/backup')).text());
            const withJob = (patch) => ({...good, jobs: [{...good.jobs[0], ...patch}]});
            const withEvent = (patch) => ({...good, events: [{...good.events[0], ...patch}]});
            const before = (await call('GET', '/api/jobs?closed=1')).body;
            const atYear3000 = 32503680000;  // 3000-01-01T00:00:00Z
            const cases = [
                ['stage_changed_at', withJob({stage_changed_at: null})],
                ['created_at', withJob({created_at: -1})],
                ['updated_at', withJob({updated_at: atYear3000})],
                ['at', withEvent({at: -0.5})],
                ['at', withEvent({at: atYear3000})],
            ];
            const refused = [];
            for (const [field, bad] of cases) {
                const r = await call('POST', '/api/restore', bad);
                const after = (await call('GET', '/api/jobs?closed=1')).body;
                refused.push({field, status: r.status, error: r.body && r.body.error, unchanged: JSON.stringify(after) === JSON.stringify(before)});
            }
            const boundary = {...good, jobs: [{...good.jobs[0], stage_changed_at: 0, created_at: 4102444800, updated_at: 4102444800}],
                              events: [{...good.events[0], at: 4102444800}]};
            const ok = await call('POST', '/api/restore', boundary);
            const after = (await call('GET', '/api/jobs?closed=1')).body;
            return {refused, okStatus: ok.status, okCreatedAt: after && after[0] && after[0].created_at};
        }""")
        for r in res["refused"]:
            self.assertEqual(r["status"], 400, r)
            self.assertEqual(r["error"], f"{r['field']} in the backup must be a whole or fractional number of seconds from 0 to 4102444800", r)
            self.assertTrue(r["unchanged"], r)
        self.assertEqual(res["okStatus"], 200)
        self.assertEqual(res["okCreatedAt"], 4102444800)
        self.assertEqual((self.errors, self.api_calls), ([], []))


if __name__ == "__main__":
    unittest.main()
