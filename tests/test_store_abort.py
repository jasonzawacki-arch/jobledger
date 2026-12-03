"""A commit that aborts without an error event (quota, storage pressure) must settle its write, so the
localStorage fallback runs and the next save still completes. The TypeScript half runs src/engine/store.ts
under Node against a stubbed IndexedDB and is skipped when Node is not installed."""
import json, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "needs node")
class AbortedCommitSettles(unittest.TestCase):
    def run_scenario(self, name):
        out = subprocess.run([NODE, str(ROOT / "tests/store_abort.mjs"), name],
                             capture_output=True, text=True, timeout=120, cwd=ROOT)
        if out.returncode:
            raise AssertionError(out.stderr)
        return json.loads(out.stdout)

    def test_save_aborts_falls_back_and_the_next_save_completes(self):
        got = self.run_scenario("save_abort_then_save")
        self.assertEqual(got["txLog"], ["abort", "complete"])
        self.assertEqual(got["first"], "resolved", "an aborted save must settle, not hang")
        self.assertEqual(got["fallbackAfterFirst"], {"jobs": [{"id": "a"}]})
        self.assertEqual(got["second"], "resolved", "a save queued behind an aborted one must still complete")
        self.assertFalse(got["fallbackAfterSecond"], "a successful IndexedDB save retires the fallback")
        self.assertEqual(got["events"], [])

    def test_save_fallback_failing_too_reports_the_failure_and_the_next_save_completes(self):
        got = self.run_scenario("save_abort_fallback_fails")
        self.assertEqual(got["first"], "resolved")
        self.assertEqual(got["events"], ["jobledger:save-failed"])
        self.assertEqual(got["second"], "resolved")

    def test_save_meta_aborts_falls_back_and_the_next_write_completes(self):
        got = self.run_scenario("meta_abort_then_meta")
        self.assertEqual(got["txLog"], ["abort", "complete"])
        self.assertEqual(got["first"], "resolved", "an aborted change-time write must settle, not hang")
        self.assertEqual(got["fallbackAfterFirst"], {"j1": 5})
        self.assertEqual(got["second"], "resolved", "a change-time write queued behind an aborted one must complete")
        self.assertEqual(got["events"], [])

    def test_save_meta_fallback_failing_too_reports_the_failure(self):
        got = self.run_scenario("meta_abort_fallback_fails")
        self.assertEqual(got["first"], "resolved")
        self.assertEqual(got["events"], ["jobledger:save-failed"])
        self.assertEqual(got["second"], "resolved")


if __name__ == "__main__":
    unittest.main()
