"""The phone engine's CSV export and import (src/engine/local.ts) keep a job's posting text (Issue #169)
and the furthest stage it reached (Issue #183). Runs the TypeScript in Node, like
tests/test_matcher_parity.py. Skipped when Node is not installed."""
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

    def test_a_job_closed_at_interview_keeps_its_furthest_stage(self):
        """Export then import of a job closed at Interview keeps max_stage 3 (Issue #183)."""
        exported = self.run_engine({"method": "exportCsv", "data": data(job(stage=2, max_stage=3, closed_reason="rejected"))})[0]
        rows = list(csv.reader(io.StringIO(exported["result"])))
        self.assertEqual(rows[1][rows[0].index("furthest_stage")], "Interview")
        back = self.import_csv(exported["result"])
        self.assertNotIn("error", back)
        self.assertEqual(back["result"], {"imported": 1, "skipped": 0})
        row = back["data"]["jobs"][0]
        self.assertEqual((row["stage"], row["max_stage"], row["closed_reason"]), (2, 3, "rejected"))
        # the Pulse funnel still counts the job as having reached Interview, and the response stats
        # still see the Screen move as the moment it was heard back from
        pulse = self.run_engine({"method": "pulse", "data": back["data"]})[0]
        self.assertEqual(pulse["result"]["reached"], [1, 1, 1, 1, 0])
        self.assertEqual(pulse["result"]["applied_total"], 1)
        self.assertEqual(pulse["result"]["heard_back"], 1)
        # and the import invents no stage events the job never had: it went Applied -> Screen -> rejected
        self.assertEqual([e["text"] for e in back["data"]["events"]], ["Applied.", "Moved from Applied to Screen.", "Rejected."])

    def test_a_furthest_stage_at_or_above_the_rows_stage_is_kept(self):
        for cell, want in (("Screen", 2), ("Interview", 3), ("Offer", 4)):
            back = self.import_csv("company,title,stage,furthest_stage\r\nAcme,Analyst,Screen,%s\r\n" % cell)
            self.assertNotIn("error", back)
            self.assertEqual((back["data"]["jobs"][0]["stage"], back["data"]["jobs"][0]["max_stage"]), (2, want), cell)

    def test_a_furthest_stage_below_the_rows_stage_is_ignored(self):
        back = self.import_csv("company,title,stage,furthest_stage\r\nAcme,Analyst,Interview,Screen\r\n")
        self.assertNotIn("error", back)
        row = back["data"]["jobs"][0]
        self.assertEqual((row["stage"], row["max_stage"]), (3, 3))

    def test_a_blank_or_missing_furthest_stage_keeps_the_rows_stage(self):
        blank = self.import_csv("company,title,stage,furthest_stage\r\nAcme,Analyst,Screen,\r\n")
        self.assertNotIn("error", blank)
        self.assertEqual(blank["data"]["jobs"][0]["max_stage"], 2)
        missing = self.import_csv("company,title,stage\r\nGlobex,PM,Interview\r\n")
        self.assertNotIn("error", missing)
        self.assertEqual(missing["data"]["jobs"][0]["max_stage"], 3)

    def test_an_unknown_furthest_stage_is_named_and_nothing_imports(self):
        back = self.import_csv("company,title,stage,furthest_stage\r\nAcme,Analyst,Applied,Onsite\r\n")
        self.assertEqual(back["error"], "Row 2: Furthest stage is not one of Saved, Applied, Screen, Interview, Offer")
        self.assertEqual(back["data"]["jobs"], [])

    def test_a_file_exported_before_the_furthest_stage_column_existed_still_imports(self):
        old = ("company,title,location,pay,url,posted_on,source,stage,status,follow_up_on,days_in_stage,created_utc\r\n"
               "Globex,PM,,,,,Referral,Screen,active,,0,2027-01-15 08:00\r\n")
        back = self.import_csv(old)
        self.assertNotIn("error", back)
        self.assertEqual(back["result"], {"imported": 1, "skipped": 0})
        row = back["data"]["jobs"][0]
        self.assertEqual((row["stage"], row["max_stage"]), (2, 2))


if __name__ == "__main__":
    unittest.main()
