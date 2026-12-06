"""The phone engine (src/engine/local.ts) must write a timeline event when an interview is edited, the same way
the Python service does: a changed date says "moved", any other changed field (label, place, minutes) says
"details updated", and a PATCH that changes nothing adds no event. The TypeScript half runs through
tools/ts_engine_eval.mjs and is skipped when Node is not installed."""
import json, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_engine_interviews.py` runs like `unittest discover`

NODE = shutil.which("node")
DETAILS = "Interview details updated."
MOVED = "Interview moved to Tue May 6, 2:30 PM."  # the wording the engine has always used for a date change
EMPTY = {"app": "jobledger", "version": 1, "jobs": [], "events": [], "contacts": [], "prep": [], "interviews": [], "resume": ""}
IV = "/api/jobs/1/interviews/1"

# Each step's reply is the job as it stands after that step, on one Engine.
STEPS = [
    ("POST", "/api/jobs", {"company": "Acme", "title": "Analyst"}),                                   # 0
    ("POST", "/api/jobs/1/interviews", {"starts_at": "2031-05-06T10:00", "label": "Panel", "place": "Room 4", "minutes": 60}),  # 1
    ("PATCH", IV, {"label": "Final panel"}),                                                          # 2: label
    ("PATCH", IV, {"place": "Room 9"}),                                                              # 3: place
    ("PATCH", IV, {"minutes": 45}),                                                                  # 4: minutes
    ("PATCH", IV, {"starts_at": "2031-05-06T14:30"}),                                                # 5: date
    ("PATCH", IV, {"label": "Final panel", "place": "Room 9", "minutes": 45, "starts_at": "2031-05-06T14:30"}),  # 6: nothing changes
    ("PATCH", IV, {"starts_at": "2031-05-06T14:30", "label": "Last round"}),                        # 7: date sent again, label changed
    ("PATCH", IV, {"starts_at": "2031-05-06T14:30", "label": "Last round", "place": "Room 9"}),      # 8: nothing changes, again
]


def interview_texts(job):
    # The job's events come newest first; this returns the interview lines oldest first, so each step's new line is last.
    return [e["text"] for e in reversed(job["events"]) if e["kind"] == "interview"]


@unittest.skipUnless(NODE, "needs node")
class InterviewEdits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        payload = {"data": EMPTY, "calls": [[m, p, b] for m, p, b in STEPS]}
        out = subprocess.run([NODE, str(ROOT / "tools/ts_engine_eval.mjs"), str(ROOT / "src/engine/local.ts")],
                             input=json.dumps(payload), capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        cls.replies = json.loads(out.stdout)

    def job_after(self, step):
        reply = self.replies[step]
        self.assertIn(reply["status"], (200, 201), reply)
        return reply["json"]

    def test_adding_an_interview_logs_it_once(self):
        self.assertEqual(interview_texts(self.job_after(1)), ["Panel scheduled for Tue May 6, 10:00 AM."])

    def test_a_changed_label_adds_one_details_event(self):
        job = self.job_after(2)
        self.assertEqual(interview_texts(job)[1:], [DETAILS])
        self.assertEqual(job["interviews"][0]["label"], "Final panel")

    def test_a_changed_place_adds_one_details_event(self):
        job = self.job_after(3)
        self.assertEqual(interview_texts(job)[2:], [DETAILS])
        self.assertEqual(job["interviews"][0]["place"], "Room 9")

    def test_a_changed_length_adds_one_details_event(self):
        job = self.job_after(4)
        self.assertEqual(interview_texts(job)[3:], [DETAILS])
        self.assertEqual(job["interviews"][0]["minutes"], 45)

    def test_a_changed_date_keeps_its_moved_wording(self):
        job = self.job_after(5)
        self.assertEqual(interview_texts(job)[4:], [MOVED])
        self.assertEqual(job["interviews"][0]["starts_at"], "2031-05-06T14:30")

    def test_a_no_op_patch_adds_no_event(self):
        self.assertEqual(interview_texts(self.job_after(6)), interview_texts(self.job_after(5)))

    def test_an_unchanged_date_with_a_changed_label_is_a_details_edit(self):
        # The date is sent again but has not changed, so it must not be logged as a move.
        job = self.job_after(7)
        self.assertEqual(interview_texts(job)[5:], [DETAILS])
        self.assertEqual(job["interviews"][0]["label"], "Last round")

    def test_a_repeated_no_op_patch_adds_no_event(self):
        self.assertEqual(interview_texts(self.job_after(8)), interview_texts(self.job_after(7)))


if __name__ == "__main__":
    unittest.main()
