"""Issue #485: the resume limit is measured on the text that is stored — the trimmed text — so a resume of
40,000 characters plus trailing whitespace or newlines is saved trimmed, and one that is still 40,001
characters after trimming is refused with the existing message. The Python service (Tracker.set_resume)
and the phone engine (/api/resume PUT in src/engine/local.ts, the twin of it) must answer the same way.
The browser half of this file is skipped when Playwright or the built phone app is missing."""
import functools, http.server, os, sys, threading, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jobledger.db import Database
from jobledger.service import Tracker, ValidationError

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

APP = ROOT / "dist" / "app"
LIMIT = 40000
TOO_LONG = "The resume is too long (limit 40000 characters)"
# The whitespace a paste from a word processor leaves at the end of the text.
PADDED = "  \n\n\t "


class ServiceResumeLimit(unittest.TestCase):
    """Tracker.set_resume: the limit applies to the stored (trimmed) text, not the request's."""

    def setUp(self):
        self.db = Database()
        self.t = Tracker(self.db, lambda: 1_800_000_000.0)

    def tearDown(self):
        self.db.close()

    def test_40000_plus_trailing_whitespace_is_saved_trimmed(self):
        at_limit = "x" * LIMIT
        saved = self.t.set_resume(at_limit + PADDED)
        self.assertEqual(saved["text"], at_limit)
        self.assertEqual(len(self.t.get_resume()["text"]), LIMIT)

    def test_40001_after_trimming_is_refused_with_the_existing_message(self):
        self.t.set_resume("x" * LIMIT)
        with self.assertRaises(ValidationError) as cm:
            self.t.set_resume("y" * (LIMIT + 1) + PADDED)
        self.assertEqual(str(cm.exception), TOO_LONG)
        # a refused save changes nothing, so the resume that fit is still there
        self.assertEqual(self.t.get_resume()["text"], "x" * LIMIT)

    def test_whitespace_alone_is_the_empty_resume(self):
        self.t.set_resume("x" * LIMIT)
        self.assertEqual(self.t.set_resume(PADDED)["text"], "")


class Static:
    """Serves a folder like GitHub Pages would: plain files, nothing else (no /api)."""

    def __init__(self, folder):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(folder))
        handler.log_message = lambda *a: None
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown(); self.httpd.server_close()


# The phone engine answers /api inside the page, so this drives the app's own fetch, not a server.
RESUME_CHECK = r"""
async () => {
  const put = async (text) => {
    const r = await fetch('/api/resume', {method: 'PUT', body: JSON.stringify({text})});
    return {status: r.status, body: await r.json()};
  };
  const get = async () => (await (await fetch('/api/resume')).json()).text;
  const base = 'x'.repeat(40000);
  const ws = '  ' + String.fromCharCode(10, 10, 9) + ' ';
  const atLimit = await put(base + ws);
  const stored = await get();
  const over = await put('y'.repeat(40001) + ws);
  const kept = await get();
  const whitespace = await put('   ' + String.fromCharCode(10, 9));
  return {atLimit, storedLength: stored.length, storedIsTrimmed: stored === stored.trim(),
          storedIsTheText: stored === base, over, keptIsTheText: kept === base,
          keptLength: kept.length, whitespace};
}
"""


@unittest.skipUnless(sync_playwright and (APP / "index.html").exists(), "needs playwright and `npm run build`")
class PhoneResumeLimit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
        cls.site = Static(APP)

    @classmethod
    def tearDownClass(cls):
        cls.site.stop(); cls.browser.close(); cls.pw.stop()

    def test_the_limit_is_measured_on_the_trimmed_text(self):
        errors = []
        pg = self.browser.new_page(viewport={"width": 390, "height": 844})
        pg.on("pageerror", lambda e: errors.append(str(e)))
        try:
            pg.goto(self.site.base)
            pg.wait_for_selector(".board")
            # the textarea must not stop a paste before the limit the engine applies
            pg.click("[data-view=data]")
            pg.wait_for_selector("[data-resume-form] textarea")
            self.assertGreater(pg.eval_on_selector("[data-resume-form] textarea", "el => el.maxLength"), LIMIT)
            res = pg.evaluate(RESUME_CHECK)
        finally:
            pg.close()
        self.assertEqual(errors, [])
        # 40,000 characters plus trailing whitespace or newlines is accepted and stored trimmed
        self.assertEqual((res["atLimit"]["status"], res["atLimit"]["body"]["text"]), (200, "x" * LIMIT))
        self.assertEqual((res["storedLength"], res["storedIsTrimmed"], res["storedIsTheText"]), (LIMIT, True, True))
        # 40,001 after trimming is refused with the message the Python service gives
        self.assertEqual((res["over"]["status"], res["over"]["body"]["error"]), (400, TOO_LONG))
        self.assertEqual((res["keptLength"], res["keptIsTheText"]), (LIMIT, True))
        # whitespace alone is the empty resume
        self.assertEqual((res["whitespace"]["status"], res["whitespace"]["body"]["text"]), (200, ""))


if __name__ == "__main__":
    unittest.main()
