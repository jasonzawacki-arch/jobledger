"""Browser tests for the in-app update prompt (Issue #26): the app checks the public
GitHub Releases feed at most once a day on launch and shows a slim, dismissible banner
when a newer applicable release exists. Issue #29 adds banner persistence: a discovered,
undismissed release keeps prompting on same-day relaunches from a revalidated local
cache, with no second feed request. The feed is mocked with Playwright route
interception on the api.github.com releases URL — the repo currently has zero releases,
so an empty or unreachable feed must stay silent (the designed behavior today).
Run against the phone build (dist/app), which is one of the builds that still checks the
feed; the Play build returns before any request (Issue #405, covered in tests/test_play.py).
Skipped when Playwright or the built files are missing."""
import functools, http.server, json, re, threading, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "dist" / "app"
# A regex route pattern, not a glob: the glob form did not match the feed URL in
# this environment (the unmocked request escaped to the network and failed).
RELEASES_RE = re.compile(r"api\.github\.com/repos/jasonzawacki-arch/jobledger/releases")
# The fake clock's start for the deadline test (Issue #846); any fixed instant works.
CLOCK_START = datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc)
from tests._browser import browser_required, sync_playwright


class Static:
    """Serves a folder like a Capacitor host would: plain files, nothing else (no /api)."""

    def __init__(self, folder):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(folder))
        handler.log_message = lambda *a: None
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown(); self.httpd.server_close()


def release(tag, prerelease=False, with_asset=True):
    return {
        "tag_name": tag,
        "name": f"JobLedger {tag}",
        "html_url": f"https://github.com/jasonzawacki-arch/jobledger/releases/tag/{tag}",
        "body": f"Release notes for {tag}.",
        "prerelease": prerelease,
        "draft": False,
        "assets": ([{"name": "jobledger.apk",
                     "browser_download_url":
                     f"https://github.com/jasonzawacki-arch/jobledger/releases/download/{tag}/jobledger.apk"}]
                   if with_asset else []),
    }


@browser_required(APP / "index.html")
class UpdatePrompt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=__import__("os").environ.get("CHROMIUM") or None)
        cls.site = Static(APP)

    @classmethod
    def tearDownClass(cls):
        cls.site.stop(); cls.browser.close(); cls.pw.stop()

    def setUp(self):
        self.errors = []
        # The phone build registers a service worker, and a request a worker controls is not
        # routable by page.route(); nothing here needs offline caching, so block the worker.
        self.ctx = self.browser.new_context(viewport={"width": 390, "height": 844}, service_workers="block")
        self.feed = []          # mutable: a test can swap what the mocked feed returns
        self.feed_hits = 0
        self.feed_mode = "json"  # "json" | "http500" | "abort" | "hang"

    def tearDown(self):
        self.ctx.close()

    def open(self, fake_clock=False):
        pg = self.ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        if fake_clock:
            # Issue #846: a frozen clock, so the 10 s feed deadline fires only when the test says so.
            pg.clock.install(time=CLOCK_START)
            pg.clock.pause_at(CLOCK_START + timedelta(seconds=1))

        def handle(route):
            self.feed_hits += 1
            if self.feed_mode == "hang":
                return  # never answered: the request stays pending until the page gives up
            if self.feed_mode == "abort":
                route.abort()
            elif self.feed_mode == "http500":
                route.fulfill(status=500, content_type="application/json", body="{}")
            else:
                route.fulfill(status=200, content_type="application/json", body=json.dumps(self.feed))

        pg.route(RELEASES_RE, handle)
        pg.goto(self.site.base)
        pg.wait_for_selector(".board")
        return pg

    def assert_silent(self, pg):
        pg.wait_for_timeout(900)  # the launch check has had ample time to (not) prompt
        self.assertIsNone(pg.query_selector(".update-banner"), "no update banner should be shown")
        self.assertFalse(self.errors, self.errors)

    def test_banner_appears_for_newer_release(self):
        self.feed = [release("v0.2.0")]
        pg = self.open()
        pg.wait_for_selector(".update-banner", timeout=5000)
        text = pg.inner_text(".update-banner")
        self.assertIn("Update available", text)
        self.assertIn("0.2.0", text)
        info = pg.get_attribute("[data-update-info]", "href")
        self.assertEqual(info, "https://github.com/jasonzawacki-arch/jobledger/releases/tag/v0.2.0")
        go = pg.get_attribute("[data-update-go]", "href")
        self.assertEqual(go, "https://github.com/jasonzawacki-arch/jobledger/releases/download/v0.2.0/jobledger.apk")
        self.assertIsNotNone(pg.query_selector("[data-update-dismiss]"), "banner needs a dismiss control")
        self.assertGreaterEqual(self.feed_hits, 1)
        self.assertFalse(self.errors, self.errors)

    def test_update_button_falls_back_to_release_page_without_assets(self):
        self.feed = [release("v0.2.0", with_asset=False)]
        pg = self.open()
        pg.wait_for_selector(".update-banner", timeout=5000)
        go = pg.get_attribute("[data-update-go]", "href")
        self.assertEqual(go, "https://github.com/jasonzawacki-arch/jobledger/releases/tag/v0.2.0")
        self.assertFalse(self.errors, self.errors)

    def test_dismiss_snoozes_that_version(self):
        self.feed = [release("v0.2.0")]
        pg = self.open()
        pg.wait_for_selector(".update-banner", timeout=5000)
        pg.click("[data-update-dismiss]")
        pg.wait_for_selector(".update-banner", state="detached", timeout=5000)
        # Simulate the next day (past the daily-check gate): the snooze alone must
        # suppress the same version even though the feed is checked again.
        pg.evaluate("localStorage.removeItem('jobledger.update.lastCheck')")
        pg.reload(); pg.wait_for_selector(".board")
        self.assertGreaterEqual(self.feed_hits, 1)
        self.assert_silent(pg)
        self.assertEqual(pg.evaluate("localStorage.getItem('jobledger.update.snoozed')"), "0.2.0")

    def test_newer_version_reprompts_after_snooze(self):
        self.feed = [release("v0.2.0")]
        pg = self.open()
        pg.wait_for_selector(".update-banner", timeout=5000)
        pg.click("[data-update-dismiss]")
        pg.wait_for_selector(".update-banner", state="detached", timeout=5000)
        self.feed = [release("v0.3.0"), release("v0.2.0")]
        pg.evaluate("localStorage.removeItem('jobledger.update.lastCheck')")
        pg.reload(); pg.wait_for_selector(".board")
        pg.wait_for_selector(".update-banner", timeout=5000)
        self.assertIn("0.3.0", pg.inner_text(".update-banner"))
        self.assertFalse(self.errors, self.errors)

    def test_banner_persists_on_same_day_relaunch_without_dismissal(self):
        # Issue #29: a discovered, undismissed release must still prompt on a
        # same-day relaunch, served from the local cache — the 24h throttle
        # must not make the banner vanish, and must not be bypassed either.
        self.feed = [release("v0.2.0")]
        pg = self.open()
        pg.wait_for_selector(".update-banner", timeout=5000)
        hits_after_first = self.feed_hits
        self.assertGreaterEqual(hits_after_first, 1)
        pg.reload(); pg.wait_for_selector(".board")
        pg.wait_for_selector(".update-banner", timeout=5000)
        self.assertIn("0.2.0", pg.inner_text(".update-banner"))
        go = pg.get_attribute("[data-update-go]", "href")
        self.assertEqual(go, "https://github.com/jasonzawacki-arch/jobledger/releases/download/v0.2.0/jobledger.apk")
        self.assertEqual(self.feed_hits, hits_after_first,
                         "the persistent banner must come from cache, not a second feed request")
        # Advance past the daily gate with a later version in the feed: the
        # cached prompt is superseded by the newer release.
        self.feed = [release("v0.3.0"), release("v0.2.0")]
        pg.evaluate("localStorage.removeItem('jobledger.update.lastCheck')")
        pg.reload(); pg.wait_for_selector(".board")
        pg.wait_for_selector(".update-banner", timeout=5000)
        self.assertIn("0.3.0", pg.inner_text(".update-banner"))
        self.assertGreater(self.feed_hits, hits_after_first)
        self.assertFalse(self.errors, self.errors)

    def test_dismissed_banner_stays_gone_on_same_day_relaunch(self):
        # Issue #29 counterpart: persistence must not resurrect a dismissal.
        self.feed = [release("v0.2.0")]
        pg = self.open()
        pg.wait_for_selector(".update-banner", timeout=5000)
        hits_after_first = self.feed_hits
        pg.click("[data-update-dismiss]")
        pg.wait_for_selector(".update-banner", state="detached", timeout=5000)
        pg.reload(); pg.wait_for_selector(".board")
        self.assert_silent(pg)
        self.assertEqual(self.feed_hits, hits_after_first,
                         "a dismissed same-day relaunch must not re-fetch either")

    def test_tampered_cached_release_is_ignored(self):
        # Issue #29: the cache is revalidated, never trusted blindly — an
        # entry with non-http(s) URLs must not produce a banner at all.
        self.feed = []
        pg = self.open()
        self.assert_silent(pg)
        pg.evaluate("""localStorage.setItem('jobledger.update.cached', JSON.stringify({
          version: '9.9.9', tag: 'v9.9.9',
          htmlUrl: 'javascript:alert(1)', downloadUrl: 'javascript:alert(2)',
          notes: '', prerelease: false }))""")
        pg.reload(); pg.wait_for_selector(".board")
        self.assert_silent(pg)

    def test_check_runs_at_most_once_a_day(self):
        self.feed = [release("v0.2.0")]
        pg = self.open()
        pg.wait_for_selector(".update-banner", timeout=5000)
        hits_after_first = self.feed_hits
        self.assertEqual(hits_after_first, 1, "the launch check makes exactly one feed request")
        pg.reload(); pg.wait_for_selector(".board")
        pg.wait_for_timeout(900)
        self.assertEqual(self.feed_hits, hits_after_first,
                         "a second launch the same day must not re-fetch the feed")

    def test_hung_feed_gives_up_at_the_deadline_and_keeps_the_cache(self):
        # Issue #846: a feed that never answers (captive portal, dead mobile link) must not
        # hold the check open. At the 10 s deadline the request is aborted, the same as an
        # offline failure: the revalidated cached release is shown and the cache is untouched.
        self.feed = [release("v0.2.0")]
        first = self.open()
        first.wait_for_selector(".update-banner", timeout=5000)
        cached_before = first.evaluate("localStorage.getItem('jobledger.update.cached')")
        self.assertIsNotNone(cached_before)
        first.evaluate("localStorage.removeItem('jobledger.update.lastCheck')")  # the next launch is a new day's check

        self.feed_mode = "hang"
        self.feed_hits = 0
        pg = self.open(fake_clock=True)
        pg.wait_for_timeout(300)  # let the launch check issue its request
        self.assertEqual(self.feed_hits, 1, "the launch check makes exactly one feed request")
        pg.clock.run_for(9_000)
        self.assertIsNone(pg.query_selector(".update-banner"),
                          "the check must still be waiting before the deadline")
        pg.clock.run_for(1_000)  # the 10 s deadline passes
        pg.wait_for_selector(".update-banner", timeout=5000)
        self.assertIn("0.2.0", pg.inner_text(".update-banner"))
        self.assertEqual(pg.evaluate("localStorage.getItem('jobledger.update.cached')"), cached_before,
                         "a timed-out check must leave the cached release untouched")
        self.assertEqual(self.feed_hits, 1)
        self.assertFalse(self.errors, self.errors)

    def test_empty_feed_stays_silent(self):
        self.feed = []  # the repo's real state today: zero releases
        pg = self.open()
        self.assert_silent(pg)
        self.assertGreaterEqual(self.feed_hits, 1, "the check should still have run")

    def test_failed_feed_stays_silent(self):
        self.feed_mode = "http500"
        pg = self.open()
        self.assert_silent(pg)
        self.assertGreaterEqual(self.feed_hits, 1)

    def test_unreachable_feed_stays_silent(self):
        self.feed_mode = "abort"  # offline / unreachable
        pg = self.open()
        self.assert_silent(pg)
        self.assertGreaterEqual(self.feed_hits, 1)

    def test_same_and_older_releases_stay_silent(self):
        self.feed = [release("v0.1.0"), release("v0.0.9")]  # current version is 0.1.0 (package.json)
        pg = self.open()
        self.assert_silent(pg)

    def test_stable_build_ignores_prereleases(self):
        # The shipped version 0.1.0 has no prerelease suffix, so it is the stable
        # channel: a newer pre-release alone must not prompt...
        self.feed = [release("v0.2.0-beta.1", prerelease=True)]
        pg = self.open()
        self.assert_silent(pg)

    def test_stable_build_offers_newest_stable_not_newer_prerelease(self):
        self.feed = [release("v0.3.0-beta.1", prerelease=True), release("v0.2.0")]
        pg = self.open()
        pg.wait_for_selector(".update-banner", timeout=5000)
        text = pg.inner_text(".update-banner")
        self.assertIn("0.2.0", text)
        self.assertNotIn("0.3.0", text)
        self.assertFalse(self.errors, self.errors)

    def test_prerelease_suffix_versions_compare_correctly(self):
        # 0.2.0-beta.2 is newer than 0.2.0-beta.1 but both are pre-releases, so on the
        # stable channel neither prompts; a stable 0.2.0 outranks its own betas.
        self.feed = [release("v0.2.0-beta.2", prerelease=True), release("v0.2.0-beta.1", prerelease=True)]
        pg = self.open()
        self.assert_silent(pg)


if __name__ == "__main__":
    unittest.main()
