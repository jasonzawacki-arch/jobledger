"""Phone CSV round trips and spreadsheet import parity with the Python service."""
import csv, io, json, os, shutil, subprocess, sys, unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # support running this test file directly
from jobledger.db import Database  # noqa: E402
from jobledger.service import Tracker, ValidationError  # noqa: E402

NODE = shutil.which("node")
T0 = 1_800_000_000  # the fixed clock tests/test_service.py starts from


def job(**over):
    """One job row in backup shape, as the phone engine keeps it."""
    row = {"id": 1, "company": "Acme, Inc.", "title": "Analyst", "location": "", "pay": "", "url": "", "posted_on": "",
           "description": "", "source": "", "applied_on": "", "stage": 1, "max_stage": 1, "closed_reason": None, "follow_up_on": None,
           "stage_changed_at": T0, "created_at": T0, "updated_at": T0}
    row.update(over)
    return row


def data(*jobs):
    """A whole data set in backup shape, holding the given jobs."""
    return {"app": "jobledger", "version": 1, "jobs": list(jobs), "events": [], "contacts": [], "prep": [], "interviews": [], "resume": ""}


@unittest.skipUnless(NODE, "needs node")
class CsvRoundTrip(unittest.TestCase):
    def run_engine(self, *calls):
        """Runs [{"method", "data", "args"}] through a fresh phone engine each: what it returned, and the data after."""
        out = subprocess.run([NODE, str(ROOT / "tools" / "engine_eval.mjs")], input=json.dumps(list(calls)),
                             capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)

    def import_csv(self, text):
        return self.run_engine({"method": "importCsv", "data": data(), "args": [text]})[0]

    def assert_imports_on_both(self, text, *new_jobs):
        db = Database()
        self.addCleanup(db.close)
        previous = Tracker(db, lambda: T0 - 86400)
        previous.add_job({"company": "Already tracked", "title": "Editor"})
        saved = previous.backup()
        expected = saved["jobs"] + list(new_jobs)

        with self.subTest(engine="TypeScript"):
            phone = self.run_engine({"method": "importCsv", "data": saved, "args": [text]})[0]
            self.assertNotIn("error", phone)
            self.assertEqual(phone["result"]["imported"], len(new_jobs))
            self.assertEqual(phone["data"]["jobs"], expected)
        with self.subTest(engine="Python"):
            server = Tracker(db, lambda: T0)
            self.assertEqual(server.import_csv(text)["imported"], len(new_jobs))
            self.assertEqual(server.backup()["jobs"], expected)

    def test_job_title_employer_link_import_the_same_jobs(self):
        self.assert_imports_on_both(
            'Job Title, Employer, Link\r\n'
            'Data Analyst,"Northwind, Inc.",https://example.org/jobs/42\r\n'
            'Designer,Contoso,https://example.org/jobs/19\r\n',
            job(id=2, company="Northwind, Inc.", title="Data Analyst", url="https://example.org/jobs/42", stage=0, max_stage=0),
            job(id=3, company="Contoso", title="Designer", url="https://example.org/jobs/19", stage=0, max_stage=0),
        )

    def test_application_date_headers_keep_the_date_on_both_engines(self):
        for header in ("Date Applied", "Applied-Date", "Application Date", "applied_on"):
            with self.subTest(header=header):
                self.assert_imports_on_both(
                    f"Job Title,Employer,Link,{header},Status,Posted On\r\n"
                    "Designer,Northwind,https://example.org/7,2026-10-24,active,2026-10-19\r\n",
                    job(id=2, company="Northwind", title="Designer", url="https://example.org/7",
                        applied_on="2026-10-24", posted_on="2026-10-19", stage=0, max_stage=0),
                )

    def test_application_date_is_independent_of_the_phone_time_zone(self):
        # Samoa skipped this day locally. A date from another country's sheet is still valid.
        with patch.dict(os.environ, TZ="Pacific/Apia"):
            self.assert_imports_on_both(
                "Employer,Job Title,Date Applied\nNorthwind,Designer,2011-12-30\n",
                job(id=2, company="Northwind", title="Designer", applied_on="2011-12-30", stage=0, max_stage=0),
            )

    def test_imported_application_date_survives_backup_restore_and_csv_export(self):
        older = data(job(company="Already tracked"))
        del older["jobs"][0]["applied_on"]  # phone data from before this column
        text = "Employer,Job Title,Date Applied\nNorthwind,Designer,2026-10-24\n"
        phone = self.run_engine({"method": "importCsv", "data": older, "args": [text]})[0]
        self.assertNotIn("error", phone)
        with Database() as db:
            server = Tracker(db, lambda: T0)
            server.restore(phone["data"])
            restored = self.run_engine({"method": "restore", "data": older, "args": [server.backup()]})[0]
            self.assertNotIn("error", restored)
            exported = self.run_engine({"method": "exportCsv", "data": restored["data"]})[0]
            for engine, sheet in (("Python", server.export_csv()), ("TypeScript", exported["result"])):
                with self.subTest(engine=engine):
                    dates = {r["company"]: r.get("applied_on") for r in csv.DictReader(io.StringIO(sheet))}
                    self.assertEqual(dates, {"Already tracked": "", "Northwind": "2026-10-24"})

    def test_invalid_application_date_rejects_the_whole_file(self):
        text = "Employer,Job Title,Date Applied\nGood,Designer,2026-10-24\nBad,Analyst,2026-02-30\n"
        error = "Row 3: Date Applied must be a date like 2026-10-24"
        with Database() as db:
            server = Tracker(db, lambda: T0)
            server.add_job({"company": "Already tracked", "title": "Editor"})
            saved = server.backup()
            with self.subTest(engine="TypeScript"):
                phone = self.run_engine({"method": "importCsv", "data": saved, "args": [text]})[0]
                self.assertEqual(phone.get("error"), error)
                self.assertEqual(phone["data"], saved)
            with self.subTest(engine="Python"):
                with self.assertRaises(ValidationError) as raised:
                    server.import_csv(text)
                self.assertEqual(str(raised.exception), error)
                self.assertEqual(server.backup(), saved)

    def test_spreadsheet_aliases_accept_case_spaces_and_dashes(self):
        for headers in (
            " Organization ,POSITION, Job-URL ,City,Salary,Found Via,Follow-Up",
            "Organisation,Role,Posting URL,City,Compensation,Where-Found,Next Step Date",
            "Employer,Job Title,Job-Link,Location,Pay,Source,Follow Up On",
        ):
            with self.subTest(headers=headers):
                self.assert_imports_on_both(
                    headers + ",Stage,Status\r\n"
                    "Northwind,Designer,https://example.org/7,Albany,$70k,Referral,2027-01-20,Screen,withdrawn\r\n",
                    job(id=2, company="Northwind", title="Designer", url="https://example.org/7",
                        location="Albany", pay="$70k", source="Referral", follow_up_on="2027-01-20",
                        stage=2, max_stage=2, closed_reason="withdrawn"),
                )

    def test_exact_header_wins_in_either_order_even_when_its_cell_is_blank(self):
        for text in (
            "Company,Employer,Role,Title,URL,Job Link,Next-Step-Date,Follow Up On,Date Applied,applied_on\n"
            "Northwind,Other Co,Other Role,Designer,,invalid link,invalid date,2027-01-20,2026-10-24,\n",
            "Employer,Company,Title,Role,Job Link,URL,Follow Up On,Next-Step-Date,applied_on,Date Applied\n"
            "Other Co,Northwind,Designer,Other Role,invalid link,,2027-01-20,invalid date,,2026-10-24\n",
        ):
            with self.subTest(headers=text.splitlines()[0]):
                self.assert_imports_on_both(
                    text, job(id=2, company="Northwind", title="Designer", follow_up_on="2027-01-20", stage=0, max_stage=0),
                )

    def test_description_round_trips_commas_quotes_and_line_breaks(self):
        desc = 'Requirements:\n- "Strong" SQL, Python\r\n- Ship, then measure\n\nAsk about the "on-call" week'
        got = self.run_engine({"method": "exportCsv", "data": data(job(description=desc, source="Referral"))})[0]
        header = got["result"].split("\r\n", 1)[0].split(",")
        self.assertEqual(header[:8], ["company", "title", "location", "pay", "url", "posted_on", "source", "description"])
        # CSV-quoted, so the posting's commas, quotes and line breaks stay inside one cell
        self.assertIn('"Requirements:\n- ""Strong"" SQL, Python\r\n- Ship, then measure\n\nAsk about the ""on-call"" week"', got["result"])
        back = self.import_csv(got["result"])
        self.assertNotIn("error", back)
        self.assertEqual(back["result"], {"imported": 1, "skipped": 0})
        row = back["data"]["jobs"][0]
        self.assertEqual((row["description"], row["company"], row["source"]), (desc, "Acme, Inc.", "Referral"))

    def test_a_single_line_description_is_one_cell_of_the_row(self):
        got = self.run_engine({"method": "exportCsv", "data": data(job(description='Said "hi", then left'))})[0]
        rows = list(csv.reader(io.StringIO(got["result"])))
        self.assertEqual((len(rows), len(rows[1])), (2, len(rows[0])))
        self.assertEqual(rows[1][rows[0].index("description")], 'Said "hi", then left')

    def test_formula_guard_covers_the_description_and_is_undone_on_import(self):
        desc = '=HYPERLINK("http://x","click")'
        got = self.run_engine({"method": "exportCsv", "data": data(job(description=desc))})[0]
        self.assertIn('"\'=HYPERLINK(""http://x"",""click"")"', got["result"])
        self.assertEqual(self.import_csv(got["result"])["data"]["jobs"][0]["description"], desc)

    def test_formula_guard_covers_tab_and_carriage_return(self):
        # Issue #209: a cell that starts with a tab or a carriage return also runs as a formula in a
        # spreadsheet (OWASP's CSV injection list), the same as = + - @. Export prefixes one quote;
        # import takes off only that quote, so a company named 'Tis Hiring keeps its apostrophe.
        got = self.run_engine({"method": "exportCsv", "data": data(job(description="\t=SUM(A1:A9)", company="\rGlobex"))})[0]
        rows = list(csv.reader(io.StringIO(got["result"])))
        self.assertEqual(rows[1][rows[0].index("description")], "'\t=SUM(A1:A9)")
        self.assertEqual(rows[1][rows[0].index("company")], "'\rGlobex")
        back = self.import_csv(got["result"])
        self.assertNotIn("error", back)
        self.assertEqual(back["result"], {"imported": 1, "skipped": 0})
        row = back["data"]["jobs"][0]
        # the guard's quote comes off on import; the field's own trim then drops the leading control
        self.assertEqual((row["description"], row["company"]), ("=SUM(A1:A9)", "Globex"))
        # only the guard's own quote comes off: a real apostrophe stays
        plain = self.import_csv("company,title\r\n'Tis Hiring,Analyst\r\n")["data"]["jobs"][0]
        self.assertEqual(plain["company"], "'Tis Hiring")

    def test_an_older_export_without_the_description_column_still_imports(self):
        old = ("company,title,location,pay,url,posted_on,source,stage,furthest_stage,status,follow_up_on,days_in_stage,created_utc\r\n"
               "Globex,PM,,,,,Referral,Applied,Applied,active,,0,2027-01-15 08:00\r\n")
        back = self.import_csv(old)
        self.assertNotIn("error", back)
        self.assertEqual(back["result"], {"imported": 1, "skipped": 0})
        self.assertEqual(back["data"]["jobs"][0]["description"], "")

    def test_a_description_over_the_limit_is_named_and_nothing_imports(self):
        back = self.import_csv("company,title,description\r\nAcme,Analyst," + "x" * 60001 + "\r\n")
        self.assertEqual(back["error"], "Row 2: Description is too long (limit 60000 characters)")
        self.assertEqual(back["data"]["jobs"], [])


    def test_created_utc_sets_the_job_age_and_blank_means_now(self):
        # Issue #247: a valid cell sets created_at, stage_changed_at and the created event's time
        t = T0 - 30 * 86400 - 3600  # 2026-12-16 07:00 UTC
        back = self.import_csv("company,title,stage,created_utc\r\nAcme,Analyst,Applied,2026-12-16 07:00\r\n"
                               "Globex,PM,Applied,\r\n")
        self.assertNotIn("error", back)
        acme, globex = back["data"]["jobs"]
        self.assertEqual((acme["created_at"], acme["stage_changed_at"]), (t, t))
        self.assertEqual([(e["kind"], e["at"]) for e in back["data"]["events"] if e["job_id"] == acme["id"]], [("created", t)])
        # a blank cell (and a file without the column, above) makes the job new as of the import
        self.assertEqual((globex["created_at"], globex["stage_changed_at"]), (T0, T0))
        self.assertEqual([e["at"] for e in back["data"]["events"] if e["job_id"] == globex["id"]], [T0])

    def test_export_then_import_keeps_idle_days(self):
        old = T0 - 30 * 86400
        got = self.run_engine({"method": "exportCsv", "data": data(job(stage=2, max_stage=2, created_at=old, stage_changed_at=old))})[0]
        self.assertIn("2026-12-16 08:00", got["result"])
        back = self.import_csv(got["result"])
        self.assertNotIn("error", back)
        # every event the import writes (created, then the move to Screen) takes the file's time
        self.assertEqual({e["at"] for e in back["data"]["events"]}, {old})
        view = self.run_engine({"method": "listJobs", "data": back["data"], "args": [True]})[0]["result"][0]
        self.assertEqual((view["idle_days"], view["days_in_stage"], view["stage_name"]), (30, 30, "Screen"))

    def test_a_malformed_created_utc_is_named_and_nothing_imports(self):
        for cell in ("yesterday", "2026-13-01 08:00", "2026-02-30 08:00", "2026-12-16T08:00", "2026-12-16 25:00", "2026-12-16"):
            back = self.import_csv(f"company,title,created_utc\r\nAcme,Analyst,{cell}\r\n")
            self.assertEqual(back.get("error"), "Row 2: Created (UTC) must be a date and time like 2026-01-31 14:05", cell)
            self.assertEqual(back["data"]["jobs"], [])

    def test_a_created_utc_after_now_is_held_to_now(self):
        back = self.import_csv("company,title,created_utc\r\nAcme,Analyst,2027-02-01 08:00\r\n")
        self.assertEqual(back["data"]["jobs"][0]["created_at"], T0)

if __name__ == "__main__":
    unittest.main()
