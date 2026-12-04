"""The phone engine's CSV export and import (src/engine/local.ts) keep a job's posting text (Issue #169),
and read every awkward file the same way Python's csv module does (Issue #583).
Runs the TypeScript in Node, like tests/test_matcher_parity.py. Skipped when Node is not installed."""
import csv, io, json, shutil, subprocess, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
T0 = 1_800_000_000  # the fixed clock tests/test_service.py starts from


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


class EngineCase(unittest.TestCase):
    """Runs calls through tools/engine_eval.mjs / tools/ts_eval.mjs, which run the TypeScript in Node."""

    def run_engine(self, *calls):
        """Runs [{"method", "data", "args"}] through a fresh phone engine each: what it returned, and the data after."""
        out = subprocess.run([NODE, str(ROOT / "tools" / "engine_eval.mjs")], input=json.dumps(list(calls)),
                             capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)

    def parse_csv(self, texts):
        """parseCsv (src/engine/local.ts) on each text: the rows it returns, one list of rows per text."""
        out = subprocess.run([NODE, str(ROOT / "tools" / "ts_eval.mjs"), str(ROOT / "src" / "engine" / "local.ts"), "parseCsv"],
                             input=json.dumps([[t] for t in texts]), capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)

    def import_csv(self, text):
        return self.run_engine({"method": "importCsv", "data": data(), "args": [text]})[0]


@unittest.skipUnless(NODE, "needs node")
class CsvRoundTrip(EngineCase):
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


# Issue #583: the awkward CSV a file from another tracker can hold. parseCsv (src/engine/local.ts) says
# it reads CSV "as Python's csv module reads it", but only the app's own export was tested — and a
# disagreement here means the phone and the server import different jobs from one file. Every row list
# below must come back from parseCsv exactly as Python's csv.reader returns it.
READER_CASES = [
    ("a quote mid-cell is a plain character", 'company,title\r\nAc"me Inc,Analyst\r\n'),
    ("text after a closing quote joins the cell", 'company,title\r\n"Ac"me,Analyst\r\n'),
    ("a space before a quote keeps it literal", 'company,title\r\n "Acme",Analyst\r\n'),
    ("a lone CR ends the line", "company,title\rAcme,Analyst\r"),
    ("a blank line between rows is a row of no cells", "company,title\r\n\r\nAcme,Analyst\r\n"),
    ("a trailing comma adds an empty last cell", "company,title,\r\nAcme,Analyst,\r\n"),
    ("a header with a BOM carries it in the first cell", "\ufeffcompany,title\r\nAcme,Analyst\r\n"),
    ("a newline inside quotes stays in the cell", 'company,note\r\nAcme,"line one\nline two"\r\n'),
    ("a doubled quote inside quotes is one quote", 'company,note\r\nAcme,"said ""hi"""\r\n'),
    ("an unterminated quote ends at the end of the file", 'company,note\r\nAcme,"never closed'),
    ("a quote with nothing after it closes the cell", 'company,note\r\nAcme,"a""'),
    ("a last row without a newline still counts", "company,title\r\nAcme,Analyst"),
    ("a file of one blank line is one empty row", "\r\n"),
    ("an empty file has no rows", ""),
]


def python_rows(text):
    """The rows Python's csv.reader returns for the same text. newline="" is how the csv module's own
    docs say to hand it a file, and how jobledger/service.py feeds its import since Issue #583: it is
    the setting under which a lone CR is a line end instead of a "new-line character seen in unquoted
    field" error, so the server reads a CR file as the phone does."""
    return [list(r) for r in csv.reader(io.StringIO(text, newline=""))]


@unittest.skipUnless(NODE, "needs node")
class CsvReaderParity(EngineCase):
    def test_parse_csv_returns_the_rows_pythons_csv_reader_returns(self):
        texts = [text for _, text in READER_CASES]
        got = self.parse_csv(texts)
        self.assertEqual(len(got), len(texts))
        for (name, text), rows in zip(READER_CASES, got):
            with self.subTest(name):
                self.assertEqual(rows, python_rows(text), name)

    def test_a_blank_line_between_rows_is_not_a_job(self):
        # the one case the table above made parseCsv change: an empty line is no row of cells, so it
        # reads as nothing to import — Python's DictReader skips an empty row the same way.
        back = self.import_csv("company,title\r\n\r\nAcme,Analyst\r\n\r\nGlobex,PM\r\n")
        self.assertNotIn("error", back)
        self.assertEqual(back["result"], {"imported": 2, "skipped": 0})
        self.assertEqual([j["company"] for j in back["data"]["jobs"]], ["Acme", "Globex"])


if __name__ == "__main__":
    unittest.main()
