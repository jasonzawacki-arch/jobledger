"""Issue #166: listing the board must stay quick on the biggest data set a restore allows. view() used to
scan every event to find one job's latest, and listJobs called it per job — jobs × events on every
render, about 5e8 steps at the restore limits (5000 jobs, 100000 events), and a frozen phone. listJobs
now builds one Map of job id to last event time per call and passes it to view. The TypeScript half is
skipped when Node is not installed."""
import json, shutil, subprocess, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
DAY = 86400
T0 = 1_700_000_000
JOBS, EVENTS, BUDGET_MS = 2000, 40000, 200


def run(data, method, args, now):
    """Calls one Engine method on `data` inside Node at a fixed clock; returns its time in ms and result."""
    out = subprocess.run([NODE, str(ROOT / "tools/engine_run.mjs"), str(ROOT / "src/engine/local.ts"), method,
                          json.dumps(args), json.dumps({"now": now})],
                         input=json.dumps(data), capture_output=True, text=True, timeout=120, cwd=ROOT)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def job(i, created, stage=0):
    return {"id": i, "company": f"Company {i}", "title": "Analyst", "location": "Remote", "pay": "", "url": "",
            "posted_on": "", "description": "", "source": "", "stage": stage, "max_stage": stage,
            "closed_reason": None, "follow_up_on": None, "stage_changed_at": created,
            "created_at": created, "updated_at": created}


def event(i, job_id, at):
    return {"id": i, "job_id": job_id, "at": at, "kind": "note", "text": "A note."}


def data(jobs, events):
    return {"app": "jobledger", "version": 1, "jobs": jobs, "events": events, "contacts": [], "prep": [],
            "interviews": [], "resume": ""}


@unittest.skipUnless(NODE, "needs node")
class LastEventPerJob(unittest.TestCase):
    def test_a_job_is_aged_by_its_own_newest_event(self):
        """The Map is per job, and it keeps the newest event whatever order the events were saved in."""
        jobs = [job(1, T0 - 30 * DAY, stage=1), job(2, T0 - 30 * DAY, stage=1), job(3, T0 - 5 * DAY)]
        # job 1's newest event is first in the list; job 2's is the newest of all; job 3 has none.
        events = [event(1, 1, T0 - 2 * DAY), event(2, 1, T0 - 9 * DAY), event(3, 2, T0)]
        got = {j["id"]: j for j in run(data(jobs, events), "listJobs", [False], T0 + 12 * DAY)["result"]}
        self.assertEqual((got[1]["idle_days"], got[2]["idle_days"], got[3]["idle_days"]), (14, 12, 17))
        self.assertEqual(got[1]["days_in_stage"], 42)
        # The idle nudge is dated from that job's own newest event, not from another job's.
        self.assertTrue(got[1]["reminder_is_nudge"] and got[1]["follow_up_due"])
        self.assertLess(got[1]["reminder_on"], got[2]["reminder_on"])
        # A Saved job is never nudged, however long it has sat there.
        self.assertIsNone(got[3]["reminder_on"])
        self.assertFalse(got[3]["follow_up_due"])

    def test_a_board_of_2000_jobs_and_40000_events_lists_in_under_200_ms(self):
        jobs = [job(i + 1, T0 - 100 * DAY, stage=i % 5) for i in range(JOBS)]
        events = [event(k + 1, (k % JOBS) + 1, T0 - 2 * DAY + k) for k in range(EVENTS)]
        out = run(data(jobs, events), "listJobs", [False], T0)
        self.assertEqual(len(out["result"]), JOBS)
        self.assertLess(out["ms"], BUDGET_MS,
                        f"listJobs took {out['ms']:.0f} ms on {JOBS} jobs and {EVENTS} events")


if __name__ == "__main__":
    unittest.main()
