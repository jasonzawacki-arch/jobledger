"""Issue #1080: the reviewer charters were retired when the repo moved to runner lanes (claim, PR,
independent review, merge by the ops seat). A builder who follows AGENTS.md must not land in a
charter that describes the old process, so this guard fails the build if any root Markdown file
still states the retired merge rule, or if AGENTS.md points builders back at the retired charters.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RETIRED_RULE = "merges its own PRs"
RETIRED_CHARTERS = ["CHATGPT.md", "GROK.md", "COPILOT.md", "GEMINI.md"]
RETIRED_NOTE = "Retired 2026-12: the lane and review rules live in AGENTS.md and the ops repo's CLAUDE.md"


class RootDocsTest(unittest.TestCase):
    def test_no_root_markdown_states_the_retired_merge_rule(self):
        offenders = [p.name for p in sorted(ROOT.glob("*.md"))
                     if RETIRED_RULE in p.read_text(encoding="utf-8")]
        self.assertEqual(offenders, [], "root *.md still states the retired rule %r" % RETIRED_RULE)

    def test_retired_charters_carry_the_retirement_note_and_design_link(self):
        for name in RETIRED_CHARTERS:
            text = (ROOT / name).read_text(encoding="utf-8")
            with self.subTest(file=name):
                self.assertIn(RETIRED_NOTE, text)
                self.assertIn("docs/DESIGN.md", text)

    def test_agents_md_does_not_send_builders_to_the_retired_charters(self):
        text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        for name in RETIRED_CHARTERS:
            with self.subTest(file=name):
                self.assertNotIn(name, text)


if __name__ == "__main__":
    unittest.main()
