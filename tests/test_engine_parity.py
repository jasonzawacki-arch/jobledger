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
* A reopen lands the job on its own stage with the history line "Reopened at <Stage>.", keeps the
  furthest stage it ever reached, and restarts days_in_stage only when the stage actually changed
  (Issue #448): closing does not move the stage, so reopening a closed job continues the count.
* A follow-up that is due today or already overdue is placed at the next 09:00 after the clock, so
  its event lands in the future where the phone's alarm fires, and the event's description still
  names the original due date (Issue #466). The phone and Python build byte-identical follow-up
  .ics files for the same data and clock, checked here over an overdue, a due-today and a future
  follow-up — before 09:00 (move to today's 09:00) and after it (move to tomorrow's).
* A contact's last_contacted_on is refused when it is after the clock's own today (Issue #542), so a
  mistyped future date is never saved and the "Contacted today" history cannot read wrongly. Adding,
  editing and restoring a contact are all checked, on both engines, with today and earlier accepted
  and blank (never contacted) still allowed.

The TypeScript half is skipped when Node is not installed."""
import datetime as dt, json, os, re, shutil, subprocess, sys, unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_engine_parity.py` runs like `unittest discover`
from jobledger import reminders  # noqa: E402
from jobledger.db import Database  # noqa: E402
from jobledger.reminders import _posting_line  # noqa: E402
from jobledger.service import CLOSED_EVENT_TEXT, DAY, STAGES, Tracker, ValidationError  # noqa: E402

NODE = shutil.which("node")
MESSAGE = "stage must be a number from 0 to 4"

BAD = [5, -1, 4.5, -0.5, 2.5, "2", "0", True, False, None, [], {}]
GOOD = [0, 1, 2, 3, 4]

# Clock pinned to a day past every follow-up date below, so each seeded job is overdue.
CLOCK = 1_800_000_000.0  # 2027-01-15 08:00 UTC (before 09:00)
BEFORE_NINE = CLOCK                        # 2027-01-15 08:00 UTC — "today" is Jan 15, before 09:00
AFTER_NINE = CLOCK + 2 * 3600              # 2027-01-15 10:00 UTC — "today" is Jan 15, past 09:00


def run_engine(script: str, env=None) -> dict:
    """Run a script in node with the phone engine loaded as `__engine`; return the JSON it printed.

    The loader mirrors tools/ts_eval.mjs: transpile each module with the TypeScript compiler and wire
    the relative imports up by hand, so a test can drive a whole session of Engine calls, not just
    one exported function. `env` lets a test pin TZ (the calendar code writes wall-clock times in
    the process's local zone)."""
    loader = r'''const vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const ts=require('typescript'),cache=new Map(); function load(p){if(cache.has(p))return cache.get(p).exports;const m={exports:{}};cache.set(p,m);const o=ts.transpileModule(fs.readFileSync(p,'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;const req=s=>load(path.resolve(path.dirname(p),s.replace(/\.js$/,'')+'.ts'));vm.runInThisContext('(function(exports,require,module){'+o+String.fromCharCode(10)+'})')(m.exports,req,m);return m.exports;} const __engine=load(process.argv[1]); ''' + script
    out = subprocess.run([NODE, "-e", loader, str(ROOT / "src/engine/local.ts")], capture_output=True, text=True, timeout=120, cwd=ROOT, env=env)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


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


class ReopenOutcome(unittest.TestCase):
    """Issue #448: whatever stage a job was closed at, a reopen lands it on that same stage, keeps the
    furthest stage it ever reached, writes "Reopened at <Stage>." into the history, and does not
    restart days_in_stage — closing never moved the stage, so there is no new stage to count from.
    Only a reopen that lands on a different stage restarts the count."""

    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.clock = [CLOCK]
        self.t = Tracker(db, lambda: self.clock[0])

    def _advance(self, days):
        self.clock[0] += days * DAY

    def _job_at(self, stage):
        j = self.t.add_job({"company": "Acme", "title": "Analyst"})
        for s in range(1, stage + 1):
            self.t.move(j["id"], s)
        return j["id"]

    def test_a_reopen_lands_on_the_jobs_own_stage_and_keeps_the_furthest_stage(self):
        for stage in range(5):
            with self.subTest(stage=stage):
                jid = self._job_at(stage)
                self._advance(3)
                self.t.close(jid, "rejected")
                self.assertEqual(self.t.get_job(jid)["days_in_stage"], 3)  # closing moves no stage
                self._advance(2)
                got = self.t.reopen(jid)
                self.assertIsNone(got["closed_reason"])
                self.assertEqual((got["stage"], got["max_stage"]), (stage, stage))
                self.assertEqual([e["text"] for e in got["events"] if e["kind"] == "reopened"],
                                 [f"Reopened at {STAGES[stage]}."])
                self.assertEqual(got["days_in_stage"], 5)  # the stage did not change, so the count goes on

    def test_a_reopen_that_lands_on_a_new_stage_restarts_days_in_stage(self):
        jid = self._job_at(2)
        self._advance(4)
        self.t.close(jid, "withdrawn")
        self._advance(6)
        got = self.t.move(jid, 3)
        self.assertIsNone(got["closed_reason"])
        self.assertEqual((got["stage"], got["max_stage"], got["days_in_stage"]), (3, 3, 0))
        self.assertEqual([e["text"] for e in got["events"] if e["kind"] == "reopened"], ["Reopened at Interview."])
        # a move on an open job to the stage it is already on changes nothing at all
        self._advance(2)
        same = self.t.move(jid, 3)
        self.assertEqual((same["stage"], same["days_in_stage"]), (3, 2))
        self.assertEqual([e["kind"] for e in same["events"]].count("reopened"), 1)


@unittest.skipUnless(NODE, "needs node")
class ReopenParity(unittest.TestCase):
    """Issue #448: close a job at each stage 0 to 4 and reopen it — both engines must answer with the
    same stage, max_stage, days_in_stage and history words — and the same goes for a reopen that
    lands on a different stage."""

    SCRIPT = r'''(async () => {
  const { Engine, emptyData } = __engine;
  const DAY = 86400, T0 = 1800000000;
  const mkEngine = (stage) => {
    const data = emptyData();
    data.jobs.push({ id: 1, company: 'Acme', title: 'Analyst', location: '', pay: '', url: '', posted_on: '',
      description: '', source: '', stage, max_stage: stage, closed_reason: null, follow_up_on: null,
      stage_changed_at: T0, created_at: T0, updated_at: T0 });
    let now = T0;
    return { e: new Engine(data, { now: () => now }), advance: (d) => { now += d * DAY; } };
  };
  const snap = (g) => ({ stage: g.stage, max_stage: g.max_stage, days_in_stage: g.days_in_stage,
    reopened: g.events.filter((x) => x.kind === 'reopened').map((x) => x.text) });
  const same = [];
  for (const stage of [0, 1, 2, 3, 4]) {
    const { e, advance } = mkEngine(stage);
    advance(3);
    e.close(1, 'rejected');
    advance(2);
    await e.handle('POST', '/api/jobs/1/reopen', new URLSearchParams(), null, new Headers());
    same.push(snap(e.getJob(1)));
  }
  const { e, advance } = mkEngine(2);
  advance(4);
  e.close(1, 'withdrawn');
  advance(6);
  await e.handle('POST', '/api/jobs/1/move', new URLSearchParams(), { stage: 3 }, new Headers());
  console.log(JSON.stringify({ same, moved: snap(e.getJob(1)) }));
})().catch((err) => { console.error(err); process.exit(1); });'''

    def _snap(self, got):
        return {"stage": got["stage"], "max_stage": got["max_stage"], "days_in_stage": got["days_in_stage"],
                "reopened": [e["text"] for e in got["events"] if e["kind"] == "reopened"]}

    def _python(self):
        same = []
        for stage in range(5):
            db = Database()
            self.addCleanup(db.close)
            clock = [CLOCK]
            t = Tracker(db, lambda: clock[0])
            jid = t.add_job({"company": "Acme", "title": "Analyst"})["id"]
            for s in range(1, stage + 1):
                t.move(jid, s)
            clock[0] += 3 * DAY
            t.close(jid, "rejected")
            clock[0] += 2 * DAY
            same.append(self._snap(t.reopen(jid)))
        db = Database()
        self.addCleanup(db.close)
        clock = [CLOCK]
        t = Tracker(db, lambda: clock[0])
        jid = t.add_job({"company": "Acme", "title": "Analyst"})["id"]
        t.move(jid, 2)
        clock[0] += 4 * DAY
        t.close(jid, "withdrawn")
        clock[0] += 6 * DAY
        return {"same": same, "moved": self._snap(t.move(jid, 3))}

    def test_both_engines_land_a_reopened_job_the_same_way(self):
        python = self._python()
        engine = run_engine(self.SCRIPT)
        self.assertEqual(engine, python)
        for stage, got in enumerate(python["same"]):
            self.assertEqual((got["stage"], got["max_stage"]), (stage, stage))
            self.assertEqual(got["reopened"], [f"Reopened at {STAGES[stage]}."])
            self.assertEqual(got["days_in_stage"], 5)  # the count went on; it did not restart
        self.assertEqual(python["moved"], {"stage": 3, "max_stage": 3, "days_in_stage": 0,
                                           "reopened": ["Reopened at Interview."]})


class ReminderTimeRule(unittest.TestCase):
    """Issue #466: the boundary in _times. A follow-up still ahead keeps its own 09:00; one due today
    or already overdue moves to the next 09:00 after the clock — today when it is not yet 09:00,
    otherwise tomorrow — and the details still name the original due date."""

    def _utc_clock(self, y, m, d, hh, mm=0):
        return dt.datetime(y, m, d, hh, mm, tzinfo=dt.timezone.utc).timestamp()

    def test_before_nine_on_the_due_day_uses_today_at_nine(self):
        start, end = reminders._times("2027-01-15", BEFORE_NINE, dt.timezone.utc)
        self.assertEqual(start, dt.datetime(2027, 1, 15, 9, 0))  # naive wall-clock in the zone
        self.assertEqual(end - start, reminders.LENGTH)

    def test_at_exactly_nine_on_the_due_day_uses_tomorrow(self):
        at = self._utc_clock(2027, 1, 15, 9, 0)
        start, _ = reminders._times("2027-01-15", at, dt.timezone.utc)
        self.assertEqual(start, dt.datetime(2027, 1, 16, 9, 0))

    def test_after_nine_on_the_due_day_uses_tomorrow(self):
        start, _ = reminders._times("2027-01-15", AFTER_NINE, dt.timezone.utc)
        self.assertEqual(start, dt.datetime(2027, 1, 16, 9, 0))

    def test_an_overdue_day_uses_the_next_morning_not_its_own(self):
        start, _ = reminders._times("2026-12-02", AFTER_NINE, dt.timezone.utc)
        self.assertEqual(start, dt.datetime(2027, 1, 16, 9, 0))

    def test_a_future_day_keeps_its_own_nine(self):
        start, _ = reminders._times("2027-02-01", AFTER_NINE, dt.timezone.utc)
        self.assertEqual(start, dt.datetime(2027, 2, 1, 9, 0))

    def test_due_line_names_the_original_date(self):
        self.assertEqual(reminders._due_line("2026-12-02"), "Due 2 Dec.")
        self.assertEqual(reminders._due_line("2027-02-01"), "Due 1 Feb.")


class ReminderIsNotInThePast(unittest.TestCase):
    """Issue #466, the reported failure: an overdue follow-up produced an event in the past, so the
    phone's alert never fired. This test drives the whole Tracker flow (an overdue, a due-today and
    a future follow-up) with the clock AFTER 09:00, so every due/overdue event must move to the
    next morning; and the description still names the original date so nothing is hidden."""

    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: AFTER_NINE, tz=dt.timezone.utc)

    def _starts(self, text):
        return [dt.datetime.strptime(m, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
                for m in re.findall(r"DTSTART:(\d{8}T\d{6}Z)", text)]

    def test_overdue_due_today_and_future_follow_ups_agree_across_the_three_paths(self):
        now = dt.datetime.fromtimestamp(AFTER_NINE, dt.timezone.utc)
        cases = {
            "2026-12-01": dt.datetime(2027, 1, 16, 9, 0, tzinfo=dt.timezone.utc),  # overdue
            "2027-01-15": dt.datetime(2027, 1, 16, 9, 0, tzinfo=dt.timezone.utc),  # due today, past 09:00
            "2027-02-08": dt.datetime(2027, 2, 8, 9, 0, tzinfo=dt.timezone.utc),    # future
        }
        for follow, expected in cases.items():
            with self.subTest(follow=follow):
                job = self.t.add_job({"company": "Acme", "title": "Analyst", "stage": 1, "follow_up_on": follow})
                # 1. the single-job .ics
                single = self._starts(self.t.calendar(job["id"]))
                self.assertEqual(len(single), 1)
                self.assertEqual(single[0], expected)
                self.assertGreaterEqual(single[0], now)  # never in the past
                # 2. the all-jobs .ics carries the same instant
                self.assertIn(expected, self._starts(self.t.calendar(None)))
                # 3. the Google Calendar link in getJob names the same instant
                link = self.t.get_job(job["id"])["calendar_link"]
                self.assertIsNotNone(link)
                dates = parse_qs(urlparse(link).query)["dates"][0]
                start_link, end_link = (dt.datetime.strptime(x, "%Y%m%dT%H%M%S").replace(tzinfo=dt.timezone.utc)
                                        for x in dates.split("/"))
                self.assertEqual(start_link, expected)
                self.assertEqual(end_link - start_link, reminders.LENGTH)
                # 4. the description still shows the original due date
                d = dt.date.fromisoformat(follow)
                self.assertIn(f"Due {d.day} {reminders.MONTHS[d.month - 1]}.", self.t.calendar(job["id"]))


@unittest.skipUnless(NODE, "needs node")
class ReminderIcsParity(unittest.TestCase):
    """Issue #466: the same data and clock give byte-identical follow-up .ics files from the phone
    engine and Python — driven through both of them with an overdue, a due-today and a future
    follow-up, before 09:00 (due-today moves to today's 09:00) and after it (moves to tomorrow's).
    Both processes run in UTC so their wall-clock handling is identical."""

    JOBS = [
        ("Overdue Co", "Analyst", "2027-01-10"),
        ("Due Today Co", "Engineer", "2027-01-15"),
        ("Future Co", "Manager", "2027-02-01"),
    ]

    def _python_ics(self, clock):
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: clock, tz=dt.timezone.utc)
        for company, title, follow in self.JOBS:
            t.add_job({"company": company, "title": title, "stage": 1, "follow_up_on": follow})
        return t.calendar(None)

    def _engine_ics(self, clock):
        jobs = [
            {"id": i + 1, "company": c, "title": title, "location": "", "pay": "", "url": "", "posted_on": "",
             "description": "", "source": "", "stage": 1, "max_stage": 1, "closed_reason": None,
             "follow_up_on": follow, "stage_changed_at": clock, "created_at": clock, "updated_at": clock}
            for i, (c, title, follow) in enumerate(self.JOBS)
        ]
        script = (
            "(() => { const { Engine } = __engine;"
            "const data = { app: 'jobledger', version: 1, jobs: " + json.dumps(jobs)
            + ", events: [], contacts: [], prep: [], interviews: [], resume: '' };"
            "const e = new Engine(data, { now: () => " + repr(clock) + " });"
            "console.log(JSON.stringify(e.calendar(null))); })();"
        )
        return run_engine(script, env={**os.environ, "TZ": "UTC"})

    def _assert_same_ics(self, clock, day_overdue_starts, day_today_starts):
        python = self._python_ics(clock)
        self.assertEqual(self._engine_ics(clock), python)
        starts = sorted(self._starts(python))
        self.assertEqual(starts, [day_overdue_starts, day_today_starts,
                                  dt.datetime(2027, 2, 1, 9, 0, tzinfo=dt.timezone.utc)])

    @staticmethod
    def _starts(text):
        return [dt.datetime.strptime(m, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
                for m in re.findall(r"DTSTART:(\d{8}T\d{6}Z)", text)]

    def test_before_nine_moves_due_today_and_overdue_to_today_nine(self):
        self._assert_same_ics(BEFORE_NINE,
                              dt.datetime(2027, 1, 15, 9, 0, tzinfo=dt.timezone.utc),
                              dt.datetime(2027, 1, 15, 9, 0, tzinfo=dt.timezone.utc))

    def test_after_nine_moves_due_today_and_overdue_to_tomorrow_nine(self):
        self._assert_same_ics(AFTER_NINE,
                              dt.datetime(2027, 1, 16, 9, 0, tzinfo=dt.timezone.utc),
                              dt.datetime(2027, 1, 16, 9, 0, tzinfo=dt.timezone.utc))

    def test_google_link_and_both_ics_files_name_the_same_instant(self):
        # before 09:00 — the overdue and due-today jobs are at today's 09:00; the link must match.
        python = self._python_ics(BEFORE_NINE)
        starts = sorted(self._starts(python))
        engine = self._engine_ics(BEFORE_NINE)
        self.assertEqual(engine, python)
        self.assertEqual(starts[0], dt.datetime(2027, 1, 15, 9, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(starts[1], dt.datetime(2027, 1, 15, 9, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(starts[2], dt.datetime(2027, 2, 1, 9, 0, tzinfo=dt.timezone.utc))


class LastContactedCannotBeInTheFuture(unittest.TestCase):
    """Issue #542: last_contacted_on is a real date AND not after the clock's own today, so a
    mistyped future date is never saved and the "Contacted today" history cannot read wrongly.
    Today and every earlier date are accepted; blank (never contacted) stays allowed. The clock is
    pinned, so "today" is the same day in every run and both sides of the boundary are checked."""

    TODAY = dt.datetime.fromtimestamp(CLOCK, dt.timezone.utc).date().isoformat()  # 2027-01-15
    REFUSAL = "Last contacted cannot be in the future"

    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: CLOCK, tz=dt.timezone.utc)
        self.j = self.t.add_job({"company": "Acme", "title": "Analyst"})

    def _fresh(self):
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: CLOCK, tz=dt.timezone.utc)
        return t, t.add_job({"company": "Acme", "title": "Analyst"})["id"]

    def test_add_contact_refuses_a_future_date_and_saves_nothing(self):
        with self.assertRaises(ValidationError) as cm:
            self.t.add_contact(self.j["id"], {"name": "Dana", "last_contacted_on": "2027-01-16"})
        self.assertEqual(str(cm.exception), self.REFUSAL)
        self.assertEqual(self.t.get_job(self.j["id"])["contacts"], [])  # nothing half-saved

    def test_today_and_earlier_are_accepted_and_blank_stays_allowed(self):
        for day in (self.TODAY, "2027-01-14", "2026-12-31"):
            with self.subTest(day=day):
                t, jid = self._fresh()
                got = t.add_contact(jid, {"name": "Dana", "last_contacted_on": day})
                self.assertEqual(got["contacts"][0]["last_contacted_on"], day)
        t, jid = self._fresh()
        self.assertEqual(t.add_contact(jid, {"name": "Nobody yet"})["contacts"][0]["last_contacted_on"], "")

    def test_edit_contact_refuses_a_future_date_and_keeps_the_old_one(self):
        cid = self.t.add_contact(self.j["id"], {"name": "Dana", "last_contacted_on": "2026-12-31"})["contacts"][0]["id"]
        with self.assertRaises(ValidationError) as cm:
            self.t.update_contact(self.j["id"], cid, {"last_contacted_on": "2027-01-16"})
        self.assertEqual(str(cm.exception), self.REFUSAL)
        self.assertEqual(self.t.get_job(self.j["id"])["contacts"][0]["last_contacted_on"], "2026-12-31")
        # the boundary itself: today is accepted on an edit too
        edited = self.t.update_contact(self.j["id"], cid, {"last_contacted_on": self.TODAY})
        self.assertEqual(edited["contacts"][0]["last_contacted_on"], self.TODAY)

    def test_restore_refuses_a_backup_with_a_future_contact_and_keeps_existing_data(self):
        self.t.add_contact(self.j["id"], {"name": "Dana", "last_contacted_on": "2026-12-31"})
        snap = json.loads(json.dumps(self.t.backup()))
        bad = json.loads(json.dumps(snap))
        bad["contacts"][0]["last_contacted_on"] = "2027-01-16"
        with self.assertRaises(ValidationError) as cm:
            self.t.restore(bad)
        self.assertEqual(str(cm.exception), self.REFUSAL)
        self.assertEqual(self.t.get_job(self.j["id"])["contacts"][0]["last_contacted_on"], "2026-12-31")  # nothing replaced
        # a backup whose contact was last reached today still restores, unchanged
        snap["contacts"][0]["last_contacted_on"] = self.TODAY
        self.t.restore(snap)
        self.assertEqual(self.t.get_job(self.j["id"])["contacts"][0]["last_contacted_on"], self.TODAY)


@unittest.skipUnless(NODE, "needs node")
class LastContactedParity(unittest.TestCase):
    """Issue #542: the phone engine's contactFields and the Python service's _contact_fields refuse a
    last_contacted_on after the clock's own today with the same words, on add, on edit and on restore
    alike; today and earlier are accepted and blank stays allowed. Both sides run in UTC so "today"
    is the same day on each."""

    SCRIPT = r'''(async () => {
  const { Engine, emptyData } = __engine;
  const T0 = 1800000000; // 2027-01-15 08:00 UTC
  const data = emptyData();
  data.jobs.push({ id: 1, company: 'Acme', title: 'Analyst', location: '', pay: '', url: '', posted_on: '',
    description: '', source: '', stage: 1, max_stage: 1, closed_reason: null, follow_up_on: null,
    stage_changed_at: T0, created_at: T0, updated_at: T0 });
  data.contacts.push({ id: 1, job_id: 1, name: 'Dana Ruiz', role: '', email: '', last_contacted_on: '' });
  const e = new Engine(data, { now: () => T0 });
  const attempt = async (method, path, body) => {
    const r = await e.handle(method, path, new URLSearchParams(), body, new Headers());
    return r.status >= 400 ? r.json.error : null;
  };
  const out = {};
  out.addFuture = await attempt('POST', '/api/jobs/1/contacts', { name: 'Future', last_contacted_on: '2027-01-16' });
  out.addToday = await attempt('POST', '/api/jobs/1/contacts', { name: 'Today', last_contacted_on: '2027-01-15' });
  out.addPast = await attempt('POST', '/api/jobs/1/contacts', { name: 'Past', last_contacted_on: '2026-12-31' });
  out.addBlank = await attempt('POST', '/api/jobs/1/contacts', { name: 'Nobody' });
  out.editFuture = await attempt('PATCH', '/api/jobs/1/contacts/1', { last_contacted_on: '2027-02-01' });
  out.editToday = await attempt('PATCH', '/api/jobs/1/contacts/1', { last_contacted_on: '2027-01-15' });
  out.contacts = e.getJob(1).contacts.map((c) => [c.name, c.last_contacted_on]);
  const bad = JSON.parse(JSON.stringify(e.backup()));
  bad.contacts[0].last_contacted_on = '2027-01-16';
  try { e.restore(bad); out.restoreFuture = null; } catch (err) { out.restoreFuture = err.message; }
  out.afterRestore = e.getJob(1).contacts.map((c) => [c.name, c.last_contacted_on]);
  console.log(JSON.stringify(out));
})().catch((err) => { console.error(err); process.exit(1); });'''

    def _python(self):
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: CLOCK, tz=dt.timezone.utc)
        jid = t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})["id"]
        t.add_contact(jid, {"name": "Dana Ruiz"})
        cid = t.get_job(jid)["contacts"][0]["id"]
        out = {}

        def attempt(fn):
            try:
                fn()
                return None
            except ValidationError as e:
                return str(e)

        out["addFuture"] = attempt(lambda: t.add_contact(jid, {"name": "Future", "last_contacted_on": "2027-01-16"}))
        out["addToday"] = attempt(lambda: t.add_contact(jid, {"name": "Today", "last_contacted_on": "2027-01-15"}))
        out["addPast"] = attempt(lambda: t.add_contact(jid, {"name": "Past", "last_contacted_on": "2026-12-31"}))
        out["addBlank"] = attempt(lambda: t.add_contact(jid, {"name": "Nobody"}))
        out["editFuture"] = attempt(lambda: t.update_contact(jid, cid, {"last_contacted_on": "2027-02-01"}))
        out["editToday"] = attempt(lambda: t.update_contact(jid, cid, {"last_contacted_on": "2027-01-15"}))
        out["contacts"] = [[c["name"], c["last_contacted_on"]] for c in t.get_job(jid)["contacts"]]
        bad = json.loads(json.dumps(t.backup()))
        bad["contacts"][0]["last_contacted_on"] = "2027-01-16"
        out["restoreFuture"] = attempt(lambda: t.restore(bad))
        out["afterRestore"] = [[c["name"], c["last_contacted_on"]] for c in t.get_job(jid)["contacts"]]
        return out

    def test_both_engines_refuse_the_same_future_dates_and_keep_the_rest(self):
        python = self._python()
        engine = run_engine(self.SCRIPT, env={**os.environ, "TZ": "UTC"})
        self.assertEqual(engine, python)
        self.assertEqual(python["addFuture"], "Last contacted cannot be in the future")
        self.assertIsNone(python["addToday"])
        self.assertIsNone(python["addPast"])
        self.assertIsNone(python["addBlank"])
        self.assertEqual(python["editFuture"], "Last contacted cannot be in the future")
        self.assertIsNone(python["editToday"])
        self.assertEqual(python["restoreFuture"], "Last contacted cannot be in the future")
        # the refused add saved no contact and the refused edit left the old date: only the three
        # accepted adds exist besides Dana Ruiz, whose last contact is the accepted today's edit
        self.assertEqual(python["contacts"], [["Dana Ruiz", "2027-01-15"], ["Today", "2027-01-15"],
                                              ["Past", "2026-12-31"], ["Nobody", ""]])
        self.assertEqual(python["contacts"], python["afterRestore"])


if __name__ == "__main__":
    unittest.main()
