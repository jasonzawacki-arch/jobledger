"""The phone engine's CSV export and import (src/engine/local.ts) keep a job's posting text (Issue #169),
its furthest stage and its days in stage (Issue #418).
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

    def test_furthest_stage_keeps_the_funnel(self):
        # Issue #418: a job that reached Interview and came back to Applied is counted at Interview in
        # Pulse's 'reached' funnel; without the column it came back counting only as far as Applied.
        back = self.import_csv("company,title,stage,furthest_stage\r\nAcme,Analyst,Applied,Interview\r\n")
        self.assertNotIn("error", back)
        row = back["data"]["jobs"][0]
        self.assertEqual((row["stage"], row["max_stage"]), (1, 3))
        pulse = self.run_engine({"method": "pulse", "data": back["data"]})[0]["result"]
        self.assertEqual(pulse["reached"], [1, 1, 1, 1, 0])

    def test_a_blank_furthest_stage_is_the_stage_itself(self):
        # an export writes furthest_stage for every job, so a blank cell (or no column at all, as in an
        # export from before the column existed) means the job never went past where it is now
        back = self.import_csv("company,title,stage,furthest_stage\r\nAcme,Analyst,Screen,\r\nGlobex,PM,Saved,\r\nNew,One,Interview\r\n")
        self.assertNotIn("error", back)
        rows = {r["company"]: r for r in back["data"]["jobs"]}
        self.assertEqual({c: (rows[c]["stage"], rows[c]["max_stage"]) for c in rows},
                         {"Acme": (2, 2), "Globex": (0, 0), "New": (3, 3)})

    def test_a_furthest_stage_below_the_stage_or_not_a_stage_is_refused(self):
        for text, want in (
            ("company,title,stage,furthest_stage\r\nAcme,Analyst,Interview,Applied\r\n", "Row 2: Furthest stage cannot be before the stage"),
            ("company,title,stage,furthest_stage\r\nAcme,Analyst,Applied,Manager\r\n", "Row 2: Furthest stage is not one of Saved, Applied, Screen, Interview, Offer"),
            ("company,title,stage,furthest_stage\r\nGood,Row,Saved,Saved\r\nAcme,Analyst,Offer,Screen\r\n", "Row 3: Furthest stage cannot be before the stage"),
        ):
            back = self.import_csv(text)
            self.assertEqual(back.get("error"), want)
            self.assertEqual(back["data"]["jobs"], [])

    def test_days_in_stage_sets_when_the_stage_changed(self):
        back = self.import_csv("company,title,stage,days_in_stage\r\nAcme,Analyst,Screen,12\r\nGlobex,PM,Applied,0\r\n")
        self.assertNotIn("error", back)
        rows = {r["company"]: r for r in back["data"]["jobs"]}
        self.assertEqual(rows["Acme"]["stage_changed_at"], T0 - 12 * 86400)
        self.assertEqual(rows["Globex"]["stage_changed_at"], T0)
        view = {r["company"]: r for r in self.run_engine({"method": "listJobs", "data": back["data"], "args": [True]})[0]["result"]}
        self.assertEqual((view["Acme"]["days_in_stage"], view["Globex"]["days_in_stage"]), (12, 0))

    def test_days_in_stage_never_lands_after_now(self):
        # a negative cell (a file from a phone whose clock ran ahead) would put the stage change after
        # now; it is held to now, so the job shows no days here rather than a stage in the future
        back = self.import_csv("company,title,days_in_stage\r\nAcme,Analyst,-5\r\n")
        self.assertNotIn("error", back)
        self.assertEqual(back["data"]["jobs"][0]["stage_changed_at"], T0)

    def test_a_non_numeric_days_in_stage_is_refused_naming_the_column(self):
        for cell in ("soon", "3 days", "1e3", "1.2.3"):
            back = self.import_csv(f"company,title,days_in_stage\r\nAcme,Analyst,{cell}\r\n")
            self.assertEqual(back.get("error"), "Row 2: Days in stage must be a number of days like 30", cell)
            self.assertEqual(back["data"]["jobs"], [])

    def test_export_then_import_keeps_the_reached_funnel_and_days_here(self):
        old = T0 - 40 * 86400
        started = data(
            job(company="Back", stage=1, max_stage=3, created_at=old, stage_changed_at=T0 - 25 * 86400),
            job(id=2, company="Closed", title="Dev", stage=3, max_stage=4, closed_reason="withdrawn",
                created_at=old, stage_changed_at=T0 - 7 * 86400),
            job(id=3, company="Fresh", stage=0, max_stage=0, created_at=T0, stage_changed_at=T0),
        )
        pulse = lambda d: self.run_engine({"method": "pulse", "data": d})[0]["result"]
        days = lambda d: {r["company"]: r["days_in_stage"]
                          for r in self.run_engine({"method": "listJobs", "data": d, "args": [True]})[0]["result"]}
        back = self.import_csv(self.run_engine({"method": "exportCsv", "data": started})[0]["result"])
        self.assertNotIn("error", back)
        self.assertEqual(back["result"], {"imported": 3, "skipped": 0})
        self.assertEqual(pulse(started)["reached"], [3, 2, 2, 2, 1])
        self.assertEqual(pulse(back["data"])["reached"], pulse(started)["reached"])
        self.assertEqual(days(back["data"]), days(started))
        self.assertEqual(days(started), {"Back": 25, "Closed": 7, "Fresh": 0})


if __name__ == "__main__":
    unittest.main()
