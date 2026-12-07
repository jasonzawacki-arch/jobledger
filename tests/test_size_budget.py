"""Size budget for the built pages: each page build.mjs writes must gzip to at most 110% of the size
recorded in tools/size_budget.json. A dependency or a long inline asset that doubles a page fails here
instead of only showing up as a printed KB figure.

Refresh the budget only on purpose (see the _comment in the JSON file)."""
import gzip, json, os, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUDGET_FILE = ROOT / "tools" / "size_budget.json"
# The pages build.mjs writes. Keep in step with build.mjs.
PAGES = ["dist/index.html", "dist/app/index.html", "dist/demo/index.html", "dist/play/index.html"]
TOLERANCE_PERCENT = 10
MISSING = "size budget needs the built pages; run `npm run build`"


def gzip_size(data):
    # mtime=0 and a fixed level keep the measurement reproducible across runs and machines.
    return len(gzip.compress(data, compresslevel=9, mtime=0))


def measure(root=ROOT):
    """Gzip size in bytes of every built page, keyed by its path under the repo root."""
    return {page: gzip_size((Path(root) / page).read_bytes()) for page in PAGES}


def load_budget(path=BUDGET_FILE):
    budget = json.loads(Path(path).read_text("utf-8"))
    return {k: v for k, v in budget.items() if not k.startswith("_")}


def violations(sizes, budget):
    """One message per page that is over budget or has no recorded size. A page is over when its
    gzip size exceeds the recorded size by more than TOLERANCE_PERCENT (integer math, no rounding)."""
    problems = []
    for page in PAGES:
        if page not in budget:
            problems.append(f"{page}: no recorded size in tools/size_budget.json")
            continue
        size, recorded = sizes[page], budget[page]
        if size * 100 > recorded * (100 + TOLERANCE_PERCENT):
            limit = recorded * (100 + TOLERANCE_PERCENT) // 100
            problems.append(f"{page} is {size} bytes gzipped, over its recorded {recorded} bytes "
                            f"(limit {limit}, +{TOLERANCE_PERCENT}%)")
    return problems


class SizeRule(unittest.TestCase):
    """The comparison itself, on synthetic sizes, so it runs without a build."""

    def budget(self, n=1000):
        return {page: n for page in PAGES}

    def sizes(self, n):
        return {page: n for page in PAGES}

    def test_exactly_ten_percent_over_passes(self):
        self.assertEqual(violations(self.sizes(1100), self.budget(1000)), [])

    def test_one_byte_over_ten_percent_fails_and_names_both_sizes(self):
        problems = violations(self.sizes(1101), self.budget(1000))
        self.assertEqual(len(problems), len(PAGES))
        self.assertIn("dist/index.html is 1101 bytes gzipped, over its recorded 1000 bytes", problems[0])

    def test_under_budget_passes(self):
        self.assertEqual(violations(self.sizes(400), self.budget(1000)), [])

    def test_unbudgeted_page_fails(self):
        budget = self.budget()
        del budget["dist/play/index.html"]
        problems = violations(self.sizes(1000), budget)
        self.assertEqual(problems, ["dist/play/index.html: no recorded size in tools/size_budget.json"])


class BuiltPagesBudget(unittest.TestCase):
    """The real pages against the recorded budget. Skips when dist is missing, unless
    JL_REQUIRE_BROWSER=1 (CI's browser job), where a missing build fails the test."""

    def setUp(self):
        if all((ROOT / p).exists() for p in PAGES):
            return
        if os.environ.get("JL_REQUIRE_BROWSER") == "1":
            self.fail(MISSING)
        self.skipTest("dist is missing; run `npm run build` to check the page size budget")

    def test_every_built_page_is_within_budget(self):
        sizes = measure()
        budget = load_budget()
        problems = violations(sizes, budget)
        self.assertEqual(problems, [], "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
