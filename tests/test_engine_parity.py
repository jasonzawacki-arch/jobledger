"""Parity between the phone engine (src/engine/local.ts) and the Python service (jobledger/service.py):

* A stage value is a whole number from 0 to 4. Anything else — a string, a float, a boolean, a
  number past either end — is refused with the same words, whichever route carries it and whatever
  the job's status.
* The pulse's follow-ups due come out most overdue first: the day each came due (its own follow-up
  date, or the day the idle nudge fired), earliest first. A tie keeps the order the list came in.
* A url field accepts any case of the scheme (clean / _clean), so the calendar details builders
  must too (postingLine / _posting_line): a lowercase-only check silently drops "Posting:" from
  every ics and Google Calendar link made from an HTTPS:// job.
* Closing a job writes the same words into its history in both engines, and those words are what the
  person reads ("No response.") — never the stored key the CSV status cell keeps (Issue #294).
* A note's 2000-character limit counts the trimmed text — the note that is saved — in both engines,
  so the newline a phone keyboard leaves behind never costs a character (Issue #382).

The TypeScript half is skipped when Node is not installed."""
import json, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_engine_parity.py` runs like `unittest discover`
from jobledger.db import Database  # noqa: E402
from jobledger.reminders import _posting_line  # noqa: E402
from jobledger.service import CLOSED_EVENT_TEXT, Tracker, ValidationError  # noqa: E402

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


@unittest.skipUnless(NODE, "needs node")
class ContactEmailParity(unittest.TestCase):
    def test_phone_engine_duplicate_email_is_scoped_and_blank_is_allowed(self):
        script = r'''(async()=>{ const data = {app:'jobledger',version:1,jobs:[
{id:1,company:'A',title:'x',location:'',pay:'',url:'',posted_on:'',description:'',source:'',stage:0,max_stage:0,closed_reason:null,follow_up_on:null,stage_changed_at:1,created_at:1,updated_at:1},
{id:2,company:'B',title:'y',location:'',pay:'',url:'',posted_on:'',description:'',source:'',stage:0,max_stage:0,closed_reason:null,follow_up_on:null,stage_changed_at:1,created_at:1,updated_at:1}],events:[],contacts:[],prep:[],interviews:[],resume:''};
const {Engine} = __engine;
const e = new Engine(data, {now:()=>1800000000});
const post = async (id,body) => { const r=await e.handle('POST', `/api/jobs/${id}/contacts`, new URLSearchParams(), body, new Headers()); return r.json || r; };
const first = await post(1,{name:'Dana Ruiz',email:' Dana@Example.com '});
const duplicate = await post(1,{name:'Dana',email:'dana@example.COM'});
const blank1 = await post(1,{name:'No email'});
const blank2 = await post(1,{name:'Also no email'});
const other = await post(2,{name:'Other job',email:'dana@example.com'});
console.log(JSON.stringify({first,duplicate,blank1,blank2,other})); })();'''
        loader = r'''const vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const ts=require('typescript'),cache=new Map(); function load(p){if(cache.has(p))return cache.get(p).exports;const m={exports:{}};cache.set(p,m);const o=ts.transpileModule(fs.readFileSync(p,'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;const req=s=>load(path.resolve(path.dirname(p),s.replace(/\.js$/,'')+'.ts'));vm.runInThisContext('(function(exports,require,module){'+o+String.fromCharCode(10)+'})')(m.exports,req,m);return m.exports;} const __engine=load(process.argv[1]); ''' + script
        out = subprocess.run([NODE, "-e", loader, str(ROOT / "src/engine/local.ts")], capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode: raise AssertionError(out.stderr)
        got = json.loads(out.stdout)
        self.assertEqual(got["duplicate"]["duplicate_contact"]["name"], "Dana Ruiz")
        self.assertEqual(len(got["duplicate"]["contacts"]), 1)
        self.assertEqual(len(got["blank2"]["contacts"]), 3)
        self.assertEqual(len(got["other"]["contacts"]), 1)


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


# The same url through both languages, so a mismatch in scheme case or acceptance shows up as
# a differing string (or None for a non-http url). The uppercase HTTP(S) case is the one Issue
# #288 fixes: clean() / _clean() already accept it, and the posting line has to follow.
POSTING_CASES = ["HTTPS://example.com/job", "Http://example.com/job", "http://example.com/job",
                 "https://example.com/job", "javascript:alert(1)", "ftp://example.com/job", ""]


@unittest.skipUnless(NODE, "needs node")
class PostingLineParity(unittest.TestCase):
    """Issue #288: followDetails / interviewDetails in local.ts and details / interview_details in
    reminders.py both build their "Posting: <url>" line with one shared check (postingLine /
    _posting_line). Proving it here proves the line in the follow-up ics, the interview ics and
    both Google Calendar links too — the same way StageRuleParity proves what Engine.move throws."""

    def _engine(self, urls):
        out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/engine/local.ts"), "postingLine"],
                             input=json.dumps([[u] for u in urls]), capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)

    def test_the_phone_engine_builds_the_same_posting_line(self):
        ts = self._engine(POSTING_CASES)
        self.assertEqual(ts, [_posting_line(u) for u in POSTING_CASES])
        # the exact text the follow-up and interview details both push, whatever the scheme's case
        self.assertEqual(ts[0], "Posting: HTTPS://example.com/job")
        self.assertEqual(ts[1], "Posting: Http://example.com/job")
        # a scheme that is not http(s) is left out of both, not rendered as a broken link
        self.assertIsNone(ts[POSTING_CASES.index("javascript:alert(1)")])
        self.assertIsNone(ts[POSTING_CASES.index("ftp://example.com/job")])
        self.assertIsNone(ts[POSTING_CASES.index("")])


@unittest.skipUnless(NODE, "needs node")
class CloseEventTextParity(unittest.TestCase):
    """Issue #294: closing a job writes the same words into its history in both engines, and those
    words are the ones the person reads — never the stored key the CSV status cell keeps."""

    REASONS = ["rejected", "withdrawn", "ghosted"]

    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: CLOCK)

    def _engine_texts(self):
        out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/engine/local.ts"), "closeEventText"],
                             input=json.dumps([[r] for r in self.REASONS]), capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)

    def test_both_engines_close_a_job_with_the_same_words(self):
        engine = self._engine_texts()
        for reason, text in zip(self.REASONS, engine):
            with self.subTest(reason):
                jid = self.t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})["id"]
                self.t.close(jid, reason)
                stored = [e["text"] for e in self.t.get_job(jid)["events"] if e["kind"] == "closed"]
                self.assertEqual(stored, [text])  # the service wrote exactly what the engine writes
                self.assertEqual(text, CLOSED_EVENT_TEXT[reason])

    def test_the_words_never_carry_the_stored_key(self):
        engine = self._engine_texts()
        for text in engine:
            self.assertNotIn("ghost", text.lower())
        for text in CLOSED_EVENT_TEXT.values():
            self.assertNotIn("ghost", text.lower())
        # the button, pill and banner read 'No response'; the timeline entry says the same
        self.assertEqual(engine[self.REASONS.index("ghosted")], "No response.")


@unittest.skipUnless(NODE, "needs node")
class NoteLimitParity(unittest.TestCase):
    """Issue #382: both engines measure the 2000-character note limit on the trimmed text — the note
    that is saved — then store the trimmed text. A note of exactly 2000 characters plus the trailing
    newline a phone keyboard leaves behind used to be refused although the saved note fits; 2001
    trimmed characters is still refused, in the same words."""

    CASES = ["a" * 1999, "a" * 2000, "a" * 2000 + "\n", "  " + "a" * 2000 + " \n",
             "a" * 2001, "a" * 2000 + "b\n", "\n" + "a" * 2001, " \n\t "]

    def _python(self, text):
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: CLOCK)
        jid = t.add_job({"company": "Acme", "title": "Analyst"})["id"]
        try:
            got = t.add_note(jid, text)
        except ValidationError as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "note": next(e["text"] for e in got["events"] if e["kind"] == "note")}

    def _engine(self):
        # The real route, POST /api/jobs/1/notes, through the engine's own router: what a phone's
        # note sheet answers is exactly what this returns.
        script = (
            "(async()=>{ const cases = " + json.dumps(self.CASES) + "; const out = [];\n"
            "for (const text of cases) {\n"
            "  const data = {app:'jobledger',version:1,jobs:[{id:1,company:'A',title:'x',location:'',pay:'',url:'',posted_on:'',description:'',source:'',stage:0,max_stage:0,closed_reason:null,follow_up_on:null,stage_changed_at:1,created_at:1,updated_at:1}],events:[],contacts:[],prep:[],interviews:[],resume:''};\n"
            "  const e = new __engine.Engine(data, {now:()=>1800000000});\n"
            "  const r = await e.handle('POST', '/api/jobs/1/notes', new URLSearchParams(), {text}, new Headers());\n"
            "  if (r.status !== 201) { out.push({ok:false, error:(r.json||{}).error}); continue; }\n"
            "  out.push({ok:true, note: r.json.events.filter(x=>x.kind==='note').map(x=>x.text)[0]});\n"
            "}\n"
            "console.log(JSON.stringify(out)); })();"
        )
        loader = r'''const vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const ts=require('typescript'),cache=new Map(); function load(p){if(cache.has(p))return cache.get(p).exports;const m={exports:{}};cache.set(p,m);const o=ts.transpileModule(fs.readFileSync(p,'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;const req=s=>load(path.resolve(path.dirname(p),s.replace(/\.js$/,'')+'.ts'));vm.runInThisContext('(function(exports,require,module){'+o+String.fromCharCode(10)+'})')(m.exports,req,m);return m.exports;} const __engine=load(process.argv[1]); ''' + script
        out = subprocess.run([NODE, "-e", loader, str(ROOT / "src/engine/local.ts")], capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)

    def test_both_engines_measure_the_trimmed_text(self):
        engine = self._engine()
        self.assertEqual(len(engine), len(self.CASES))
        for text, got in zip(self.CASES, engine):
            with self.subTest(length=len(text), tail=text[-1:]):
                self.assertEqual(got, self._python(text))  # same verdict, same words, same stored note
        self.assertEqual(engine[0], {"ok": True, "note": "a" * 1999})
        self.assertEqual(engine[1], {"ok": True, "note": "a" * 2000})
        # 2000 characters plus the newline (and any spaces) a phone keyboard leaves behind: accepted,
        # stored trimmed — this is the refusal Issue #382 reports
        self.assertEqual(engine[2], {"ok": True, "note": "a" * 2000})
        self.assertEqual(engine[3], {"ok": True, "note": "a" * 2000})
        self.assertEqual(engine[4], {"ok": False, "error": "A note can be up to 2000 characters"})
        self.assertEqual(engine[5], {"ok": False, "error": "A note can be up to 2000 characters"})
        self.assertEqual(engine[6], {"ok": False, "error": "A note can be up to 2000 characters"})
        self.assertEqual(engine[7], {"ok": False, "error": "A note cannot be empty"})


if __name__ == "__main__":
    unittest.main()
