"""Issue #1071: pasted posting text and pasted resume text must not be spellchecked.

A posting copied from LinkedIn is full of product names and jargon; spellcheck underlines it red,
which reads as errors in the user's own text. The posting-text box and the resume box carry
spellcheck="false", and so do the note box and the email draft body (all four named in the item).
These tests read src/app.ts directly, the same way the other markup guards do.
"""
import re
import unittest
from pathlib import Path

APP_PATH = Path(__file__).resolve().parent.parent / "src" / "app.ts"


def textarea_tag(source, marker):
    """Return the opening <textarea ...> tag that contains the given marker text."""
    for m in re.finditer(r"<textarea\b[^>]*>", source):
        if marker in m.group(0):
            return m.group(0)
    return None


class SpellcheckOnPastedTextTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = APP_PATH.read_text(encoding="utf-8")

    def test_posting_text_textarea_has_spellcheck_off(self):
        # The job form's "Posting text or notes" box is the textarea named "description".
        tag = textarea_tag(self.source, 'name="description"')
        self.assertIsNotNone(tag, "posting-text textarea not found in src/app.ts")
        self.assertIn('spellcheck="false"', tag)

    def test_resume_textarea_has_spellcheck_off(self):
        # The Data tab's resume box is the textarea named "text" inside the data-resume-form.
        form = re.search(r"<form class=\"panel\" data-resume-form>.*?</form>", self.source, re.S)
        self.assertIsNotNone(form, "data-resume-form not found in src/app.ts")
        tag = textarea_tag(form.group(0), 'name="text"')
        self.assertIsNotNone(tag, "resume textarea not found inside data-resume-form")
        self.assertIn('spellcheck="false"', tag)

    def test_draft_body_has_spellcheck_off(self):
        tag = textarea_tag(self.source, "data-draft-body")
        self.assertIsNotNone(tag, "data-draft-body textarea not found in src/app.ts")
        self.assertIn('spellcheck="false"', tag)

    def test_note_textarea_has_spellcheck_off(self):
        tag = textarea_tag(self.source, "Add a note")
        self.assertIsNotNone(tag, "note textarea not found in src/app.ts")
        self.assertIn('spellcheck="false"', tag)


if __name__ == "__main__":
    unittest.main()
