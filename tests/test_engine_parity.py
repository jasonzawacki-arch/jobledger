"""Parity between the phone engine (src/engine/local.ts) and the Python service (jobledger/service.py):

* A stage value is a whole number from 0 to 4. Anything else — a string, a float, a boolean, a
  number past either end — is refused with the same words, whichever route carries it and whatever
  the job's status.
* The pulse's follow-ups due come out most overdue first: the day each came due (its own follow-up
  date, or the day the idle nudge fired), earliest first. A tie keeps the order the list came in.
* Issue #248: a note in a job's history can be corrected and removed under the same rule that adds
  it (non-empty, up to 2000 characters); every other entry is a record of what happened and is
  refused, and an id that is not this job's note is a 404.

The TypeScript half is skipped when Node is not installed."""
import json, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_engine_parity.py` runs like `unittest discover`
from jobledger.db import Database  # noqa: E402
from jobledger.service import NotFound, Tracker, ValidationError  # noqa: E402

NODE = shutil.which("node")
MESSAGE = "stage must be a number from 0 to 4"

BAD = [5, -1, 4.5, -0.5, 2.5, "2", "0", True, False, None, [], {}]
GOOD = [0, 1, 2, 3, 4]

# Clock pinned to a day past every follow-up date below, so each seeded job is overdue.
CLOCK = 1_800_000_000.0  # 2027-01-15


class StageRule(unittest.TestCase):
    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: CLOCK)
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


class FollowUpsDueOrder(unittest.TestCase):
    """Issue #238: the pulse leads with the oldest overdue, not the freshest card."""

    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: CLOCK)

    def _add(self, date):
        return self.t.add_job({"company": f"C {date}", "title": "Analyst", "stage": 1, "follow_up_on": date})["id"]

    def test_the_pulse_leads_with_the_oldest_overdue(self):
        # Created oldest-due first, so a list order that ignored follow_up_on would come out reversed.
        ids = [self._add(d) for d in ("2026-11-01", "2026-12-01", "2027-01-01")]
        # list_jobs sorts by stage_changed_at DESC then id DESC — newest id first, the opposite of what
        # we want the pulse to lead with; and the fixed clock gives every job the same stage_changed_at,
        # so this is the raw list order the board would show without the sort.
        raw = [j["id"] for j in self.t.list_jobs() if j["id"] in ids]
        self.assertEqual(raw, list(reversed(ids)))
        due = [d["id"] for d in self.t.pulse()["follow_ups_due"] if d["id"] in ids]
        self.assertEqual(due, ids)

    def test_a_tie_keeps_the_order_it_came_in(self):
        # Two jobs on the same day: sorted() is stable, so the listed order survives.
        a = self._add("2026-11-01")
        b = self._add("2026-11-01")
        # list_jobs: id DESC — b (the newer) is listed first
        due = [d["id"] for d in self.t.pulse()["follow_ups_due"] if d["id"] in (a, b)]
        self.assertEqual(due, [b, a])


@unittest.skipUnless(NODE, "needs node")
class FollowUpsDueOrderParity(unittest.TestCase):
    """Issue #238: the engine's dueSoonestFirst is the twin of Tracker.pulse's sort key; feeding the
    same shape through both has to give the same id order."""

    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: CLOCK)

    def _add(self, date):
        return self.t.add_job({"company": f"C {date}", "title": "Analyst", "stage": 1, "follow_up_on": date})["id"]

    def _engine_due(self, jobs):
        out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/engine/local.ts"), "dueSoonestFirst"],
                             input=json.dumps([[jobs]]), capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        return [x["id"] for x in json.loads(out.stdout)[0]]

    def test_both_engines_order_the_pulse_the_same_way(self):
        ids = [self._add(d) for d in ("2026-11-01", "2026-12-01", "2027-01-01")]
        # The same jobs as the engine's pulse would hand dueSoonestFirst: the listed open-and-due jobs
        # (newest id first, since the fixed clock flattens stage_changed_at), filtered to due.
        listed = [j for j in self.t.list_jobs() if j["follow_up_due"]]
        self.assertEqual([j["id"] for j in listed], list(reversed(ids)))
        engine_order = self._engine_due([{"id": j["id"], "follow_up_on": j["follow_up_on"], "reminder_on": j["reminder_on"]} for j in listed])
        python_order = [d["id"] for d in self.t.pulse()["follow_ups_due"]]
        self.assertEqual(engine_order, python_order)
        self.assertEqual(engine_order, ids)  # and both lead with the oldest overdue

    def test_the_engine_keeps_a_tie_in_the_order_it_came_in(self):
        # Same day, in came 2 then 1, earlier one 3 sorting ahead of both. Both a sort by date and a
        # stable tie would produce [3, 2, 1]; a non-stable sort could yield [3, 1, 2].
        ordered = self._engine_due([
            {"id": 2, "follow_up_on": "2026-11-01", "reminder_on": "2026-11-01"},
            {"id": 1, "follow_up_on": "2026-11-01", "reminder_on": "2026-11-01"},
            {"id": 3, "follow_up_on": "2026-01-01", "reminder_on": "2026-01-01"},
        ])
        self.assertEqual(ordered, [3, 2, 1])


class NoteEditAndDelete(unittest.TestCase):
    """Issue #248: a typo in a note can be fixed and a note can be removed; the rest of the history
    cannot, because it records what happened rather than something the reader wrote."""

    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: CLOCK)
        self.j = self.t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})
        self.t.add_note(self.j["id"], "speek to Dana")
        self.note = next(e for e in self.t.get_job(self.j["id"])["events"] if e["kind"] == "note")

    def test_a_note_can_be_corrected_in_place(self):
        got = self.t.edit_note(self.j["id"], self.note["id"], "  Speak to Dana  ")
        notes = [e for e in got["events"] if e["kind"] == "note"]
        self.assertEqual([e["text"] for e in notes], ["Speak to Dana"])
        # It keeps its date and its id, so it stays where it was in the history.
        self.assertEqual((notes[0]["id"], notes[0]["at"]), (self.note["id"], self.note["at"]))

    def test_a_note_can_be_removed(self):
        got = self.t.delete_note(self.j["id"], self.note["id"])
        self.assertEqual([e["kind"] for e in got["events"]], ["created"])

    def test_an_edit_obeys_the_rule_a_note_is_added_by(self):
        for bad in ("", "   ", "x" * 2001, None):
            with self.assertRaises(ValidationError, msg=repr(bad)[:20]) as ctx:
                self.t.edit_note(self.j["id"], self.note["id"], bad)
            self.assertIn("A note", str(ctx.exception))
        # A refused edit leaves the note exactly as it was.
        notes = [e for e in self.t.get_job(self.j["id"])["events"] if e["kind"] == "note"]
        self.assertEqual([e["text"] for e in notes], ["speek to Dana"])
        # The far end of the limit is still a note.
        self.t.edit_note(self.j["id"], self.note["id"], "y" * 2000)
        notes = [e for e in self.t.get_job(self.j["id"])["events"] if e["kind"] == "note"]
        self.assertEqual(len(notes[0]["text"]), 2000)

    def test_another_history_entry_is_refused(self):
        created = next(e for e in self.t.get_job(self.j["id"])["events"] if e["kind"] == "created")
        with self.assertRaises(ValidationError) as ctx:
            self.t.edit_note(self.j["id"], created["id"], "Changed.")
        self.assertEqual(str(ctx.exception), "Only notes can be changed")
        with self.assertRaises(ValidationError) as ctx:
            self.t.delete_note(self.j["id"], created["id"])
        self.assertEqual(str(ctx.exception), "Only notes can be changed")
        # Both refused whole: the history is exactly as it was.
        self.assertEqual([e["kind"] for e in self.t.get_job(self.j["id"])["events"]], ["note", "created"])

    def test_an_unknown_note_is_a_404(self):
        with self.assertRaises(NotFound):
            self.t.edit_note(self.j["id"], 9999, "x")
        with self.assertRaises(NotFound):
            self.t.delete_note(self.j["id"], 9999)
        # Another job's note is not this job's to change.
        other = self.t.add_job({"company": "Other", "title": "Dev"})
        self.t.add_note(other["id"], "theirs")
        theirs = next(e for e in self.t.get_job(other["id"])["events"] if e["kind"] == "note")
        with self.assertRaises(NotFound):
            self.t.edit_note(self.j["id"], theirs["id"], "x")
        with self.assertRaises(NotFound):
            self.t.delete_note(self.j["id"], theirs["id"])
        self.assertEqual([e["text"] for e in self.t.get_job(other["id"])["events"] if e["kind"] == "note"], ["theirs"])


@unittest.skipUnless(NODE, "needs node")
class NoteEditAndDeleteParity(unittest.TestCase):
    """The phone engine's editNote / deleteNote answer what the Python service answers: the same
    trimmed text, the same refusals with the same words, and 404 for an id that is not this job's note.
    src/engine/note_actions.ts runs one of the two and hands back its status, since a thrown error
    cannot travel back through tools/ts_eval.mjs as a value."""

    def job(self, jid=1):
        return {"id": jid, "company": "Acme", "title": "Analyst", "location": "", "pay": "", "url": "",
                "posted_on": "", "description": "", "source": "", "stage": 1, "max_stage": 1,
                "closed_reason": None, "follow_up_on": None, "stage_changed_at": 0, "created_at": 0, "updated_at": 0}

    def data(self):
        return {"app": "jobledger", "version": 1, "resume": "", "jobs": [self.job()], "contacts": [], "prep": [],
                "interviews": [],
                "events": [{"id": 1, "job_id": 1, "at": 0, "kind": "created", "text": "Applied."},
                           {"id": 2, "job_id": 1, "at": 5, "kind": "note", "text": "speek to Dana"}]}

    def run_actions(self, calls):
        out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/engine/note_actions.ts"), "applyNoteAction"],
                             input=json.dumps(calls), capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)

    def test_the_phone_engine_edits_and_deletes_the_same_way(self):
        edited, deleted = self.run_actions([
            [self.data(), "edit", 1, 2, "  Speak to Dana  "],
            [self.data(), "delete", 1, 2],
        ])
        self.assertTrue(edited["ok"], edited)
        notes = [e for e in edited["events"] if e["kind"] == "note"]
        self.assertEqual([(e["id"], e["at"], e["text"]) for e in notes], [(2, 5, "Speak to Dana")])
        self.assertTrue(deleted["ok"], deleted)
        self.assertEqual([e["kind"] for e in deleted["events"]], ["created"])

    def test_the_phone_engine_refuses_what_the_service_refuses(self):
        refused = self.run_actions([
            [self.data(), "edit", 1, 2, "   "],                      # the add rule: not empty
            [self.data(), "edit", 1, 2, "x" * 2001],                  # ... and at most 2000 characters
            [self.data(), "edit", 1, 1, "Changed."],                   # not a note: a record of what happened
            [self.data(), "delete", 1, 1],                             # neither of them removable
            [self.data(), "edit", 1, 9999, "x"],                       # no such note on this job
            [self.data(), "delete", 1, 9999],
        ])
        self.assertEqual([r["ok"] for r in refused], [False] * 6)
        self.assertEqual([r["status"] for r in refused], [400, 400, 400, 400, 404, 404])
        self.assertEqual(refused[0]["error"], "A note cannot be empty")
        self.assertEqual(refused[1]["error"], "A note can be up to 2000 characters")
        self.assertEqual(refused[2]["error"], "Only notes can be changed")
        self.assertEqual(refused[3]["error"], "Only notes can be changed")
        self.assertEqual(refused[4]["error"], "No such note")
        self.assertEqual(refused[5]["error"], "No such note")


@unittest.skipUnless(NODE, "needs node")
class UpcomingPrepParity(unittest.TestCase):
    """Pulse upcoming rows: the phone's prepProgress and Tracker.upcoming_interviews give the same
    prep_done / prep_total for none, partial and all done, and ignore another job's checklist."""

    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: CLOCK)
        self.j = self.t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})
        self.t.add_interview(self.j["id"], {"starts_at": "2027-01-18T14:30"})
        self.other = self.t.add_job({"company": "Other", "title": "Dev", "stage": 1})
        self.t.add_prep(self.other["id"], "Not this job")

    def _engine(self, prep, job_id):
        out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/engine/local.ts"), "prepProgress"],
                             input=json.dumps([[prep, job_id]]), capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)[0]

    def test_none_partial_and_all_done_match_across_engines(self):
        jid = self.j["id"]
        steps = [("none", []), ("partial", [0]), ("all", [0, 1, 2])]
        for label, done_idx in steps:
            with self.subTest(label):
                if label == "none":
                    for text in ("Research the team", "Practise STAR stories", "Prepare questions"):
                        self.t.add_prep(jid, text)
                for n, item in enumerate(self.t.get_job(jid)["prep"]):
                    self.t.set_prep_done(jid, item["id"], n in done_idx)
                row = self.t.upcoming_interviews()[0]
                prep = [{"job_id": jid, "done": p["done"]} for p in self.t.get_job(jid)["prep"]]
                expected = {"none": (0, 3), "partial": (1, 3), "all": (3, 3)}[label]
                self.assertEqual((row["prep_done"], row["prep_total"]), expected)
                self.assertEqual(self._engine(prep, jid), {"prep_done": expected[0], "prep_total": expected[1]})
        # another job's checklist is not this job's, and a job with no checklist shows nothing
        self.assertEqual(self._engine([{"job_id": self.other["id"], "done": 1}], jid), {"prep_done": 0, "prep_total": 0})
        self.assertEqual(self._engine([], jid), {"prep_done": 0, "prep_total": 0})


if __name__ == "__main__":
    unittest.main()
