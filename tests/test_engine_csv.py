"""The phone engine's CSV export and import (src/engine/local.ts) keep a job's posting text (Issue #169),
and both engines read the same files whatever the delimiter (Issue #579). Runs the TypeScript in Node,
like tests/test_matcher_parity.py. Skipped when Node is not installed."""
import csv, io, json, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so the Python service's import runs beside the phone one
from jobledger.db import Database  # noqa: E402
from jobledger.service import Tracker, ValidationError  # noqa: E402

NODE = shutil.which("node")
T0 = 1_800_000_000  # the fixed clock tests/test_service.py starts from
JOB_FIELDS = ("company", "title", "stage", "closed_reason", "description")


def job(**over):
    """One job row in backup shape, as the phone engine keeps it."""
    row = {"id": 1, "company": "Acme, Inc.", "title": "Analyst", "location": "", "pay": "", "url": "", "posted_on": "",
           "description": "", "source": "", "stage": 1, "max_stage": 1, "closed_reason": None, "follow_up_on": None,
           "stage_changed_at": T0, "created_at": T0, "updated_at": T0}
    row.update(over)
    return row


def data(*jobs):
    """A whole data set in backup shape, holding the given jobs."""
    return {"app": "jobledger", "version": 1, "jobs": list(jobs), "events": [], "contacts": [], "prep": [], "interviews": [], "resume": ""}


def run_engine(*calls):
    """Runs [{"method", "data", "args"}] through a fresh phone engine each: what it returned, and the data after."""
    out = subprocess.run([NODE, str(ROOT / "tools" / "engine_eval.mjs")], input=json.dumps(list(calls)),
                         capture_output=True, text=True, timeout=120, cwd=ROOT)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def compared_jobs(rows):
    """The fields the two engines are compared on, in a stable order, from either engine's job rows."""
    return [{f: j[f] for f in JOB_FIELDS} for j in sorted(rows, key=lambda j: (j["company"], j["title"]))]


def phone_import(text):
    """One file through the phone engine's import: its reply or error, and the jobs it left."""
    back = run_engine({"method": "importCsv", "data": data(), "args": [text]})[0]
    back["jobs"] = compared_jobs(back["data"]["jobs"])
    return back


def python_import(text):
    """The same file through the Python service's import, in the same shape phone_import returns."""
    with Database() as db:
        t = Tracker(db, lambda: T0)
        try:
            out = {"result": t.import_csv(text)}
        except ValidationError as e:
            out = {"error": str(e)}
        out["jobs"] = compared_jobs(t.list_jobs(include_closed=True))
    return out


@unittest.skipUnless(NODE, "needs node")
class CsvRoundTrip(unittest.TestCase):
    def test_description_round_trips_commas_quotes_and_line_breaks(self):
        desc = 'Requirements:\n- "Strong" SQL, Python\r\n- Ship, then measure\n\nAsk about the "on-call" week'
        got = run_engine({"method": "exportCsv", "data": data(job(description=desc, source="Referral"))})[0]
        header = got["result"].split("\r\n", 1)[0].split(",")
        self.assertEqual(header[:8], ["company", "title", "location", "pay", "url", "posted_on", "source", "description"])
        # CSV-quoted, so the posting's commas, quotes and line breaks stay inside one cell
        self.assertIn('"Requirements:\n- ""Strong"" SQL, Python\r\n- Ship, then measure\n\nAsk about the ""on-call"" week"', got["result"])
        back = phone_import(got["result"])
        self.assertNotIn("error", back)
        self.assertEqual(back["result"], {"imported": 1, "skipped": 0})
        row = back["data"]["jobs"][0]
        self.assertEqual((row["description"], row["company"], row["source"]), (desc, "Acme, Inc.", "Referral"))

    def test_a_single_line_description_is_one_cell_of_the_row(self):
        got = run_engine({"method": "exportCsv", "data": data(job(description='Said "hi", then left'))})[0]
        rows = list(csv.reader(io.StringIO(got["result"])))
        self.assertEqual((len(rows), len(rows[1])), (2, len(rows[0])))
        self.assertEqual(rows[1][rows[0].index("description")], 'Said "hi", then left')

    def test_formula_guard_covers_the_description_and_is_undone_on_import(self):
        desc = '=HYPERLINK("http://x","click")'
        got = run_engine({"method": "exportCsv", "data": data(job(description=desc))})[0]
        self.assertIn('"\'=HYPERLINK(""http://x"",""click"")"', got["result"])
        self.assertEqual(phone_import(got["result"])["data"]["jobs"][0]["description"], desc)

    def test_formula_guard_covers_tab_and_carriage_return(self):
        # Issue #209: a cell that starts with a tab or a carriage return also runs as a formula in a
        # spreadsheet (OWASP's CSV injection list), the same as = + - @. Export prefixes one quote;
        # import takes off only that quote, so a company named 'Tis Hiring keeps its apostrophe.
        got = run_engine({"method": "exportCsv", "data": data(job(description="\t=SUM(A1:A9)", company="\rGlobex"))})[0]
        rows = list(csv.reader(io.StringIO(got["result"])))
        self.assertEqual(rows[1][rows[0].index("description")], "'\t=SUM(A1:A9)")
        self.assertEqual(rows[1][rows[0].index("company")], "'\rGlobex")
        back = phone_import(got["result"])
        self.assertNotIn("error", back)
        self.assertEqual(back["result"], {"imported": 1, "skipped": 0})
        row = back["data"]["jobs"][0]
        # the guard's quote comes off on import; the field's own trim then drops the leading control
        self.assertEqual((row["description"], row["company"]), ("=SUM(A1:A9)", "Globex"))
        # only the guard's own quote comes off: a real apostrophe stays
        plain = phone_import("company,title\r\n'Tis Hiring,Analyst\r\n")["data"]["jobs"][0]
        self.assertEqual(plain["company"], "'Tis Hiring")

    def test_an_older_export_without_the_description_column_still_imports(self):
        old = ("company,title,location,pay,url,posted_on,source,stage,furthest_stage,status,follow_up_on,days_in_stage,created_utc\r\n"
               "Globex,PM,,,,,Referral,Applied,Applied,active,,0,2027-01-15 08:00\r\n")
        back = phone_import(old)
        self.assertNotIn("error", back)
        self.assertEqual(back["result"], {"imported": 1, "skipped": 0})
        self.assertEqual(back["data"]["jobs"][0]["description"], "")

    def test_a_description_over_the_limit_is_named_and_nothing_imports(self):
        back = phone_import("company,title,description\r\nAcme,Analyst," + "x" * 60001 + "\r\n")
        self.assertEqual(back["error"], "Row 2: Description is too long (limit 60000 characters)")
        self.assertEqual(back["data"]["jobs"], [])


    def test_created_utc_sets_the_job_age_and_blank_means_now(self):
        # Issue #247: a valid cell sets created_at, stage_changed_at and the created event's time
        t = T0 - 30 * 86400 - 3600  # 2026-12-16 07:00 UTC
        back = phone_import("company,title,stage,created_utc\r\nAcme,Analyst,Applied,2026-12-16 07:00\r\n"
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
        got = run_engine({"method": "exportCsv", "data": data(job(stage=2, max_stage=2, created_at=old, stage_changed_at=old))})[0]
        self.assertIn("2026-12-16 08:00", got["result"])
        back = phone_import(got["result"])
        self.assertNotIn("error", back)
        # every event the import writes (created, then the move to Screen) takes the file's time
        self.assertEqual({e["at"] for e in back["data"]["events"]}, {old})
        view = run_engine({"method": "listJobs", "data": back["data"], "args": [True]})[0]["result"][0]
        self.assertEqual((view["idle_days"], view["days_in_stage"], view["stage_name"]), (30, 30, "Screen"))

    def test_a_malformed_created_utc_is_named_and_nothing_imports(self):
        for cell in ("yesterday", "2026-13-01 08:00", "2026-02-30 08:00", "2026-12-16T08:00", "2026-12-16 25:00", "2026-12-16"):
            back = phone_import(f"company,title,created_utc\r\nAcme,Analyst,{cell}\r\n")
            self.assertEqual(back.get("error"), "Row 2: Created (UTC) must be a date and time like 2026-01-31 14:05", cell)
            self.assertEqual(back["data"]["jobs"], [])

    def test_a_created_utc_after_now_is_held_to_now(self):
        back = phone_import("company,title,created_utc\r\nAcme,Analyst,2027-02-01 08:00\r\n")
        self.assertEqual(back["data"]["jobs"][0]["created_at"], T0)


@unittest.skipUnless(NODE, "needs node")
class Delimiters(unittest.TestCase):
    """Issue #579: Excel in most of Europe saves "CSV" with semicolons and Sheets and Numbers give
    tab-delimited text. The header row picks the delimiter — whichever of comma, semicolon or tab
    splits it into the most cells, a tie going to the comma — and both engines take the same files
    and report the same row numbers. Every file below runs through both engines."""

    COMMA = ("company,title,stage,status\r\n"
             "Acme,Data Analyst,Screen,active\r\n"
             "Globex,Product Manager,Applied,rejected\r\n")
    JOBS = [{"company": "Acme", "title": "Data Analyst", "stage": 2, "closed_reason": None, "description": ""},
            {"company": "Globex", "title": "Product Manager", "stage": 1, "closed_reason": "rejected", "description": ""}]

    def test_a_semicolon_and_a_tab_file_import_the_same_two_jobs_as_the_comma_file(self):
        for text in (self.COMMA, self.COMMA.replace(",", ";"), self.COMMA.replace(",", "\t")):
            phone = phone_import(text)
            self.assertNotIn("error", phone, text)
            self.assertEqual(phone["result"], {"imported": 2, "skipped": 0})
            service = python_import(text)
            self.assertNotIn("error", service, text)
            self.assertEqual(service["result"], {"imported": 2})
            # the same two jobs, in the same stages and with the same status, on both engines
            self.assertEqual((phone["jobs"], service["jobs"]), (self.JOBS, self.JOBS), text)

    def test_a_quoted_cell_keeps_its_delimiter_characters(self):
        # The header row picks the delimiter, so a comma file whose posting text holds semicolons is
        # still a comma file — and a semicolon file whose posting text holds commas is still a
        # semicolon file.
        for text, desc in (
            ('company,title,description\r\nAcme,Data Analyst,"Wrote SQL; built dashboards, nightly"\r\n',
             "Wrote SQL; built dashboards, nightly"),
            ('company;title;description\r\nAcme;"Data Analyst";"Wrote SQL, built dashboards; nightly"\r\n',
             "Wrote SQL, built dashboards; nightly"),
        ):
            phone = phone_import(text)
            self.assertNotIn("error", phone, text)
            self.assertEqual([j["description"] for j in phone["jobs"]], [desc], text)
            service = python_import(text)
            self.assertNotIn("error", service, text)
            self.assertEqual([j["description"] for j in service["jobs"]], [desc], text)

    def test_both_engines_report_the_same_row_numbers(self):
        # Row 3 is the bad one although the file has four lines: row 2's posting text is quoted and
        # runs over a line break, so both engines count records, not lines. Nothing imports either way.
        text = ('company;title;description;url\r\n'
                'Acme;Data Analyst;"Wrote SQL; built\r\ndashboards";https://acme.example/1\r\n'
                'Globex;Product Manager;;javascript:x\r\n')
        for engine in (phone_import, python_import):
            got = engine(text)
            self.assertEqual(got["error"], "Row 3: URL must start with http:// or https://")
            self.assertEqual(got["jobs"], [])

    def test_a_header_with_no_delimiter_is_read_as_a_comma_file(self):
        # A tie goes to the comma, so a one-column file is refused with the words it always was
        # rather than guessed at as a semicolon or tab file.
        for engine in (phone_import, python_import):
            self.assertEqual(engine("company\r\nAcme\r\n")["error"],
                             "The first row must include company and title columns")

    def test_the_export_is_still_always_comma(self):
        # Whatever the import reads, a download stays a comma-separated file, and a semicolon or a
        # tab inside a cell stays where it was.
        got = run_engine({"method": "exportCsv", "data": data(job(title="Analyst; Data", description="Wrote SQL; built\tdashboards"))})[0]
        self.assertTrue(got["result"].startswith("company,title,"), got["result"].split("\r\n")[0])
        rows = list(csv.reader(io.StringIO(got["result"])))
        self.assertEqual(rows[1][rows[0].index("title")], "Analyst; Data")
        self.assertEqual(rows[1][rows[0].index("description")], "Wrote SQL; built\tdashboards")
        with Database() as db:
            t = Tracker(db, lambda: T0)
            t.add_job({"company": "Acme", "title": "Analyst; Data", "description": "Wrote SQL; built\tdashboards"})
            text = t.export_csv()
        self.assertTrue(text.startswith("company,title,"), text.split("\r\n")[0])
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(rows[1][rows[0].index("title")], "Analyst; Data")


if __name__ == "__main__":
    unittest.main()
