"""Item #152: the board's Move menu and stage strip already keep closed jobs and the last stage out of
the stage-move paths. These tests read src/app.ts directly (like test_flat_surfaces.py), so they pin
the guards in place without Playwright or a built bundle.

Issue #264's Undo offer lives in the same file, so its rules are pinned here too: a real open-job
move gets an Undo; a reopen or an out-of-range stage does not; the move keeps its light tick
(SPEC H-3); Undo never fires the confirm buzz (SPEC H-4).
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

    def test_undo_is_offered_only_for_real_open_moves(self):
        # Issue #264: Undo is armed only when the move was a real stage change on an open job to a
        # stage that is on the board; a reopen (wasClosed) and an out-of-range stage get the plain
        # message. The move itself keeps its light tick (H-3); Undo never fires the confirm buzz
        # (SPEC H-4).
        move_to = re.search(r"async function moveTo\(id: number, stage: number\): Promise<void> \{.*?\n\}", self.src, re.S)
        self.assertIsNotNone(move_to)
        body = move_to.group(0)
        self.assertIn("const wasClosed = !!cur?.closed_reason", body)
        self.assertIn("!wasClosed && priorStage !== null && priorStage !== stage && stage >= 0 && stage < STAGES.length", body)
        self.assertIn("haptic('tick')", body)
        undo_move = re.search(r"async function undoMove\(id: number, priorStage: number\): Promise<void> \{.*?\n\}", self.src, re.S)
        self.assertIsNotNone(undo_move)
        self.assertNotIn("haptic(", undo_move.group(0))

    def test_move_toast_holds_for_six_seconds(self):
        # Issue #264: the Undo toast stays up about six seconds, not the plain toast's 2.2s floor.
        self.assertIn("const UNDO_MS = 6000", self.src)
        self.assertIn("ms: UNDO_MS", self.src)


if __name__ == "__main__":
    unittest.main()
