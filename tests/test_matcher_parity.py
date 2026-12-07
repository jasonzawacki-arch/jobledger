"""The phone version of the matcher (src/engine/matcher.ts) must agree exactly with the Python one.
Skipped when Node is not installed."""
import json, re, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_matcher_parity.py` runs like `unittest discover`
from jobledger import matcher  # noqa: E402
from jobledger.seed import DEMO_POSTINGS, DEMO_RESUME  # noqa: E402

NODE = shutil.which("node")


def ts(fn, calls):
    out = subprocess.run([NODE, str(ROOT / "tools/ts_eval.mjs"), str(ROOT / "src/engine/matcher.ts"), fn],
                         input=json.dumps(calls), capture_output=True, text=True, timeout=120, cwd=ROOT)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


TRICKY = [
    ("Requirements:\n- Hands-on k8s and CI/CD experience\n- Knowledge base upkeep\n- C++ or C#\n- 5+ years of Node.js\n- Help-center docs",
     "- Ran Kubernetes clusters with continuous integration\n- Wrote help center articles\n- Built C# services\n- Node.js APIs"),
    ("We need someone with strong SQL. You will build dashboards. Must have Tableau experience. Nice to have: Python.",
     "• Built dashboards in Power BI\n• Wrote SQL daily\r\n• Python3 scripts"),
    ("1. Delivering projects on schedule\n2) Managing a Salesforce CRM\n– Coaching agents", "- Delivered 12 projects\n- Kept the HubSpot CRM clean\n- Coached six agents"),
    ("Requirements:\n- Knowledge base and help-center upkeep\n- Project management experience\n- Infrastructure as code with Terraform",
     "- Ran the help desk and wrote knowledge base articles\n- Managed projects end to end\n- Set up infrastructure as code with Terraform"),
    ("", "- anything"), ("Requirements:\n- Something", ""), ("Requirements:\n- Zoë’s café naïve résumé tools", "- Résumé café work"),
]

# Bullets, numbering, tabs, CRLF and non-ASCII punctuation: the forms a pasted resume arrives in.
FORMATTED_RESUME = (
    "Experience\r\n"
    "- Built SQL dashboards and reports for the analytics team\r\n"
    "• Ran Kubernetes clusters with continuous integration\r\n"
    "1. Managed Jira projects from kickoff to launch\r\n"
    "2) Wrote help center articles in Zendesk\r\n"
    "–\tCoached six support agents on Salesforce\r\n"
    "  *   Node.js APIs written in TypeScript\n"
    "\tTerraform infrastructure as code for staging\n"
    "Zoë’s café résumé tools — naïve prototyping…\n"
    "● Unit testing with pytest and Python scripts\r\n"
    "▪ Résumé café work\n"
)

# The criterion's own copy of what may be removed from a resume line: the leading bullet marker and surrounding
# whitespace. Kept apart from matcher.BULLET, so a change to the matcher's marker set fails here as well.
MARKER = re.compile(r"^\s*(?:[-*•●▪–]|\d+[.)])\s+")


def copied_lines(resume):
    """The only text evidence may hold: each resume line with its leading marker and surrounding whitespace removed."""
    return {MARKER.sub("", raw).strip() for raw in resume.splitlines()}


@unittest.skipUnless(NODE, "needs node")
class Parity(unittest.TestCase):
    def cases(self):
        out = []
        for name in ("cases.json", "holdout.json", "holdout2.json"):
            out += [(c["posting"], c["resume"]) for c in json.loads((ROOT / "eval" / name).read_text())]
        out += [(p, DEMO_RESUME) for p in DEMO_POSTINGS.values()]
        return out + TRICKY

    def test_match_is_identical(self):
        calls = [list(c) for c in self.cases()]
        got = ts("match", calls)
        for (posting, resume), g in zip(calls, got):
            want = json.loads(json.dumps(matcher.match(posting, resume)))  # tuples to lists, as JSON would
            self.assertEqual(g, want, posting[:80])

    def test_terms_are_identical(self):
        words = sorted({w for p, r in self.cases() for w in (p + " " + r).split()})
        got = ts("terms", [[w] for w in words])
        self.assertEqual(got, [matcher.terms(w) for w in words])

    def test_phrase_entries_are_identical(self):
        """Every multi-word skill the server folds into one token must fold the same way in the twin."""
        phrases = sorted(matcher.PHRASES)
        got = ts("terms", [[p] for p in phrases])
        self.assertEqual(got, [matcher.terms(p) for p in phrases])

    def evidence_cases(self):
        """Every eval and demo posting, against its own resume and against the formatted fixture resume."""
        out = []
        for name in ("cases.json", "holdout.json", "holdout2.json"):
            out += [(c["posting"], c["resume"]) for c in json.loads((ROOT / "eval" / name).read_text())]
        postings = [p for p, _ in out] + list(DEMO_POSTINGS.values())
        return out + [(p, DEMO_RESUME) for p in DEMO_POSTINGS.values()] + [(p, FORMATTED_RESUME) for p in postings]

    def test_evidence_is_a_copied_resume_line(self):
        """Evidence is only ever a resume line minus its marker and whitespace; a Gap carries none. Both matchers agree."""
        cases = self.evidence_cases()
        py = [json.loads(json.dumps(matcher.match(p, r))) for p, r in cases]  # tuples to lists, as JSON would
        js = ts("match", [[p, r] for p, r in cases])
        seen, statuses = set(), set()
        for (posting, resume), want, got in zip(cases, py, js):
            source = copied_lines(resume)
            self.assertEqual([i.get("evidence") for i in got["requirements"]],
                             [i.get("evidence") for i in want["requirements"]], posting[:80])
            for impl, result in (("python", want), ("typescript", got)):
                for item in result["requirements"]:
                    statuses.add(item["status"])
                    if item["status"] == "gap":
                        self.assertNotIn("evidence", item, f"{impl}: {item['requirement'][:80]}")
                    else:
                        line = item["evidence"]["line"]
                        self.assertIn(line, source, f"{impl}: {line!r} is not a resume line")
                        seen.add(line)
        # Not vacuous: the run reached gap, and the formatted fixture supplied evidence in each of its forms.
        self.assertIn("gap", statuses)
        formatted = copied_lines(FORMATTED_RESUME) & seen
        self.assertGreaterEqual(len(formatted), 5, sorted(formatted))


if __name__ == "__main__":
    unittest.main()
