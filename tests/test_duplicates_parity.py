"""The phone version of the duplicate rule (src/engine/duplicates.ts) must agree exactly with jobledger/service.py.
Skipped when Node is not installed."""
import json, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_duplicates_parity.py` runs like `unittest discover`
from jobledger import service  # noqa: E402

NODE = shutil.which("node")

URLS = [
    "https://jobs.example.com/req/7", "HTTPS://JOBS.example.com/req/7/", " https://jobs.example.com/req/7#apply ",
    "https://jobs.example.com/req/7//", "https://x.test/Req/7", "https://x.test/req/7 ", "", "   ", "https://a.test/#only-fragment",
]
TEXTS = ["Acme Corp", "  acme   CORP ", "ACME\tCORP", "Straße", "STRASSE", "Zoë Café", "zoë  café", "", "İstanbul", "Data Analyst"]
ROWS = [
    {"id": 3, "company": "Beta", "title": "Engineer", "url": "https://beta.test/job/9/"},
    {"id": 1, "company": "Acme Corp", "title": "Data Analyst", "url": "https://jobs.example.com/req/7"},
    {"id": 2, "company": "Acme Labs", "title": "Data Analyst", "url": ""},
    {"id": 4, "company": "  acme corp ", "title": "data   ANALYST", "url": "https://other.test"},
]
POSTINGS = [
    {"company": "ACME CORP", "title": "data analyst", "url": ""},
    {"company": "Acme Labs", "title": "Data Analyst", "url": ""},
    {"company": "Gamma", "title": "x", "url": "https://JOBS.example.com/req/7/#top"},
    {"company": "Gamma", "title": "x", "url": "https://beta.test/job/9"},
    {"company": "Beta", "title": "Engineer", "url": ""},
    {"company": "Beta", "title": "Engineer", "url": "https://beta.test/job/9"},
    {"company": "Zed", "title": "Nope", "url": "https://none.test"},
    {"company": "Acme Corp", "title": "Data Engineer", "url": ""},
    {"company": "acme corp", "title": "Data Analyst", "url": "https://elsewhere.test"},
]


def ts(fn, calls):
    out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/engine/duplicates.ts"), fn],
                         input=json.dumps(calls), capture_output=True, text=True, timeout=120, cwd=ROOT)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


@unittest.skipUnless(NODE, "needs node")
class Parity(unittest.TestCase):
    def test_url_normalizer_is_identical(self):
        self.assertEqual(ts("normalizeUrl", [[u] for u in URLS]), [service.normalize_url(u) for u in URLS])

    def test_text_normalizer_is_identical(self):
        self.assertEqual(ts("normalizeText", [[t] for t in TEXTS]), [service.normalize_text(t) for t in TEXTS])

    def test_duplicate_lookup_is_identical(self):
        calls = [[ROWS, p] for p in POSTINGS]
        got = ts("findDuplicate", calls)
        want = [service.find_duplicate(ROWS, p["company"], p["title"], p["url"]) for p in POSTINGS]
        self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
