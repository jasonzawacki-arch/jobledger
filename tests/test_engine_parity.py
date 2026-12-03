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
* A whole backup survives a restore with every collection populated: several jobs open and closed,
  two contacts on one, a checklist with done and undone items and a gap in its positions, interviews
  past and future, notes and a resume. Backup -> restore -> backup gives back equal records (child
  ids are renumbered; order and content must match) in the Python service and in the phone engine,
  and each engine restores a backup the other made (Issue #425).

The TypeScript half is skipped when Node is not installed."""
import datetime as dt, json, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_engine_parity.py` runs like `unittest discover`
from jobledger.db import Database  # noqa: E402
from jobledger.reminders import _posting_line  # noqa: E402
from jobledger.service import CLOSED_EVENT_TEXT, DAY, Tracker, ValidationError  # noqa: E402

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


# ---------- the whole-data round trip (Issue #425)
#
# One fixture with every record kind the app can hold, built the way a person builds it — add, move,
# close, note, contact, checklist, interview — so the backup carries real event text and real dates
# instead of hand-written rows. It must survive backup -> restore -> backup with equal records in the
# service, in the phone engine, and across the two: restore renumbers child ids and re-reads every
# collection, and the checklist's order is its `position`, so an id or position change that reordered
# a checklist or dropped an interview shows up here as a differing record.
RESUME = (
    "Dana Whitfield\n"
    "- Built weekly sales dashboards in Excel and SQL for the regional team\n"
    "- Wrote Python scripts to clean survey data and cut manual work by six hours a week\n"
)
# The Initech checklist after the fixture deletes its second item: positions 1, 3 and 4, two of them done.
INITECH_PREP = ["Re-read the posting", "Prepare questions", "Plan the return-to-work line"]
INITECH_INTERVIEWS = ["2027-01-08T09:00", "2027-01-20T14:30", "2027-02-02T10:00"]
INITECH_CONTACTS = ["Dana Ruiz", "Sam Okafor", "Priya Raman"]


class Clock:
    """A clock the fixture moves by whole days, so every event, note and interview keeps a real time."""
    def __init__(self, t=CLOCK):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, days):
        self.t += days * DAY


def full_backup():
    """Every collection populated: jobs open and closed, three contacts on one, a checklist with done
    and undone items and a gap in its positions, interviews past and future, notes and a resume."""
    db = Database()
    try:
        clock = Clock()
        t = Tracker(db, clock, tz=dt.timezone.utc)
        t.set_resume(RESUME)
        initech = t.add_job({
            "company": "Initech", "title": "Data Analyst", "location": "Austin, TX", "pay": "$95k",
            "url": "https://example.com/initech", "posted_on": "2027-01-04",
            "description": "Requirements:\n- Strong SQL skills\n- Experience with Tableau",
            "source": "Referral", "stage": 1,
        })
        clock.advance(2)
        t.move(initech["id"], 3)
        t.add_note(initech["id"], "Recruiter said the panel is three people.")
        t.add_contact(initech["id"], {"name": "Dana Ruiz", "role": "Recruiter", "email": "dana@initech.example",
                                      "last_contacted_on": "2027-01-12"})
        t.add_contact(initech["id"], {"name": "Sam Okafor", "role": "Hiring manager", "email": "sam@initech.example"})
        t.add_contact(initech["id"], {"name": "Priya Raman"})
        for text in ("Re-read the posting", "Practise STAR stories", "Prepare questions", "Plan the return-to-work line"):
            t.add_prep(initech["id"], text)
        prep = t.get_job(initech["id"])["prep"]
        t.set_prep_done(initech["id"], prep[0]["id"], True)
        t.set_prep_done(initech["id"], prep[2]["id"], True)
        t.delete_prep(initech["id"], prep[1]["id"])  # leaves positions 1, 3, 4 — a gap a restore must keep
        clock.advance(1)
        t.add_interview(initech["id"], {"starts_at": "2027-01-08T09:00", "minutes": 30, "label": "Recruiter call"})
        t.add_interview(initech["id"], {"starts_at": "2027-01-20T14:30", "minutes": 45, "label": "Panel",
                                         "place": "Room 4, 1 Main St"})
        t.add_interview(initech["id"], {"starts_at": "2027-02-02T10:00", "label": "Onsite",
                                         "place": "https://meet.example/onsite"})
        clock.advance(1)
        globex = t.add_job({"company": "Globex", "title": "Product Manager", "stage": 1, "source": "LinkedIn"})
        t.update_job(globex["id"], {"follow_up_on": "2027-01-30"})
        t.add_prep(globex["id"], "Read the product brief")
        clock.advance(1)
        hooli = t.add_job({"company": "Hooli", "title": "QA Engineer", "stage": 1})
        t.move(hooli["id"], 2)
        t.close(hooli["id"], "rejected")
        clock.advance(1)
        umbrella = t.add_job({"company": "Umbrella", "title": "Analyst", "stage": 1, "source": "Company site"})
        t.move(umbrella["id"], 4)
        t.add_note(umbrella["id"], "Offer call on Monday.")
        t.add_job({"company": "Vandelay", "title": "Importer", "source": "Other"})  # saved, no children at all
        return t.backup()
    finally:
        db.close()


JOB_FIELDS = ("id", "company", "title", "location", "pay", "url", "posted_on", "description", "source",
              "stage", "max_stage", "closed_reason", "follow_up_on", "stage_changed_at", "created_at", "updated_at")
CHILD_FIELDS = {
    "events": ("job_id", "at", "kind", "text"),
    "contacts": ("job_id", "name", "role", "email", "last_contacted_on"),
    "prep": ("job_id", "text", "done", "position"),
    "interviews": ("job_id", "starts_at", "minutes", "label", "place"),
}


def records(backup):
    """What a round trip must keep: every stored field, in the order its collection carries it.
    Child ids are left out because a restore is allowed to renumber them (the phone engine does and
    the service's autoincrement continues); job ids, the checklist's positions and every date stay
    in, because order and content are the data."""
    out = {"resume": backup["resume"], "jobs": [{f: j[f] for f in JOB_FIELDS} for j in backup["jobs"]]}
    for name, fields in CHILD_FIELDS.items():
        out[name] = [{f: r[f] for f in fields} for r in backup[name]]
    return out


# Restore a backup in a fresh phone engine, back it up again, restore that one too, and hand back the
# Initech job as the engine's own view reads it. A backup file is what the engine's /api/restore route
# takes, so this is the phone's restore path end to end (Engine.restore + Engine.backup).
ENGINE_ROUND_TRIP = r'''const vm = require('node:vm'), fs = require('node:fs'), path = require('node:path');
let ts; try { ts = require('typescript'); } catch { ts = require(process.env.TS_PATH || '/home/claude/.npm-global/lib/node_modules/typescript'); }
const cache = new Map();
function load(p) {
  if (cache.has(p)) return cache.get(p).exports;
  const mod = { exports: {} }; cache.set(p, mod);
  const out = ts.transpileModule(fs.readFileSync(p, 'utf8'), { compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS } }).outputText;
  const req = (s) => load(path.resolve(path.dirname(p), s.replace(/\.js$/, '') + '.ts'));
  vm.runInThisContext(`(function(exports, require, module){${out}\n})`)(mod.exports, req, mod);
  return mod.exports;
}
const { Engine } = load(process.argv[1]);
const empty = () => ({ app: 'jobledger', version: 1, jobs: [], events: [], contacts: [], prep: [], interviews: [], resume: '' });
const restore = (data) => { const e = new Engine(empty(), { now: () => 1800000000 }); return { e, counts: e.restore(data) }; };
const fixture = JSON.parse(fs.readFileSync(0, 'utf8'));
const first = restore(fixture), second = restore(first.e.backup());
const job = second.e.d.jobs.find((j) => j.company === 'Initech'), view = second.e.getJob(job.id);
console.log(JSON.stringify({ counts: first.counts, first: first.e.backup(), second: second.e.backup(),
  view: { prep: view.prep.map((p) => p.text), done: view.prep.map((p) => p.done),
    interviews: view.interviews.map((i) => i.starts_at), contacts: view.contacts.map((c) => c.name) } }));
'''


def engine_round_trip(backup):
    out = subprocess.run([NODE, "-e", ENGINE_ROUND_TRIP, str(ROOT / "src/engine/local.ts")],
                         input=json.dumps(backup), capture_output=True, text=True, timeout=120, cwd=ROOT)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


class BackupRoundTrip(unittest.TestCase):
    """Issue #425: one full backup in, the same records out, through the service itself."""

    def setUp(self):
        db = Database()
        self.addCleanup(db.close)
        self.t = Tracker(db, lambda: CLOCK, tz=dt.timezone.utc)

    def test_every_collection_survives_a_restore(self):
        fixture = full_backup()
        self.t.add_job({"company": "Old", "title": "Replaced by the restore", "stage": 1})  # a restore replaces, never merges
        self.t.restore(json.loads(json.dumps(fixture)))
        self.assertEqual(records(self.t.backup()), records(fixture))

    def test_the_checklist_keeps_its_order_and_every_meeting_is_there(self):
        fixture = full_backup()
        self.t.restore(json.loads(json.dumps(fixture)))
        initech = next(j["id"] for j in fixture["jobs"] if j["company"] == "Initech")
        got = self.t.get_job(initech)
        self.assertEqual([p["text"] for p in got["prep"]], INITECH_PREP)
        self.assertEqual([p["done"] for p in got["prep"]], [True, True, False])
        self.assertEqual([i["starts_at"] for i in got["interviews"]], INITECH_INTERVIEWS)
        self.assertEqual([c["name"] for c in got["contacts"]], INITECH_CONTACTS)
        self.assertEqual(len(self.t.list_jobs(include_closed=True)), len(fixture["jobs"]))

    def test_a_restored_backup_restores_again(self):
        # A restore renumbers the child ids; backing that up and restoring it again has to be steady.
        fixture = full_backup()
        self.t.restore(json.loads(json.dumps(fixture)))
        once = self.t.backup()
        self.t.restore(json.loads(json.dumps(once)))
        self.assertEqual(records(once), records(fixture))
        self.assertEqual(records(self.t.backup()), records(once))


@unittest.skipUnless(NODE, "needs node")
class BackupRoundTripParity(unittest.TestCase):
    """Issue #425: the phone engine and the service carry each other's backups whole, and the checklist
    order (which depends on position) and every interview survive a renumbered restore."""

    def test_each_engine_restores_the_other_engines_backup(self):
        fixture = full_backup()
        out = engine_round_trip(fixture)
        self.assertEqual(out["counts"], {"jobs": len(fixture["jobs"]), "events": len(fixture["events"])})
        # the service's backup, restored by the phone engine, comes back as the same records
        self.assertEqual(records(out["first"]), records(fixture))
        # and the phone engine's own backup restores through the phone engine again unchanged
        self.assertEqual(records(out["second"]), records(out["first"]))
        # the checklist order the phone reads is the stored one, not a fresh numbering, and no interview is lost
        self.assertEqual(out["view"]["prep"], INITECH_PREP)
        self.assertEqual(out["view"]["done"], [True, True, False])
        self.assertEqual(out["view"]["interviews"], INITECH_INTERVIEWS)
        self.assertEqual(out["view"]["contacts"], INITECH_CONTACTS)
        # and the service restores what the phone engine wrote
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: CLOCK, tz=dt.timezone.utc)
        t.restore(json.loads(json.dumps(out["first"])))
        self.assertEqual(records(t.backup()), records(fixture))


if __name__ == "__main__":
    unittest.main()
