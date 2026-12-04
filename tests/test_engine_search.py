"""The phone engine's search (src/engine/local.ts searchJobs) must answer the same ids, in the same order,
and in the same sentence shape the Python service uses — and it must answer a big history fast enough
for a search box. The phone half is skipped when Node is not installed."""
import copy, json, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_engine_search.py` runs like `unittest discover`
from jobledger.db import Database  # noqa: E402
from jobledger.service import Tracker  # noqa: E402

NODE = shutil.which("node")
LIMIT_MS = 150
BIG_JOBS = 2000
BIG_EVENTS = 40000

# Issue #595: the shared case list both engines run. Each entry pairs a query with the exact ids it must
# answer, in job-id order, for state_data() below. 'interview' finds the stage-3 job, 'no response' the
# ghosted one, and 'offer' finds both the stage-4 job and the posting that happens to mention an offer
# (so a posting that mentions the word is no longer the only hit). 'munchen'/'münchen' prove the state
# words and the query still fold together.
STATE_CASES = [
    ("interview", [3]),
    ("no response", [7]),
    ("rejected", [5]),
    ("withdrew", [6]),
    ("ghosted", [7]),
    ("screen", [5, 6]),
    ("saved", [1, 8]),
    ("applied", [2, 7]),
    ("offer", [4, 8]),
    ("munchen", [1]),
    ("münchen", [1]),
]


def job(jid, company, title, *, location="Boston", description="", source="", stage=0, closed=None):
    return {
        "id": jid, "company": company, "title": title, "location": location, "pay": "", "url": "",
        "posted_on": "", "description": description, "source": source,
        "stage": stage, "max_stage": stage, "closed_reason": closed, "follow_up_on": None,
        "stage_changed_at": 1_700_000_000, "created_at": 1_700_000_000, "updated_at": 1_700_000_000,
    }


def sample_data():
    """A handful of jobs whose matches come deliberately from different parts of the haystack: company
    text, the description, a note, a contact, an interview. A closed job (id 3) is included on purpose:
    search sees closed jobs too. This is its own small fixture, so the answer is unambiguous."""
    return {
        "app": "jobledger", "version": 1,
        "jobs": [
            job(1, "Acme Corp", "Data Analyst", description="Needs Tableau"),
            job(2, "Globex", "Analyst", location="", stage=1),
            job(3, "Initech", "Manager", location="", closed="rejected"),
        ],
        "events": [{"id": 1, "job_id": 2, "at": 1_700_000_000, "kind": "note", "text": "Spoke with Priya about SQL"}],
        "contacts": [{"id": 1, "job_id": 2, "name": "Dana Ruiz", "role": "Recruiter", "email": "dana@globex.example", "last_contacted_on": ""}],
        "prep": [],
        "interviews": [{"id": 1, "job_id": 3, "starts_at": "2027-01-18T14:30", "minutes": 60, "label": "Panel", "place": "Room 4"}],
        "resume": "",
    }


def state_data():
    """Jobs whose state is the only place the state's words appear (Issue #595): the stage name, and the
    card's word for why a closed job closed. No description, note, contact or interview carries a query
    word, so a hit can only come from the state words the haystack now adds — except job 8, whose posting
    mentions 'offer' on purpose, so the stage-4 job is no longer the only hit. Ids are listed out of
    order, so STATE_CASES also proves the ids still come back in job-id order."""
    return {
        "app": "jobledger", "version": 1,
        "jobs": [
            job(3, "Initech", "Analyst", location="", stage=3),
            job(1, "Acme", "Analyst", location="München", stage=0),
            job(7, "Pell", "Analyst", location="", stage=1, closed="ghosted"),
            job(2, "Globex", "Analyst", location="", stage=1),
            job(8, "Quill", "Analyst", location="", description="Ask about the offer timeline"),
            job(4, "Umbra", "Analyst", location="", stage=4),
            job(6, "Orbis", "Analyst", location="", stage=2, closed="withdrawn"),
            job(5, "Nadir", "Analyst", location="", stage=2, closed="rejected"),
        ],
        "events": [], "contacts": [], "prep": [], "interviews": [], "resume": "",
    }


def big_data():
    """2,000 jobs and 40,000 events — one note per event, 20 per job — the shape a history has after a
    few years. Only job 1 carries the Kubernetes note, so the answer is one id."""
    jobs = [job(jid, f"Company {jid}", "Analyst" if jid % 2 else "Engineer") for jid in range(1, BIG_JOBS + 1)]
    events = [
        {"id": n + 1, "job_id": n % BIG_JOBS + 1, "at": 1_700_000_000 + n, "kind": "note",
         "text": "Mentioned Kubernetes" if n == 0 else "Rang the recruiter"}
        for n in range(BIG_EVENTS)
    ]
    return {"app": "jobledger", "version": 1, "jobs": jobs, "events": events,
            "contacts": [], "prep": [], "interviews": [], "resume": ""}


def run_ts(fn, calls, time=False):
    argv = [NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/engine/local.ts"), fn]
    if time:
        argv.append("--time")
    out = subprocess.run(argv, input=json.dumps(calls), capture_output=True, text=True, timeout=120, cwd=ROOT)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


@unittest.skipUnless(NODE, "needs node")
class PhoneAndPythonAgree(unittest.TestCase):
    def test_the_same_query_answers_the_same_ids_in_the_same_order(self):
        """Grouping notes, contacts and interviews per job id is a speed change, not a rule change: run the
        same fixture through both implementations and require the same ids, in job-id order."""
        data = sample_data()
        queries = [
            "acme",             # company text
            "ANALYST",          # case folded, hits two jobs
            "tableau",          # description text
            "priya",            # a note
            "recruiter dana",   # a contact, two words, order-independent
            "analyst boston",   # two words, one job
            "analyst nowhere",  # every word must match somewhere, this one does not
            "panel",            # an interview label
            "   ",              # blank: no words, empty answer
            "%", "_",           # literal characters, not SQL wildcards
        ]
        got = run_ts("searchJobs", [[data, q] for q in queries])
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: 1_700_000_000.0)
        t.restore(copy.deepcopy(data))  # restore may normalize records; feed the phone the pristine copy
        want = [t.search(q) for q in queries]
        self.assertEqual(got, want)


    def test_contact_interview_and_note_text_finds_its_job_in_both_engines(self):
        """Item #270: a job found only through a contact name, an interview label or a note must come back
        from both engines with the same id. Job 4 is closed, so the same answer also shows that closed jobs
        are searched (the app's 'including closed ones' hint counts them)."""
        data = sample_data()
        data["jobs"].append(job(4, "Umbra Labs", "Engineer", location="", stage=2, closed="withdrawn"))
        data["contacts"].append({"id": 2, "job_id": 4, "name": "Priya Raman", "role": "Hiring manager",
                                 "email": "priya@umbra.example", "last_contacted_on": ""})
        data["interviews"].append({"id": 2, "job_id": 4, "starts_at": "2027-01-20T10:00", "minutes": 45,
                                   "label": "panel loop", "place": "Video"})
        data["events"].append({"id": 2, "job_id": 4, "at": 1_700_000_000, "kind": "note",
                               "text": "recruiter said Tuesday"})
        queries = ["priya raman", "raman", "panel loop", "recruiter said tuesday", "tuesday panel"]
        got = run_ts("searchJobs", [[data, q] for q in queries])
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: 1_700_000_000.0)
        t.restore(copy.deepcopy(data))
        want = [t.search(q) for q in queries]
        self.assertEqual(want, [[4]] * len(queries))  # the fixture is unambiguous: only job 4 holds these
        self.assertEqual(got, want)


    def test_accents_and_case_fold_match_on_both_engines(self):
        """Issue #469: a keyboard without an accent must find the record anyway, and both engines must fold
        the haystack and the query the same way (NFKD, combining marks stripped, then case fold). 'zoe'
        finds the contact 'Zoë', 'cafe' finds 'Café Group', 'strasse' finds 'Straße'; the plain ASCII
        query 'analyst' proves the normal path is unchanged. Typing the accented forms ('zoë', 'straße')
        works too, so a one-sided fold (haystack only) cannot pass."""
        data = sample_data()
        data["jobs"].append(job(5, "Café Group", "Analyst", location="", stage=1))
        data["jobs"].append(job(6, "Straße Media", "Engineer", location="", stage=1))
        data["jobs"].append(job(7, "Muller GmbH", "Engineer", location="München", stage=1))
        data["contacts"].append({"id": 2, "job_id": 7, "name": "Zoë Müller", "role": "Recruiter",
                                 "email": "zoe@muller.example", "last_contacted_on": ""})
        queries = ["zoe", "cafe", "strasse", "analyst", "zoë", "straße"]
        got = run_ts("searchJobs", [[data, q] for q in queries])
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: 1_700_000_000.0)
        t.restore(copy.deepcopy(data))
        want = [t.search(q) for q in queries]
        self.assertEqual(want, [[7], [5], [6], [1, 2, 5], [7], [6]])
        self.assertEqual(got, want)  # the phone half answers the same ids as the Python half


    def test_state_words_find_the_jobs_in_that_state_on_both_engines(self):
        """Issue #595: people search by state in their own words. The haystack carries the words the card
        shows for a job's state — its stage name, and for a closed job the card's word for why — so
        'interview' finds the stage-3 job and 'no response' the ghosted one, in job-id order. The case
        list is shared: the expected ids are pinned here and the Python engine must answer the same, so a
        one-sided change (one engine folding or appending the state words differently) cannot pass."""
        data = state_data()
        got = run_ts("searchJobs", [[data, q] for q, _ in STATE_CASES])
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: 1_700_000_000.0)
        t.restore(copy.deepcopy(data))
        want = [t.search(q) for q, _ in STATE_CASES]
        self.assertEqual(want, [ids for _, ids in STATE_CASES])  # the pinned answer, not what the code happens to do
        self.assertEqual(got, want)  # the phone half answers the same ids as the Python half


class SearchHint(unittest.TestCase):
    def test_closed_matches_are_counted_in_the_including_closed_hint(self):
        """The hint must name closed jobs whenever closed matches are in the count. It used to be hidden
        whenever the closed list was open, and runSearch opens that list on any closed match, so the hint
        never appeared on the typing path. Source check, like tests/test_move_guards.py: the hint lives in
        the browser bundle, which these unit tests do not run."""
        src = (ROOT / "src/app.ts").read_text()
        # The count comes from S.hits, which carries the ids from /api/search — closed jobs included (the
        # engines do not filter on closed_reason, proven by test_contact_interview_and_note_text… above).
        self.assertIn("${S.hits!.size ?", src)
        # The hint is emitted only when at least one *closed* job is in the result set. `c` must be the
        # closed list filtered by the same `shown` predicate the board uses, so a rewrite to the open
        # list (or to [] ) would keep the hint string but drop the closed match — and fail this.
        self.assertIn("const c = closed().filter(shown);", src)
        self.assertIn("${c.length ? ', including closed ones' : ''}", src)
        self.assertNotIn("!S.showClosed ? ', including closed ones'", src)


@unittest.skipUnless(NODE, "needs node")
class Speed(unittest.TestCase):
    def test_2000_jobs_and_40000_events_answer_a_search_in_under_150_ms(self):
        """The item's own test: 2,000 jobs and 40,000 events must answer one search well under the
        search-box budget. The search box re-runs on every keystroke, so measure the warm path a user
        actually gets, not the first call's compiler tier."""
        out = run_ts("searchJobs", [[big_data(), "kubernetes"]], time=True)
        self.assertEqual(out["results"], [[1]])  # exactly one job has the Kubernetes note
        self.assertLess(out["ms"][0], LIMIT_MS, f"search took {out['ms'][0]:.1f} ms (limit {LIMIT_MS} ms)")


if __name__ == "__main__":
    unittest.main()
