"""Item #88: v1 is file-only. The shipped build carries an empty Google client ID, so Drive sync is not
offered anywhere, and the Data tab offers file backup and restore with no Drive, sign-in or sync copy.
Jason's 2026-12-02 ruling: Drive sync ships later; the sync code stays behind the empty ID."""
import functools, http.server, os, re, threading, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "src" / "engine" / "gsync-config.ts"
APP = ROOT / "dist" / "app"
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None


class ShippedClientId(unittest.TestCase):
    def test_shipped_google_client_id_is_empty(self):
        m = re.search(r"export const GOOGLE_CLIENT_ID\s*=\s*'([^']*)'", CONFIG.read_text())
        self.assertIsNotNone(m, "GOOGLE_CLIENT_ID must be a single-quoted string literal")
        self.assertEqual(m.group(1), "", "v1 is file-only: the shipped GOOGLE_CLIENT_ID must be empty")

    def test_phone_app_bundle_has_no_oauth_client_id(self):
        page = APP / "index.html"
        if not page.exists():
            self.skipTest("run `npm run build` first")
        self.assertNotIn("apps.googleusercontent.com", page.read_text())


class Static:
    """Serves dist/app like GitHub Pages: plain files, nothing else (no /api)."""

    def __init__(self, folder):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(folder))
        handler.log_message = lambda *a: None
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown(); self.httpd.server_close()


@unittest.skipUnless(sync_playwright and (APP / "index.html").exists(), "needs playwright and `npm run build`")
class DataTabIsFileOnly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
        cls.site = Static(APP)

    @classmethod
    def tearDownClass(cls):
        cls.site.stop(); cls.browser.close(); cls.pw.stop()

    def test_no_drive_sign_in_or_sync_copy(self):
        errors = []
        ctx = self.browser.new_context(viewport={"width": 390, "height": 844})
        ctx.route("**/api/**", lambda route: route.abort())  # the phone app never calls a JobLedger server
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(self.site.base); pg.wait_for_selector(".board")
        pg.click("[data-view=data]"); pg.wait_for_selector("h3:text('Your data')")
        body = pg.inner_text("#view").lower()
        for word in ("drive", "sync", "sign in", "sign-in"):
            self.assertNotIn(word, body)
        self.assertEqual(pg.locator("[data-backup]").count(), 1)  # file export stays easy to find
        self.assertEqual(pg.locator("[data-import-file]").count(), 1)  # and CSV import
        self.assertEqual(pg.locator("[data-restore-file]").count(), 1)  # and restore
        ctx.close()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
