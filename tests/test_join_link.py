"""Issue #423: a Where saved without a scheme is still a Join link when it names a video host.

The helper lives in src/util.ts, so the cases run through tools/ts_eval.mjs the way the engine
parity tests do (tests/test_engine_parity.py); skipped when Node is not installed. The app reads
it only to draw the job view's Join link — the stored place, the Google Calendar link and the
.ics LOCATION keep the raw string, which tests/test_ui.py asserts against a real server.
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

# (the stored Where, the href the job view opens, or "" when it stays plain text)
CASES = [
    ("zoom.us/j/123456", "https://zoom.us/j/123456"),
    ("meet.google.com/abc-defg-hij", "https://meet.google.com/abc-defg-hij"),
    ("teams.microsoft.com/l/meetup-join/19%3ameeting", "https://teams.microsoft.com/l/meetup-join/19%3ameeting"),
    ("us02web.zoom.us/j/123456?pwd=abc", "https://us02web.zoom.us/j/123456?pwd=abc"),
    ("  Zoom.us/j/123456  ", "https://Zoom.us/j/123456"),  # trimmed, and the host reads case-insensitively
    ("https://zoom.us/j/123456", "https://zoom.us/j/123456"),  # a scheme it already has is kept
    ("http://meet.google.com/abc", "http://meet.google.com/abc"),
    ("HTTPS://example.com/job", "HTTPS://example.com/job"),  # any http(s) address, whatever the case
    ("12 Main St", ""),
    ("12 Main St, Suite 4", ""),
    ("example.com/jobs/1", ""),  # a bare web address that is not a video host
    ("zoom.us", ""),  # a host with no path names no meeting
    ("", ""),
]


@unittest.skipUnless(NODE, "needs node")
class JoinUrl(unittest.TestCase):
    def test_each_where_maps_to_the_href_the_job_view_opens(self):
        out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/util.ts"), "joinUrl"],
                             input=json.dumps([[place] for place, _ in CASES]),
                             capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        got = json.loads(out.stdout)
        for (place, want), href in zip(CASES, got):
            with self.subTest(place=place):
                self.assertEqual(href, want)


class JoinLinkWiring(unittest.TestCase):
    def test_the_job_view_draws_the_place_through_the_helper(self):
        app = (ROOT / "src" / "app.ts").read_text()
        self.assertIn("const join = joinUrl(iv.place);", app)
        self.assertIn(
            '<a class="job-link" href="${esc(join)}" target="_blank" rel="noopener noreferrer">Join link</a>',
            app,
            "the Join link must open the helper's href, in a new tab that cannot reach back",
        )
        self.assertNotIn("safeUrl(iv.place)", app, "safeUrl alone drops every scheme-less pasted Where")


if __name__ == "__main__":
    unittest.main()
