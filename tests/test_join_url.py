"""Issue #423: an interview's Where renders as a Join link when it is a video invite, however it was pasted.

People paste the Where as their invite worded it — 'meet.google.com/abc-defg-hij', not
'https://meet.google.com/...'. src/util.ts's joinUrl() decides what the job view opens; the
browser suite drives the real UI (tests/test_ui.py), and these unit-style cases pin the helper
itself — scheme-less video links, an https link, a street address and the empty value.

The TypeScript half runs through tools/ts_eval.mjs, the same way tests/test_engine_parity.py
proves a TS function against the Python service, and is skipped when Node is not installed."""
import json, shutil, subprocess, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")

# (where the person pasted, what the job view opens). A street address, a space anywhere, a host
# that is not a video host, or a bare word all stay plain text — '' — and the stored place is
# never touched either way.
CASES = [
    # a video invite pasted the way the invitation words it opens over https
    ("meet.google.com/abc-defg-hij", "https://meet.google.com/abc-defg-hij"),
    ("zoom.us/j/123456", "https://zoom.us/j/123456"),
    ("us02web.zoom.us/j/123456?pwd=abc", "https://us02web.zoom.us/j/123456?pwd=abc"),
    ("teams.microsoft.com/l/meetup-join/19%3ameeting", "https://teams.microsoft.com/l/meetup-join/19%3ameeting"),
    # an address that already carries its scheme is returned exactly as stored
    ("https://meet.google.com/abc-defg-hij", "https://meet.google.com/abc-defg-hij"),
    ("http://zoom.us/j/123456", "http://zoom.us/j/123456"),
    # a street address is not a link
    ("12 Main St", ""),
    ("1600 Pennsylvania Ave NW, Washington, DC", ""),
    # a video host with a space in it was pasted with extra words, not as a link
    ("meet.google.com/abc-defg-hij or call Dana", ""),
    # a bare host that is not a video host stays text, and so does a host with no path
    ("example.com/jobs/1", ""),
    ("meet.google.com", ""),
    ("zoom.us", ""),
    # the empty value (an interview with no Where at all) has nothing to open
    ("", ""),
    ("   ", ""),
]


@unittest.skipUnless(NODE, "needs node")
class JoinUrl(unittest.TestCase):
    def join_url(self, places):
        out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/util.ts"), "joinUrl"],
                             input=json.dumps([[p] for p in places]), capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)

    def test_a_scheme_less_video_link_opens_over_https(self):
        # the four hosts the acceptance names, plus any *.zoom.us subdomain
        places = [p for p, _ in CASES[:4]]
        self.assertEqual(self.join_url(places), [u for _, u in CASES[:4]])

    def test_an_https_link_is_returned_as_stored(self):
        # nothing is rewritten or re-encoded: the helper only decides whether to open it
        self.assertEqual(self.join_url([CASES[4][0], CASES[5][0]]), [CASES[4][1], CASES[5][1]])

    def test_a_street_address_stays_text(self):
        self.assertEqual(self.join_url([p for p, _ in CASES[6:12]]), [""] * 6)

    def test_an_empty_value_opens_nothing(self):
        self.assertEqual(self.join_url([p for p, _ in CASES[12:]]), ["", ""])

    def test_every_case(self):
        self.assertEqual(self.join_url([p for p, _ in CASES]), [u for _, u in CASES])


if __name__ == "__main__":
    unittest.main()
