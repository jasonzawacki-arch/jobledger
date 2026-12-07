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


    def test_a_word_never_spans_two_fields_and_different_words_may_use_different_fields(self):
        """Each query word must sit inside one field value (a field, one note, one contact or one interview),
        never across the boundary between two. Company 'Acme' and title 'Corp Dev': 'mecorp' runs across
        the company/title boundary and must find nothing, while 'acme dev' has one word in each field and
        must find the job. Both engines answer the same."""
        data = sample_data()
        data["jobs"].append(job(4, "Acme", "Corp Dev", location="", stage=1))
        queries = ["mecorp", "acme dev", "acme corp", "corp dev"]
        got = run_ts("searchJobs", [[data, q] for q in queries])
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: 1_700_000_000.0)
        t.restore(copy.deepcopy(data))
        want = [t.search(q) for q in queries]
        self.assertEqual(want, [[], [4], [1, 4], [4]])  # job 1 is 'Acme Corp' in the sample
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


    def test_timeline_lines_are_not_searched_only_notes_and_fields_are(self):
        """Search reads a job's own fields, its notes, its contacts and its interviews, never its timeline.
        The timeline's own words ('Moved from ...', 'Follow-up set for ...', 'Rejected.', 'Applied.') are on
        nearly every job, so a search for them must find nothing unless a note, company, title or person
        says the word. Built with the real Tracker, so the timeline lines are the ones the app writes. Job 4
        has 'closed' in its company name, so it is the one legitimate hit for 'closed'. After a note with
        'moved' and 'follow-up' is added, exactly that job answers, and both engines agree on every id."""
        db = Database()
        self.addCleanup(db.close)
        t = Tracker(db, lambda: 1_700_000_000.0)
        t.add_job({"company": "Acme Corp", "title": "Data Analyst", "location": "Boston"})  # Saved the posting.
        t.add_job({"company": "Globex", "title": "Analyst", "location": "Boston", "stage": 1})  # Applied.
        t.update_job(1, {"follow_up_on": "2027-01-10"})  # Follow-up set for 2027-01-10.
        t.move(2, 2)  # Moved from Applied to ...
        t.add_job({"company": "Initech", "title": "Manager", "location": "Boston"})
        t.close(3, "rejected")  # Rejected.
        t.add_job({"company": "Closed Doors Labs", "title": "Engineer", "location": "Boston"})

        def agree(queries):
            got = run_ts("searchJobs", [[fixture, q] for q in queries])
            want = [t.search(q) for q in queries]
            self.assertEqual(got, want)
            return want

        fixture = t.backup()
        self.assertEqual(agree(["moved", "follow-up", "applied", "saved", "rejected"]), [[], [], [], [], []])
        self.assertEqual(agree(["closed"]), [[4]])

        t.add_note(2, "Moved the follow-up call to Friday")
        fixture = t.backup()
        self.assertEqual(agree(["moved", "follow-up", "closed"]), [[2], [2], [4]])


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
