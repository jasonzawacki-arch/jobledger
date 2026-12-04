"""Phone-app tests for skipping CSV rows that are already in the list (Issue #170), and for the
semicolon and tab files Excel, Sheets and Numbers save (Issue #579).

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

    def wait_for_jobs(self, pg, want):
        """Waits until the stored phone record holds `want` jobs, so a save still in flight is never read half done."""
        for _ in range(50):
            jobs = self.jobs(pg)
            if len(jobs) == want:
                return
            pg.wait_for_timeout(100)
        self.fail(f"the phone record holds {len(jobs)} jobs, not {want}")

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


    def test_created_utc_keeps_the_age_of_an_imported_job(self):
        # Issue #247: the phone import reads the created_utc column exportCsv writes, so a job applied
        # to 30 days ago is not new again after a round trip to a new phone
        pg = self.open()
        now = pg.evaluate("Math.floor(Date.now() / 1000)")
        old = now - now % 60 - 30 * 86400
        stamp = pg.evaluate(f"new Date({old} * 1000).toISOString().slice(0, 16).replace('T', ' ')")
        self.import_file(pg, f"company,title,stage,created_utc\nAcme,Data Analyst,Applied,{stamp}\nGlobex,PM,Applied,\n")
        pg.wait_for_selector("#toast >> text=Imported 2 jobs")
        acme, globex = self.jobs(pg)
        self.assertEqual((acme["created_at"], acme["stage_changed_at"]), (old, old))
        self.assertGreaterEqual(globex["created_at"], now)  # blank: new as of the import
        # a malformed cell refuses the file, naming the row and the column
        self.import_file(pg, "company,title,created_utc\nInitech,QA Engineer,last week\n")
        pg.wait_for_selector("[data-import-error]")
        self.assertIn("Row 2: Created (UTC) must be a date and time like 2026-01-31 14:05", pg.inner_text("[data-import-error]"))
        self.assertEqual(self.companies(pg), ["Acme", "Globex"])
        self.assertEqual((self.errors, self.api_calls), ([], []))

    def test_semicolon_and_tab_files_import_like_a_comma_file(self):
        # Issue #579: Excel in most of Europe saves "CSV" with semicolons and Sheets and Numbers give
        # tab-delimited text. The header row picks the delimiter, so each file brings in its two jobs
        # with the same stage and status the comma file's get.
        pg = self.open()
        for n, delim in enumerate((",", ";", "\t")):
            self.import_file(pg, f"company{delim}title{delim}stage{delim}status\n"
                                 f"Company {n}{delim}Data Analyst{delim}Screen{delim}active\n"
                                 f"Other {n}{delim}Product Manager{delim}Applied{delim}rejected\n")
            self.wait_for_jobs(pg, 2 * (n + 1))
        jobs = {j["company"]: j for j in self.jobs(pg)}
        self.assertEqual(sorted(jobs), sorted(f"{name} {n}" for n in range(3) for name in ("Company", "Other")))
        for n in range(3):
            self.assertEqual((jobs[f"Company {n}"]["stage"], jobs[f"Company {n}"]["closed_reason"]), (2, None))
            self.assertEqual((jobs[f"Other {n}"]["stage"], jobs[f"Other {n}"]["closed_reason"]), (1, "rejected"))
        self.assertEqual((self.errors, self.api_calls), ([], []))

if __name__ == "__main__":
    unittest.main()
