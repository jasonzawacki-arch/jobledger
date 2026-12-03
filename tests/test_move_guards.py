"""Item #152: the board's Move menu and stage strip already keep closed jobs and the last stage out of
the stage-move paths. These tests read src/app.ts directly (like test_flat_surfaces.py), so they pin
the guards in place without Playwright or a built bundle.
"""
import re
import unittest
from pathlib import Path

APP_PATH = Path(__file__).resolve().parent.parent / "src" / "app.ts"


class MoveGuards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = APP_PATH.read_text(encoding="utf-8")

    def test_closed_cards_get_no_move_menu_or_button(self):
        # card(j, false) is the closed-list call; only the draggable (open) branch renders movebtn/movemenu.
        self.assertIn("if (!draggable) return", self.src)
        self.assertIn("card(j, false)", self.src)
        self.assertIn("card(j, true)", self.src)

    def test_strip_counts_and_switches_only_open_jobs(self):
        # The strip is the board's column switch: its counts come from active(), never closed jobs.
        strip = re.search(r"function renderStrip\(\): void \{.*?\n\}", self.src, re.S)
        self.assertIsNotNone(strip)
        self.assertIn("active().filter((j) => j.stage === i).length", strip.group(0))

    def test_advance_is_hidden_for_closed_jobs_and_the_last_stage(self):
        self.assertIn("const advance = !j.closed_reason && j.stage < STAGES.length - 1", self.src)

    def test_one_tap_advance_refuses_closed_jobs_and_the_last_stage(self):
        self.assertIn("if (!S.detail.closed_reason && S.detail.stage < STAGES.length - 1)", self.src)


if __name__ == "__main__":
    unittest.main()
