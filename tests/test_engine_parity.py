"""Parity between the phone engine (src/engine/local.ts) and the Python service (jobledger/service.py):

* A stage value is a whole number from 0 to 4. Anything else — a string, a float, a boolean, a
  number past either end — is refused with the same words, whichever route carries it and whatever
  the job's status.
* The pulse's follow-ups due come out most overdue first: the day each came due (its own follow-up
  date, or the day the idle nudge fired), earliest first. A tie keeps the order the list came in.
* The pulse's by_source folds a source's spelling (trim, _search_fold) so 'LinkedIn', 'linkedin'
  and ' LINKEDIN ' are one row on both engines (Issue #540); blank sources still read "Not set"
  and it sorts last among equal counts.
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
* A stored day (follow_up_on, posted_on) is a real calendar day whose year is 2000-2100, so a typo
  like 2062-12-04 typed as 0026-12-04 is refused — with the field's own wording, on add, edit, CSV
  import and restore alike — instead of saved as overdue forever and written into a nonsense
  calendar event (Issue #541). Interviews already refuse years outside the same range.

* The Pulse's upcoming interviews are cut on wall-clock time in both engines: a window of N days ends at the same
  wall time N days on, and an interview is over at its wall-clock end, so a clock change never moves a cutoff by an hour
  (Issue #1164). Five edge cases around the cutoff and the end time, on 2027's clock-change days and an ordinary day.

* Editing a contact's email to one another contact on the same job uses is refused with the same
  words ("That email is already on <name>") in both engines, and the contact is left unchanged;
  keeping its own email or clearing it still goes through (Issue #483).

* The Pulse's one-sentence summary (week_line) is built from jobs the same way on both engines —
  jobs applied this week, jobs that moved to a later stage this week, interviews this week, and
  follow-ups now due — drops every zero count, and never shows a percentage (Issue #1285).

The TypeScript half is skipped when Node is not installed."""
import datetime as dt, json, os, re, shutil, subprocess, sys, unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo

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

# Issue #541: a stored day's year is 2000-2100. Both ends of the range are tested, and one day past
# each, so an off-by-one on either side shows up as a differing answer between the two engines.
DATE_BOUNDARY = ["1999-12-31", "2000-01-01", "2100-12-31", "2101-01-01"]
REFUSED_YEARS = ("1999-12-31", "2101-01-01")
ACCEPTED_YEARS = ("2000-01-01", "2100-12-31")
DATE_ROUTES = ("add", "edit", "import", "restore")
COLUMN_LABEL = {"follow_up_on": "Follow up on", "posted_on": "Posted on"}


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
class BoardViewScaling(unittest.TestCase):
    def test_list_jobs_reads_events_in_one_pass_for_many_jobs(self):
        out = run_engine(r'''const jobs = Array.from({length:300}, (_, n) => ({
id:n+1,company:`C${n}`,title:'Analyst',location:'',pay:'',url:'',posted_on:'',description:'',source:'',
stage:1,max_stage:1,closed_reason:null,follow_up_on:null,stage_changed_at:1800000000,created_at:1800000000,updated_at:1800000000}));
const events = Array.from({length:6000}, (_, n) => ({id:n+1,job_id:n%300+1,at:1800000000+n,kind:'note',text:'note'}));
let reads=0;
const countedEvents = new Proxy(events, { get(target, key, receiver) {
  if (key === Symbol.iterator) return function* () { for (const event of target) { reads++; yield event; } };
  return Reflect.get(target,key,receiver);
}});
const { Engine }=__engine;
const engine=new Engine({app:'jobledger',version:1,jobs,events:countedEvents,contacts:[],prep:[],interviews:[],resume:''},{now:()=>1800000000});
const listed=engine.listJobs(false);
console.log(JSON.stringify({jobs:listed.length,reads}));''')
        self.assertEqual(out, {"jobs": 300, "reads": 6000})

    def test_list_jobs_scans_interviews_once_even_when_no_job_has_an_upcoming_interview(self):
        out = run_engine(r'''const jobs = Array.from({length:300}, (_, n) => ({
id:n+1,company:`C${n}`,title:'Analyst',location:'',pay:'',url:'',posted_on:'',description:'',source:'',
stage:1,max_stage:1,closed_reason:null,follow_up_on:null,stage_changed_at:1800000000,created_at:1800000000,updated_at:1800000000}));
const interviews = Array.from({length:6000}, (_, n) => ({id:n+1,job_id:n%300+1,starts_at:'2020-01-01T09:00',minutes:30,label:'',place:''}));
let reads=0;
const countedInterviews = new Proxy(interviews, { get(target, key, receiver) {
  if (key === Symbol.iterator) return function* () { for (const interview of target) { reads++; yield interview; } };
  return Reflect.get(target,key,receiver);
}});
const { Engine }=__engine;
const engine=new Engine({app:'jobledger',version:1,jobs,events:[],contacts:[],prep:[],interviews:countedInterviews,resume:''},{now:()=>1800000000});
const listed=engine.listJobs(false);
console.log(JSON.stringify({jobs:listed.length,reads,next:listed.filter(j=>j.next_interview).length}));''')
        self.assertEqual(out, {"jobs": 300, "reads": 6000, "next": 0})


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

    def test_phone_engine_refuses_a_patch_to_another_contacts_email(self):
        got = run_engine(r'''(async()=>{
  const data = {app:'jobledger',version:1,jobs:[
{id:1,company:'A',title:'x',location:'',pay:'',url:'',posted_on:'',description:'',source:'',stage:0,max_stage:0,closed_reason:null,follow_up_on:null,stage_changed_at:1,created_at:1,updated_at:1}],events:[],contacts:[],prep:[],interviews:[],resume:''};
  const {Engine} = __engine;
  const e = new Engine(data, {now:()=>1800000000});
  const call = async (method, path, body) => { const r = await e.handle(method, path, new URLSearchParams(), body, new Headers()); return {status: r.status, json: r.json}; };
  await call('POST','/api/jobs/1/contacts',{name:'Dana Ruiz',email:'dana@example.com'});
  await call('POST','/api/jobs/1/contacts',{name:'Sam',email:'sam@example.com'});
  const refused = await call('PATCH','/api/jobs/1/contacts/2',{email:'  DANA@example.COM  '});
  const after = (await call('GET','/api/jobs/1',null)).json.contacts;
  const own = await call('PATCH','/api/jobs/1/contacts/1',{email:'DANA@example.com'});
  const cleared = await call('PATCH','/api/jobs/1/contacts/2',{email:''});
  console.log(JSON.stringify({refused, after, own, cleared}));
})();''')
        # a PATCH that would duplicate another contact's email is refused 400 with the Python words
        self.assertEqual(got["refused"]["status"], 400)
        self.assertEqual(got["refused"]["json"]["error"], "That email is already on Dana Ruiz")
        # and the contact is left exactly as it was
        self.assertEqual([c["email"] for c in got["after"]], ["dana@example.com", "sam@example.com"])
        # keeping the contact's own email (up to case), and clearing it, both still go through
        self.assertEqual(got["own"]["status"], 200)
        self.assertEqual(got["own"]["json"]["contacts"][0]["email"], "DANA@example.com")
        self.assertEqual(got["cleared"]["status"], 200)
        self.assertEqual(got["cleared"]["json"]["contacts"][1]["email"], "")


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
class BySourceGroupingParity(unittest.TestCase):
    """Issue #540: a source's spelling is folded for the pulse's by_source row, and both engines
    choose the same spelling and order. A blank source keeps reading "Not set" and still sorts
    last among equal counts."""

    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: CLOCK)

    def _python(self, sources):
        for n, source in enumerate(sources, start=1):
            self.t.add_job({"company": f"Co {n}", "title": "Analyst", "stage": 1, "source": source})
        return self.t.pulse()["by_source"]

    def _engine(self, sources):
        jobs = [
            {"id": n, "company": f"Co {n}", "title": "Analyst", "location": "", "pay": "", "url": "",
             "posted_on": "", "description": "", "source": source, "stage": 1, "max_stage": 1,
             "closed_reason": None, "follow_up_on": None, "stage_changed_at": CLOCK, "created_at": CLOCK, "updated_at": CLOCK}
            for n, source in enumerate(sources, start=1)
        ]
        events = [
            {"id": n, "job_id": n, "at": CLOCK, "kind": "created", "text": "Applied."}
            for n in range(1, len(sources) + 1)
        ]
        script = (
            "(() => { const { Engine } = __engine;"
            "const data = { app: 'jobledger', version: 1, jobs: " + json.dumps(jobs)
            + ", events: " + json.dumps(events) + ", contacts: [], prep: [], interviews: [], resume: '' };"
            "const e = new Engine(data, { now: () => " + repr(CLOCK) + " });"
            "console.log(JSON.stringify(e.pulse().by_source)); })();"
        )
        return run_engine(script)

    def _assert_same(self, sources):
        engine = self._engine(sources)
        python = self._python(sources)
        self.assertEqual(engine, python)
        return python

    def test_three_linkedin_spellings_give_one_row_on_both_engines(self):
        self.assertEqual(self._assert_same(["LinkedIn", "linkedin", " LINKEDIN "]),
                         [{"source": "LinkedIn", "applied": 3, "heard_back": 0}])

    def test_the_row_shows_the_most_used_spelling_with_earliest_id_breaking_a_tie(self):
        self.assertEqual(self._assert_same(["linkedin", "LINKEDIN", "LINKEDIN", "LinkedIn"]),
                         [{"source": "LINKEDIN", "applied": 4, "heard_back": 0}])

    def test_not_set_still_sorts_last_among_equal_counts(self):
        self.assertEqual(self._assert_same(["", "Zebra", "Alpha"]),
                         [{"source": "Alpha", "applied": 1, "heard_back": 0},
                          {"source": "Zebra", "applied": 1, "heard_back": 0},
                          {"source": "Not set", "applied": 1, "heard_back": 0}])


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


# Issue #1113: (starts_at, minutes, the naive dates the server writes, the same instants in UTC for a viewer in
# New York, which is UTC-5 in December). The first interview runs past midnight; the second is 600 minutes.
INTERVIEW_CASES = [
    ("2026-12-06T23:30", 90, "20261206T233000/20261207T010000", "20261207T043000Z/20261207T060000Z"),
    ("2026-12-06T09:00", 600, "20261206T090000/20261206T190000", "20261206T140000Z/20261207T000000Z"),
]
INTERVIEW_CLOCK = dt.datetime(2026, 12, 1, 12, tzinfo=dt.timezone.utc).timestamp()


@unittest.skipUnless(NODE, "needs node")
class InterviewLinkParity(unittest.TestCase):
    """Issue #1113: the interview's Google Calendar link and .ics event come out the same from the phone engine
    and from Python, and the phone's calLink (src/util.ts) turns both into the same UTC instants for the viewer.
    TZ is pinned to New York so the zone conversion is actually exercised."""

    JOB = {"id": 1, "company": "Acme", "title": "Analyst", "location": "", "pay": "", "url": "https://example.com/job",
           "posted_on": "", "description": "", "source": "", "stage": 1, "max_stage": 1, "closed_reason": None,
           "follow_up_on": None, "stage_changed_at": INTERVIEW_CLOCK, "created_at": INTERVIEW_CLOCK, "updated_at": INTERVIEW_CLOCK}

    def _python(self, starts_at, minutes):
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: INTERVIEW_CLOCK, tz=dt.timezone.utc)
        jid = t.add_job({"company": "Acme", "title": "Analyst", "stage": 1, "url": "https://example.com/job"})["id"]
        iv = t.add_interview(jid, {"starts_at": starts_at, "minutes": minutes, "label": "Final", "place": "Room 4"})["interviews"][0]
        return iv["calendar_link"], t.calendar(None, "America/New_York")

    def _engine(self, starts_at, minutes, python_link):
        iv = {"id": 1, "job_id": 1, "starts_at": starts_at, "minutes": minutes, "label": "Final", "place": "Room 4"}
        script = (
            "const { Engine } = __engine;"
            "const data = { app: 'jobledger', version: 1, jobs: " + json.dumps([self.JOB])
            + ", events: [], contacts: [], prep: [], interviews: " + json.dumps([iv]) + ", resume: '' };"
            "const e = new Engine(data, { now: () => " + repr(INTERVIEW_CLOCK) + " });"
            "const { calLink } = load(" + json.dumps(str(ROOT / "src/util.ts")) + ");"
            "const link = e.getJob(1).interviews[0].calendar_link;"
            "console.log(JSON.stringify({ link, phone: calLink(link), phonePython: calLink(" + json.dumps(python_link) + "),"
            " ics: e.calendar(null) }));"
        )
        return run_engine(script, env={**os.environ, "TZ": "America/New_York"})

    def test_both_engines_write_the_same_link_phone_link_and_event(self):
        for starts_at, minutes, naive, utc in INTERVIEW_CASES:
            with self.subTest(starts_at=starts_at, minutes=minutes):
                python_link, python_ics = self._python(starts_at, minutes)
                engine = self._engine(starts_at, minutes, python_link)
                self.assertEqual(engine["link"], python_link)
                self.assertEqual(parse_qs(urlparse(python_link).query)["dates"][0], naive)
                self.assertEqual(engine["phone"], engine["phonePython"])
                self.assertEqual(parse_qs(urlparse(engine["phone"]).query)["dates"][0], utc)
                self.assertEqual(engine["ics"], python_ics)


# Issue #1164: the Pulse's upcoming window. Both engines cut it on wall-clock time in New York: a window of
# N days ends at the same wall time N days on, and an interview is over when its wall-clock end has passed.
# The 2027 clock changes (spring forward Sun Mar 14 at 02:00, fall back Sun Nov 7 at 02:00) are run directly:
# a window that spans the change, and a clock placed after it so an interview that starts in the lost or
# repeated hour is judged. A January day is the ordinary control.
UPCOMING_TZ = ZoneInfo("America/New_York")


def NY(*wall):
    """A New York wall-clock time as an aware datetime, so .timestamp() is the real instant."""
    return dt.datetime(*wall, tzinfo=UPCOMING_TZ)


UPCOMING_SCENARIOS = [
    # (label, clock as New York wall time, window in days, extra interviews as (starts_at, minutes, in the window?))
    ("ordinary", NY(2027, 1, 15, 8, 0), 14, []),
    ("spring forward, clock before", NY(2027, 3, 14, 1, 0), 1, []),
    ("spring forward, clock after", NY(2027, 3, 14, 3, 0), 14, [("2027-03-14T01:30", 60, False)]),  # ends 02:30 wall, an hour before 03:00
    ("fall back, clock before", NY(2027, 11, 7, 0, 30), 1, []),
    ("fall back, clock after", NY(2027, 11, 7, 3, 0), 14, [("2027-11-07T01:30", 90, True)]),  # ends 03:00 wall, exactly now
]


@unittest.skipUnless(NODE, "needs node")
class UpcomingWindowParity(unittest.TestCase):
    """Both engines return the same upcoming interview ids, in the same order, for five edge cases around
    the window's cutoff and the interview's end time, with a different length on each. Each scenario is
    run on a clock-change day of 2027 (and on an ordinary day), with TZ pinned to New York on both sides."""

    JOB = {"id": 1, "company": "Acme", "title": "Analyst", "location": "", "pay": "", "url": "", "posted_on": "",
           "description": "", "source": "", "stage": 1, "max_stage": 1, "closed_reason": None, "follow_up_on": None,
           "stage_changed_at": 0, "created_at": 0, "updated_at": 0}

    def _python(self, clock, days, interviews):
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: clock.timestamp(), tz=UPCOMING_TZ)
        jid = t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})["id"]
        for label, starts_at, minutes in interviews:
            t.add_interview(jid, {"starts_at": starts_at, "minutes": minutes, "label": label})
        stored = t.get_job(jid)["interviews"]  # the rows both engines are handed, with the ids Python assigned
        return [i["id"] for i in t.upcoming_interviews(days=days)], {i["id"]: i["label"] for i in stored}, stored

    def _engine(self, clock, days, stored):
        rows = [{"id": i["id"], "job_id": 1, "starts_at": i["starts_at"], "minutes": i["minutes"], "label": i["label"], "place": ""}
                for i in stored]
        script = (
            "const { Engine } = __engine;"
            "const data = { app: 'jobledger', version: 1, jobs: " + json.dumps([self.JOB])
            + ", events: [], contacts: [], prep: [], interviews: " + json.dumps(rows) + ", resume: '' };"
            "const e = new Engine(data, { now: () => " + repr(clock.timestamp()) + " });"
            "console.log(JSON.stringify(e.upcoming(" + str(days) + ").map((i) => i.id)));"
        )
        return run_engine(script, env={**os.environ, "TZ": "America/New_York"})

    def test_both_engines_return_the_same_ids_in_the_same_order(self):
        for label, clock, days, extra in UPCOMING_SCENARIOS:
            with self.subTest(scenario=label):
                cutoff = clock + dt.timedelta(days=days)
                fmt = lambda d: d.strftime("%Y-%m-%dT%H:%M")
                # The five edge cases: starts on the cutoff, one minute past it, ends exactly now, ended one
                # minute before now, and a long one still running. Minute lengths: 30, 15, 45, 60, 600.
                interviews = [
                    ("on the cutoff", fmt(cutoff), 30),
                    ("one minute past the cutoff", fmt(cutoff + dt.timedelta(minutes=1)), 15),
                    ("ends exactly now", fmt(clock - dt.timedelta(minutes=45)), 45),
                    ("ended a minute before now", fmt(clock - dt.timedelta(minutes=61)), 60),
                    ("still running", fmt(clock - dt.timedelta(hours=2)), 600),
                ] + [(f"transition {n}", s, m) for n, (s, m, _) in enumerate(extra)]
                expect_in = {"on the cutoff", "ends exactly now", "still running"} | {f"transition {n}" for n, (_, _, inside) in enumerate(extra) if inside}
                python_ids, names, stored = self._python(clock, days, interviews)
                self.assertEqual(sorted(names[i] for i in python_ids), sorted(expect_in))
                engine_ids = self._engine(clock, days, stored)
                self.assertEqual(engine_ids, python_ids)


class DateYearMixin:
    """Issue #541's four routes (add, edit, CSV import, restore), driven the same way on each engine,
    so the answers can be compared as plain data. 'ok' means the value went through; anything else
    is the error message the person would read."""

    def _fresh(self):
        db = Database()
        self.addCleanup(db.close)
        return Tracker(db, lambda: CLOCK)

    def _result(self, fn):
        try:
            fn()
            return "ok"
        except ValidationError as e:
            return str(e)

    @staticmethod
    def _backup(field, value):
        """A one-job backup in the app's own shape, with one date cell set to `value`."""
        job = {"id": 1, "company": "Acme", "title": "Analyst", "location": "", "pay": "", "url": "",
               "posted_on": "", "description": "", "source": "", "stage": 0, "max_stage": 0,
               "closed_reason": None, "follow_up_on": None,
               "stage_changed_at": CLOCK, "created_at": CLOCK, "updated_at": CLOCK}
        job[field] = value
        return {"app": "jobledger", "version": 1, "resume": "", "events": [], "jobs": [job]}

    def _python_probes(self):
        out = {}
        for field in ("follow_up_on", "posted_on"):
            for value in DATE_BOUNDARY:
                rec = {}
                t = self._fresh()
                rec["add"] = self._result(lambda t=t, f=field, v=value: t.add_job({"company": "Acme", "title": "Analyst", f: v}))
                t = self._fresh()
                jid = t.add_job({"company": "Acme", "title": "Analyst"})["id"]
                rec["edit"] = self._result(lambda t=t, j=jid, f=field, v=value: t.update_job(j, {f: v}))
                t = self._fresh()
                rec["import"] = self._result(lambda t=t, f=field, v=value: t.import_csv(f"company,title,{f}\nAcme,Analyst,{v}\n"))
                t = self._fresh()
                snap = self._backup(field, value)
                rec["restore"] = self._result(lambda t=t, s=snap: t.restore(s))
                out[f"{field}|{value}"] = rec
        return out


class DateYearBoundary(DateYearMixin, unittest.TestCase):
    """Issue #541: follow_up_on and posted_on are real days whose year is 2000-2100. The service
    refuses 1999-12-31 and 2101-01-01 on add, edit, CSV import and restore with the field's own
    wording, and takes 2000-01-01 and 2100-12-31."""

    def test_every_route_refuses_a_year_outside_2000_to_2100(self):
        probes = self._python_probes()
        for field, message in (("follow_up_on", "follow_up_on must be a date like 2026-10-24"),
                               ("posted_on", "posted_on must be a date like 2026-10-24")):
            for value in REFUSED_YEARS:
                rec = probes[f"{field}|{value}"]
                for route in ("add", "edit", "restore"):
                    self.assertEqual(rec[route], message, (field, value, route))
                self.assertEqual(rec["import"], f"Row 2: {COLUMN_LABEL[field]} must be a date like 2026-10-24",
                                 (field, value, "import"))
            for value in ACCEPTED_YEARS:
                for route in DATE_ROUTES:
                    self.assertEqual(probes[f"{field}|{value}"][route], "ok", (field, value, route))

    def test_the_items_own_typo_is_refused(self):
        # 2062-12-04 mistyped as 0026-12-04 used to be saved, show as overdue forever and write a
        # nonsense calendar event. A refused edit now leaves the job exactly as it was.
        t = self._fresh()
        jid = t.add_job({"company": "Acme", "title": "Analyst", "posted_on": "2026-10-24",
                         "follow_up_on": "2026-11-01"})["id"]
        for field, message in (("follow_up_on", "follow_up_on must be a date like 2026-10-24"),
                               ("posted_on", "posted_on must be a date like 2026-10-24")):
            with self.assertRaises(ValidationError) as ctx:
                t.update_job(jid, {field: "0026-12-04"})
            self.assertEqual(str(ctx.exception), message)  # same words each field uses today
        got = t.get_job(jid)
        self.assertEqual((got["follow_up_on"], got["posted_on"]), ("2026-11-01", "2026-10-24"))
        self.assertEqual([e["kind"] for e in got["events"]], ["created"])  # no follow-up line was written


@unittest.skipUnless(NODE, "needs node")
class DateYearBoundaryParity(DateYearMixin, unittest.TestCase):
    """Issue #541: the phone Engine answers its four routes for the same days exactly as the service
    does — the accept/refuse boundary at 2000-01-01 and 2100-12-31, the refusal just outside it at
    1999-12-31 and 2101-01-01, and the very same wording in every case."""

    SCRIPT = r'''(async () => {
  const { Engine, emptyData } = __engine;
  const T0 = 1800000000, ok = 'ok';
  const err = (r) => (r.json && r.json.error) || `status ${r.status}`;
  const call = (e, method, path, body) => e.handle(method, path, new URLSearchParams(), body === undefined ? null : body, new Headers());
  const backup = (field, value) => ({ app: 'jobledger', version: 1, resume: '', events: [], jobs: [{
    id: 1, company: 'Acme', title: 'Analyst', location: '', pay: '', url: '', posted_on: '',
    description: '', source: '', stage: 0, max_stage: 0, closed_reason: null, follow_up_on: null,
    stage_changed_at: T0, created_at: T0, updated_at: T0, [field]: value }] });
  const probe = async (field, value) => {
    const out = {};
    let e = new Engine(emptyData(), { now: () => T0 });
    let r = await call(e, 'POST', '/api/jobs', { company: 'Acme', title: 'Analyst', [field]: value });
    out.add = r.status === 201 ? ok : err(r);
    e = new Engine(emptyData(), { now: () => T0 });
    const created = (await call(e, 'POST', '/api/jobs', { company: 'Acme', title: 'Analyst' })).json;
    r = await call(e, 'PATCH', `/api/jobs/${created.id}`, { [field]: value });
    out.edit = r.status === 200 ? ok : err(r);
    e = new Engine(emptyData(), { now: () => T0 });
    r = await call(e, 'POST', '/api/import', { csv: `company,title,${field}\nAcme,Analyst,${value}\n` });
    out.import = r.status === 201 ? ok : err(r);
    e = new Engine(emptyData(), { now: () => T0 });
    r = await call(e, 'POST', '/api/restore', backup(field, value));
    out.restore = r.status === 200 ? ok : err(r);
    return out;
  };
  const results = {};
  for (const field of ['follow_up_on', 'posted_on'])
    for (const value of ['1999-12-31', '2000-01-01', '2100-12-31', '2101-01-01'])
      results[`${field}|${value}`] = await probe(field, value);
  console.log(JSON.stringify(results));
})().catch((e) => { console.error(e); process.exit(1); });'''

    def test_both_engines_hold_the_same_2000_to_2100_boundary(self):
        python = self._python_probes()
        engine = run_engine(self.SCRIPT)
        self.assertEqual(engine, python)
        # and the item's boundary in its own words, so two engines drifting the same way still fails
        for field in ("follow_up_on", "posted_on"):
            for value in REFUSED_YEARS:
                for route in DATE_ROUTES:
                    self.assertNotEqual(python[f"{field}|{value}"][route], "ok", (field, value, route))
            for value in ACCEPTED_YEARS:
                for route in DATE_ROUTES:
                    self.assertEqual(python[f"{field}|{value}"][route], "ok", (field, value, route))


@unittest.skipUnless(NODE, "needs node")
class DownloadNamesParity(unittest.TestCase):
    """Issue #1041: the phone engine names each download the way the server does — the local day it was
    made, the job count for the backup and spreadsheet, the job id for one follow-up — with a type that
    matches the file. Both run in UTC, on the clock the other parity tests pin."""

    def test_phone_engine_download_names_match_the_server_names(self):
        script = r'''
const e = new __engine.Engine(__engine.emptyData(), { now: () => 1800000000 });
(async () => {
  const at = new URLSearchParams(), h = new Headers();
  const made = await e.handle('POST', '/api/jobs', at, { company: 'Globex', title: 'Clerk', stage: 1 }, h);
  const id = made.json.id;
  const names = {};
  for (const p of ['/api/export.csv', '/api/backup', '/api/calendar.ics', `/api/jobs/${id}/calendar.ics`]) {
    const r = await e.handle('GET', p, at, null, h);
    names[p] = { filename: r.filename, type: r.type };
  }
  console.log(JSON.stringify({ id, names }));
})();
'''
        out = run_engine(script, env={**os.environ, "TZ": "UTC"})
        day = "2027-01-15"  # 1800000000 is 08:00 UTC that day
        self.assertEqual(out["names"]["/api/export.csv"], {"filename": f"jobledger-export-{day}-1job.csv", "type": "text/csv"})
        self.assertEqual(out["names"]["/api/backup"], {"filename": f"jobledger-backup-{day}-1job.json", "type": "application/json"})
        self.assertEqual(out["names"]["/api/calendar.ics"], {"filename": f"jobledger-follow-ups-{day}.ics", "type": "text/calendar"})
        self.assertEqual(out["names"][f"/api/jobs/{out['id']}/calendar.ics"],
                         {"filename": f"jobledger-follow-up-{out['id']}-{day}.ics", "type": "text/calendar"})


class CalendarUidParity(unittest.TestCase):
    """Calendar UIDs are the stable keys a calendar app uses to update an event on re-import instead of
    adding a copy. Both engines must write the same UID lines for an unchanged board, export after
    export, and no UID may carry personal text (company, title) or a random or time-based part."""

    JOB_PATTERN = re.compile(r"^UID:jobledger-(job|interview)-\d+@jobledger\.local$")
    PERSONAL = ("secret", "hidden", "pilot", "panel")  # the company, title and interview label below
    # Job 1 has a follow-up; job 2 has only an interview (so it is in the calendar through its interview).
    JOBS = [("Secret Co", "Pilot Tester", "2027-01-20"), ("Hidden Ltd", "Analyst", None)]
    INTERVIEW = {"starts_at": "2027-02-01T14:30", "minutes": 60, "label": "Panel", "place": ""}

    @staticmethod
    def _uids(text):
        return [line for line in text.split("\r\n") if line.startswith("UID:")]

    def _python_exports(self, clock):
        db = Database()
        self.addCleanup(db.close)
        now = [clock]
        t = Tracker(db, lambda: now[0], tz=dt.timezone.utc)
        for company, title, follow in self.JOBS:
            t.add_job({"company": company, "title": title, "stage": 1, "follow_up_on": follow})
        t.add_interview(2, self.INTERVIEW)
        first = t.calendar(None)
        now[0] = clock + 3 * 3600  # a later export of the same, unchanged board
        return first, t.calendar(None)

    def _engine_exports(self, clock):
        jobs = [
            {"id": i + 1, "company": c, "title": title, "location": "", "pay": "", "url": "", "posted_on": "",
             "description": "", "source": "", "stage": 1, "max_stage": 1, "closed_reason": None,
             "follow_up_on": follow, "stage_changed_at": clock, "created_at": clock, "updated_at": clock}
            for i, (c, title, follow) in enumerate(self.JOBS)
        ]
        interviews = [{"id": 1, "job_id": 2, **self.INTERVIEW}]
        script = (
            "(() => { const { Engine } = __engine;"
            "const data = { app: 'jobledger', version: 1, jobs: " + json.dumps(jobs)
            + ", events: [], contacts: [], prep: [], interviews: " + json.dumps(interviews) + ", resume: '' };"
            "let clock = " + repr(clock) + ";"
            "const e = new Engine(data, { now: () => clock });"
            "const first = e.calendar(null);"
            "clock += 3 * 3600;"
            "const second = e.calendar(null);"
            "console.log(JSON.stringify({ first, second })); })();"
        )
        out = run_engine(script, env={**os.environ, "TZ": "UTC"})
        return out["first"], out["second"]

    def test_unchanged_board_exports_the_same_uids_on_both_engines_every_time(self):
        py_first, py_second = self._python_exports(CLOCK)
        eng_first, eng_second = self._engine_exports(CLOCK)
        py_uids = self._uids(py_first)
        self.assertEqual(py_uids, self._uids(py_second), "Python re-export changed a UID")
        self.assertEqual(self._uids(eng_first), self._uids(eng_second), "phone re-export changed a UID")
        self.assertEqual(self._uids(eng_first), py_uids, "phone and Python UIDs differ")
        self.assertEqual(py_uids, ["UID:jobledger-job-1@jobledger.local", "UID:jobledger-interview-1@jobledger.local"])

    def test_job_and_interview_uids_differ(self):
        uids = self._uids(self._python_exports(CLOCK)[0])
        self.assertEqual(len(uids), 2)
        self.assertNotEqual(uids[0], uids[1])
        self.assertTrue(uids[0].startswith("UID:jobledger-job-") and uids[1].startswith("UID:jobledger-interview-"))

    def test_no_uid_carries_personal_text_or_a_random_or_time_part(self):
        python = self._uids(self._python_exports(CLOCK)[0]) + self._uids(self._python_exports(CLOCK)[1])
        phone = self._uids(self._engine_exports(CLOCK)[0])
        for uid in python + phone:
            with self.subTest(uid=uid):
                self.assertRegex(uid, self.JOB_PATTERN)
                for word in self.PERSONAL:
                    self.assertNotIn(word, uid.lower())


# Issue #1285: the Pulse's one-sentence summary. Both engines must build it from the same fixed clock
# and a small board — the counts come from jobs (applied this week, moved forward, interviews this week,
# follow-ups now due), zero counts are dropped from the sentence, and there is never a percentage.
WEEK_LINE_CLOCK = 1_800_000_000.0  # 2027-01-15 08:00 UTC, a Friday; the week runs Mon 2027-01-11 .. Sun 2027-01-17
WEEK_LINE_TZ = dt.timezone.utc  # pinned on both sides so "this week" lands on the same Monday


def _ts(*args):
    return dt.datetime(*args, tzinfo=dt.timezone.utc).timestamp()


def _week_job(jid, *, stage=0, created, max_stage=None, follow=None, stage_changed=None):
    """A job in a backup's own shape, with source/applied_on defaulted by restore on both engines."""
    return {
        "id": jid, "company": f"Co {jid}", "title": "Analyst", "location": "", "pay": "", "url": "",
        "posted_on": "", "description": "",
        "stage": stage, "max_stage": stage if max_stage is None else max_stage,
        "closed_reason": None, "follow_up_on": follow,
        "stage_changed_at": created if stage_changed is None else stage_changed,
        "created_at": created, "updated_at": created,
    }


def _week_backup():
    """A small board with one job per kind of activity the summary counts.

    Job 1 was applied to this week. Job 2 was applied to last week and moved to a later stage this
    week. Job 3 has an interview scheduled this week. Job 4 has a follow-up date that is now due.
    Backups carry their own event times, so the summary is exercised over a fixed, hand-picked
    history instead of one the clock invents on the fly."""
    this_week = _ts(2027, 1, 12, 12)   # Tue 2027-01-12 12:00 UTC — this week
    last_week = _ts(2027, 1, 5, 12)    # Tue 2027-01-05 12:00 UTC — the week before
    return {
        "app": "jobledger", "version": 1, "resume": "", "contacts": [], "prep": [],
        "jobs": [
            _week_job(1, stage=1, created=this_week),
            _week_job(2, stage=2, max_stage=2, created=last_week, stage_changed=this_week),
            _week_job(3, stage=2, max_stage=2, created=last_week),
            _week_job(4, stage=1, created=last_week, follow="2027-01-10"),
        ],
        "events": [
            {"id": 1, "job_id": 1, "at": this_week, "kind": "created", "text": "Applied."},
            {"id": 2, "job_id": 2, "at": last_week, "kind": "created", "text": "Applied."},
            {"id": 3, "job_id": 2, "at": this_week, "kind": "stage", "text": "Moved from Applied to Screen."},
            {"id": 4, "job_id": 3, "at": last_week, "kind": "created", "text": "Applied."},
            {"id": 5, "job_id": 4, "at": last_week, "kind": "created", "text": "Applied."},
        ],
        "interviews": [
            {"id": 1, "job_id": 3, "starts_at": "2027-01-13T10:00", "minutes": 60, "label": "Final", "place": ""},
        ],
    }


def _two_applications_backup():
    """A second week's board: two applications and two interviews this week, nothing else, so the
    summary reads "2 applied, 2 interviews" with no other count in it."""
    this_week = _ts(2027, 1, 12, 12)
    return {
        "app": "jobledger", "version": 1, "resume": "", "contacts": [], "prep": [],
        "jobs": [_week_job(1, stage=1, created=this_week), _week_job(2, stage=1, created=this_week)],
        "events": [
            {"id": 1, "job_id": 1, "at": this_week, "kind": "created", "text": "Applied."},
            {"id": 2, "job_id": 2, "at": this_week, "kind": "created", "text": "Applied."},
        ],
        "interviews": [
            {"id": 1, "job_id": 1, "starts_at": "2027-01-14T10:00", "minutes": 60, "label": "Screen", "place": ""},
            {"id": 2, "job_id": 2, "starts_at": "2027-01-14T14:00", "minutes": 45, "label": "Screen", "place": ""},
        ],
    }


def _empty_backup():
    return {"app": "jobledger", "version": 1, "resume": "", "contacts": [], "prep": [],
            "jobs": [], "events": [], "interviews": []}


class WeekLine(unittest.TestCase):
    """Issue #1285: the Pulse's one-sentence summary reads out of jobs, drops zero counts, and never
    shows a percentage. Tested on the service with a clock pinned to 2027-01-15 (a Friday); the engine
    twin below requires the same words on the same board."""

    def _python(self, backup):
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: WEEK_LINE_CLOCK, tz=WEEK_LINE_TZ)
        t.restore(backup)
        return t.pulse()["week_line"]

    def test_a_quiet_board_reads_nothing_yet_this_week(self):
        self.assertEqual(self._python(_empty_backup()), "Nothing yet this week.")

    def test_each_count_that_is_not_zero_is_named_and_the_rest_are_dropped(self):
        line = self._python(_week_backup())
        self.assertEqual(line, "This week: 1 applied, 1 moved forward, 1 interview, 1 follow-up due.")
        # A percentage of one is meaningless, and the summary never shows one (Issue #1285)
        self.assertNotIn("%", line)

    def test_bigger_counts_pluralise_the_nouns_that_take_an_s(self):
        line = self._python(_two_applications_backup())
        self.assertEqual(line, "This week: 2 applied, 2 interviews.")
        # Neither of those two counts is zero here, and the ones that are zero are dropped
        self.assertNotIn("follow-up", line)
        self.assertNotIn("moved forward", line)


@unittest.skipUnless(NODE, "needs node")
class WeekLineParity(unittest.TestCase):
    """Issue #1285: the phone engine and the service build the same sentence from the same board and
    the same clock — words, order, pluralisation and the zero-count drop all come out identically."""

    def _engine(self, backup):
        script = (
            "(() => { const { Engine } = __engine;"
            "const data = " + json.dumps(backup)
            + "; const e = new Engine(data, { now: () => " + repr(WEEK_LINE_CLOCK) + " });"
            "console.log(JSON.stringify(e.pulse().week_line)); })();"
        )
        return run_engine(script, env={**os.environ, "TZ": "UTC"})

    def _python(self, backup):
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: WEEK_LINE_CLOCK, tz=WEEK_LINE_TZ)
        t.restore(backup)
        return t.pulse()["week_line"]

    def test_both_engines_build_the_same_sentence_on_a_small_board(self):
        backup = _week_backup()
        engine = self._engine(backup)
        self.assertEqual(engine, self._python(backup))
        self.assertEqual(engine, "This week: 1 applied, 1 moved forward, 1 interview, 1 follow-up due.")

    def test_both_engines_drop_zero_counts_and_show_no_percentage(self):
        for backup in (_empty_backup(), _two_applications_backup()):
            with self.subTest(jobs=len(backup["jobs"])):
                engine = self._engine(backup)
                self.assertEqual(engine, self._python(backup))
                self.assertNotIn("%", engine)
        self.assertEqual(self._engine(_empty_backup()), "Nothing yet this week.")


if __name__ == "__main__":
    unittest.main()
