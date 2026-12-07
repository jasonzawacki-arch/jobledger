"""Item #165: a readwrite transaction whose commit fails (quota, storage pressure) fires only `abort`. save()
and saveMeta() used to settle only on `complete` or `error`, so the write promise never settled, the
localStorage fallback never ran, and because each save chains onto the last, every later save waited
forever. These tests run src/engine/store.ts under Node against a fake IndexedDB whose transactions can
abort that way (tools/store_eval.mjs), and check that the fallback runs and the next save still completes.
"""
import json, shutil, subprocess, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "needs node")
class StoreAbort(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        run = subprocess.run([NODE, str(ROOT / "tools" / "store_eval.mjs")], capture_output=True, text=True, timeout=120)
        cls.stderr = run.stderr.strip()
        cls.out = json.loads(run.stdout.strip().splitlines()[-1]) if run.stdout.strip() else {}

    def test_an_aborted_save_settles(self):
        # Before the fix this read 'hung': the promise waited on a complete or error that never came.
        self.assertEqual(self.out.get("abortedSave"), "settled", self.stderr)

    def test_an_aborted_save_falls_back_to_localstorage(self):
        self.assertTrue(self.out.get("lsAfterAbort"), self.stderr)

    def test_the_next_save_after_an_abort_completes(self):
        self.assertEqual(self.out.get("nextSave"), "settled", self.stderr)
        self.assertTrue(self.out.get("diskAfterNext"), self.stderr)
        self.assertFalse(self.out.get("lsAfterNext"), "a successful IndexedDB save retires the fallback")

    def test_an_aborted_save_with_no_fallback_tells_the_page(self):
        self.assertEqual(self.out.get("bothFailSave"), "settled", self.stderr)
        self.assertEqual(self.out.get("saveFailedEvents"), 1, self.stderr)

    def test_an_aborted_save_meta_settles_and_falls_back(self):
        self.assertEqual(self.out.get("abortedMeta"), "settled", self.stderr)
        self.assertTrue(self.out.get("lsMtAfterAbort"), self.stderr)

    def test_the_next_save_meta_after_an_abort_completes(self):
        self.assertEqual(self.out.get("nextMeta"), "settled", self.stderr)
        self.assertTrue(self.out.get("diskMtAfterNext"), self.stderr)


if __name__ == "__main__":
    unittest.main()
