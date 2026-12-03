"""The phone engine (src/engine/local.ts) and the Python service (jobledger/service.py) must agree on
what a stage value is: a whole number from 0 to 4. Anything else — a string, a float, a boolean, a
number past either end — is refused with the same words, whichever route carries it and whatever the
job's status. They must agree on the spreadsheet too: the same columns in the same order, the posting
text among them, guarded the same way. The TypeScript half is skipped when Node is not installed."""
import csv, io, json, re, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_engine_parity.py` runs like `unittest discover`
from jobledger.db import Database  # noqa: E402
from jobledger.service import Tracker, ValidationError  # noqa: E402

NODE = shutil.which("node")
MESSAGE = "stage must be a number from 0 to 4"

BAD = [5, -1, 4.5, -0.5, 2.5, "2", "0", True, False, None, [], {}]
GOOD = [0, 1, 2, 3, 4]


class StageRule(unittest.TestCase):
    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: 1_800_000_000.0)
        self.j = self.t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})

    def assert_refused(self, stage):
        # /api/jobs/:id/move ...
        with self.assertRaises(ValidationError, msg=stage) as ctx:
            self.t.move(self.j["id"], stage)
        self.assertEqual(str(ctx.exception), MESSAGE, stage)
        # ... and a PATCH {"stage": ...}.
        with self.assertRaises(ValidationError, msg=stage) as ctx:
            self.t.update_job(self.j["id"], {"stage": stage})
        self.assertEqual(str(ctx.exception), MESSAGE, stage)

    def test_a_stage_must_be_a_whole_number_from_0_to_4(self):
        for stage in BAD:
            self.assert_refused(stage)
        # A refused stage is refused whole: the job is exactly where it was, with no event logged.
        got = self.t.get_job(self.j["id"])
        self.assertEqual(got["stage"], 1)
        self.assertEqual([e["kind"] for e in got["events"]], ["created"])

    def test_the_ends_are_still_stages(self):
        self.assertEqual(self.t.move(self.j["id"], 4)["stage"], 4)
        self.assertEqual(self.t.move(self.j["id"], 0)["stage"], 0)
        self.assertEqual(self.t.update_job(self.j["id"], {"stage": 3})["stage"], 3)

    def test_a_closed_job_refuses_a_stage_the_rule_rejects(self):
        # POST /api/jobs/:id/move carries no closed-job guard of its own, so the stage rule has to hold
        # there too: a bad stage on a closed job must not reopen it, move it, or log anything.
        self.t.close(self.j["id"], "rejected")
        for stage in (5, -1, 2.5, "2"):
            with self.assertRaises(ValidationError, msg=stage) as ctx:
                self.t.move(self.j["id"], stage)
            self.assertEqual(str(ctx.exception), MESSAGE, stage)
        got = self.t.get_job(self.j["id"])
        self.assertEqual((got["stage"], got["closed_reason"]), (1, "rejected"))
        self.assertEqual([e["kind"] for e in got["events"]], ["closed", "created"])

    def test_a_valid_stage_reopens_a_closed_job(self):
        # Not a refusal, by design: the board hides Move on a closed card, and POST /reopen is exactly
        # this move at the job's own stage — refusing closed jobs here would break Reopen.
        self.t.close(self.j["id"], "rejected")
        got = self.t.move(self.j["id"], 2)
        self.assertIsNone(got["closed_reason"])
        self.assertEqual(got["stage"], 2)
        self.assertEqual([e["text"] for e in got["events"]], ["Reopened at Screen.", "Rejected.", "Applied."])


@unittest.skipUnless(NODE, "needs node")
class StageRuleParity(unittest.TestCase):
    def test_the_phone_engine_refuses_the_same_values_with_the_same_words(self):
        """Engine.move and Engine.updateJob throw exactly what stageError() names, so proving it here
        proves what /api/jobs/:id/move and a PATCH answer on the phone."""
        out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/engine/local.ts"), "stageError"],
                             input=json.dumps([[v] for v in BAD + GOOD]), capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        self.assertEqual(json.loads(out.stdout), [MESSAGE] * len(BAD) + [None] * len(GOOD))


class CsvTwin(unittest.TestCase):
    """Issue #169/#170: the download and the importer are twins of exportCsv and importCsv in
    src/engine/local.ts. The column check reads the engine's own list rather than restating it here,
    so a column added, moved or renamed on one side without the other goes red here instead of
    surfacing as a mangled spreadsheet. Needs no Node: it compares against the engine's source."""

    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: 1_800_000_000.0)

    def test_the_export_uses_the_engines_columns_in_the_engines_order(self):
        source = (ROOT / "src/engine/local.ts").read_text("utf-8")
        body = source[source.index("exportCsv(): string {"):]
        start = body.index("const rows = [[")
        engine_header = re.findall(r"'([a-z_]+)'", body[start:body.index("]]", start)])
        self.assertIn("description", engine_header)  # Issue #169: the posting text rides along
        self.t.add_job({"company": "Acme", "title": "Analyst", "description": "=SUM(A1)"})
        reader = csv.DictReader(io.StringIO(self.t.export_csv()))
        self.assertEqual(reader.fieldnames, engine_header)
        # The formula guard on the posting text, in the column the engine writes it to.
        self.assertEqual(next(reader)["description"], "'=SUM(A1)")
        # A file this exporter wrote imports back whole: description kept, the reply in the engine's shape.
        db2 = Database()
        self.addCleanup(db2.close)
        t2 = Tracker(db2, lambda: 1_800_000_000.0)
        self.assertEqual(t2.import_csv(self.t.export_csv()), {"imported": 1, "skipped": 0})
        self.assertEqual(t2.list_jobs()[0]["description"], "=SUM(A1)")  # the guard undone on import


if __name__ == "__main__":
    unittest.main()
