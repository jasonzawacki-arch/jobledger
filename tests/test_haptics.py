"""Browser test: haptics fire only at the call sites SPEC's Haptics standard names (H-1 to H-5).

`haptic()` in src/util.ts calls navigator.vibrate — 20 ms for a 'confirm', 10 ms for a 'tick'
(H-1). This file stubs navigator.vibrate before the app boots, records every pattern, and drives
each surface: one confirm on every H-2 primary confirm, one tick on every H-3 stepper, and nothing
on the H-4 passive reads or on Cancel / the delete confirm's "Keep it".
"""
import os, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DIST = Path(__file__).resolve().parent.parent / "dist" / "index.html"
from tests._browser import browser_required, sync_playwright

from tests.test_api import Server

CONFIRM, TICK = 20, 10

# Runs before the app bundle. `haptic()` no-ops unless navigator.vibrate is a function, so the
# stub both makes it one and records the pattern each call passes (H-1: 20 ms / 10 ms).
STUB = """
(() => {
  const log = [];
  Object.defineProperty(window, '__vibes', { value: log, configurable: true });
  const vibrate = (p) => { log.push(p); return true; };
  try { Object.defineProperty(navigator, 'vibrate', { value: vibrate, configurable: true, writable: true }); }
  catch (e) { try { navigator.vibrate = vibrate; } catch (e2) { /* nothing to stub */ } }
})();
"""


@browser_required(DIST)
class Haptics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close(); cls.pw.stop()

    def setUp(self):
        self.s = Server()
        self.errors = []

    def tearDown(self):
        self.s.stop()

    def page(self):
        ctx = self.browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
        ctx.add_init_script(STUB)
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: self.errors.append(str(e)))
        pg.goto(self.s.base + "/")
        pg.wait_for_selector(".board")
        return pg

    def vibes(self, pg):
        return pg.evaluate("window.__vibes")

    def reset(self, pg):
        # Clear in place: the stub defines __vibes read-only, so reassigning it would silently do nothing.
        pg.evaluate("window.__vibes.length = 0")

    def add(self, pg, company, title):
        """Add a job from the board; add() opens the new job, so this ends on its job view."""
        pg.click("[data-add]")
        pg.fill("input[name=company]", company); pg.fill("input[name=title]", title)
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")

    def test_confirms_fire_one_confirm_and_stage_move_one_tick(self):
        pg = self.page()
        # H-2 "Add an application": one confirm on the Add job submit.
        pg.click("[data-add]")
        pg.fill("input[name=company]", "Haptic Co"); pg.fill("input[name=title]", "Analyst")
        self.reset(pg)
        pg.click("form[data-form=add] button[type=submit]")
        pg.wait_for_selector(".hero h2")
        self.assertEqual(self.vibes(pg), [CONFIRM], "add job")
        # H-4: opening the job's view from the board fires nothing.
        pg.click("[data-go=board]"); pg.wait_for_selector(".board")
        self.reset(pg)
        pg.click(".card >> text=Haptic Co")
        pg.wait_for_selector(".hero h2")
        self.assertEqual(self.vibes(pg), [], "opening a job")
        # H-2 "saving a job": one confirm on the edit form's Save.
        pg.click("[data-edit]"); pg.wait_for_selector("form[data-form=edit]")
        pg.fill("input[name=title]", "Senior Analyst")
        self.reset(pg)
        pg.click("form[data-form=edit] button[type=submit]")
        pg.wait_for_selector("#toast >> text=Saved.")
        self.assertEqual(self.vibes(pg), [CONFIRM], "save edit")
        # H-2 "saving a follow-up date in job view".
        self.reset(pg)
        pg.fill("[data-fu]", "2031-03-04")  # fill on a date input fires the one change the app listens for
        pg.wait_for_selector("#toast >> text=Follow-up date set.")
        self.assertEqual(self.vibes(pg), [CONFIRM], "set follow-up")
        # H-3: the stage track is a stepper — one light tick.
        self.reset(pg)
        pg.click("[data-stage='2']")
        pg.wait_for_selector("[data-stage='2'][aria-pressed='true']")
        self.assertEqual(self.vibes(pg), [TICK], "stage move")
        # H-2 "the delete confirmation": one confirm on Delete.
        pg.click("[data-delete]")
        self.reset(pg)
        pg.click("[data-delete-yes]")
        pg.wait_for_selector(".board")
        self.assertEqual(self.vibes(pg), [CONFIRM], "delete")
        self.assertEqual(self.errors, [])

    def test_passive_reads_and_cancel_fire_none(self):
        pg = self.page()
        self.add(pg, "Quiet Co", "Analyst")  # ends on the job view
        pg.click("[data-go=board]"); pg.wait_for_selector(".board")
        # H-4: opening a job is a passive read.
        self.reset(pg)
        pg.click(".card >> text=Quiet Co")
        pg.wait_for_selector(".hero h2")
        self.assertEqual(self.vibes(pg), [], "opening a job")
        # H-4: switching tabs.
        for v in ("pulse", "data", "board", "job"):
            self.reset(pg)
            pg.click(f"[data-view={v}]")
            self.assertEqual(self.vibes(pg), [], f"tab {v}")
        # H-4: scrolling Pulse.
        pg.click("[data-view=pulse]"); pg.wait_for_selector(".tiles")
        self.reset(pg)
        pg.evaluate("window.scrollTo(0, 400)"); pg.mouse.wheel(0, 300)
        self.assertEqual(self.vibes(pg), [], "scrolling Pulse")
        # H-4: toggling the closed section (closing itself is an H-2 confirm, asserted below).
        pg.click("[data-view=board]")
        pg.click(".card >> text=Quiet Co"); pg.wait_for_selector(".hero h2")
        self.reset(pg)
        pg.click("[data-close=ghosted]"); pg.wait_for_selector(".banner")
        self.assertEqual(self.vibes(pg), [CONFIRM], "close a job")
        pg.click("[data-go=board]"); pg.wait_for_selector(".board")
        self.reset(pg)
        pg.click("[data-toggle-closed]")
        pg.wait_for_selector(".closed-list")
        self.assertEqual(self.vibes(pg), [], "toggle closed")
        # Cancel of the Add job form fires none.
        pg.click("[data-add]"); pg.wait_for_selector("form[data-form=add]")
        self.reset(pg)
        pg.click("[data-cancel-form]")
        pg.wait_for_selector("form[data-form=add]", state="detached")
        self.assertEqual(self.vibes(pg), [], "cancel add form")
        # The delete confirm's "Keep it" is the undo of a delete: no haptic either.
        pg.click(".closed-list .card"); pg.wait_for_selector(".hero h2")
        pg.click("[data-delete]")
        self.reset(pg)
        pg.click("[data-delete-no]")
        self.assertEqual(self.vibes(pg), [], "keep it (undo delete)")
        self.assertEqual(self.errors, [])

    def test_audited_call_sites(self):
        # Every surface the H-2/H-3 checklist names that the audit wired here: Contacted today
        # (both the People panel and the board card), closing a job, add interview, add prep item,
        # the board card's "+1 week follow-up" (a tick), and the restore confirm.
        pg = self.page()
        self.add(pg, "Audit Co", "Analyst")  # job view
        # H-2 add interview
        pg.fill("[data-interview-form] input[name=starts_at]", "2031-05-06T14:30")
        self.reset(pg)
        pg.click("[data-interview-form] button[type=submit]")
        pg.wait_for_selector("#toast >> text=Interview added.")
        self.assertEqual(self.vibes(pg), [CONFIRM], "add interview")
        # H-2 add prep item
        pg.fill("[data-prep-form] input[name=text]", "Bring references")
        self.reset(pg)
        pg.click("[data-prep-form] button[type=submit]")
        pg.wait_for_selector("text=Bring references")
        self.assertEqual(self.vibes(pg), [CONFIRM], "add prep item")
        # H-2 Contacted today (People panel)
        pg.fill("[data-contact-form] input[name=name]", "Dana Lee")
        pg.click("[data-contact-form] button")
        pg.wait_for_selector("text=Dana Lee")
        self.reset(pg)
        pg.click("[data-contacted]")
        pg.wait_for_selector("#toast >> text=Marked contacted today.")
        self.assertEqual(self.vibes(pg), [CONFIRM], "contacted today")
        # H-2 closing a job, then reopen (reopen is the undo of a close: no haptic)
        self.reset(pg)
        pg.click("[data-close=ghosted]")
        pg.wait_for_selector(".banner")
        self.assertEqual(self.vibes(pg), [CONFIRM], "close a job")
        self.reset(pg)
        pg.click("[data-reopen]")
        pg.wait_for_selector(".banner", state="detached")
        self.assertEqual(self.vibes(pg), [], "reopen (undo close)")
        # Board card shortcuts: "+1 week follow-up" ticks (H-3), Contacted today confirms (H-2).
        pg.click("[data-go=board]"); pg.wait_for_selector(".board")
        self.reset(pg)
        pg.click("[data-card-fu]")
        pg.wait_for_selector("#toast >> text=Follow-up set for")
        self.assertEqual(self.vibes(pg), [TICK], "board +1 week follow-up")
        self.reset(pg)
        pg.click("[data-card-contacted]")
        pg.wait_for_selector("#toast >> text=Marked Dana Lee contacted today.")
        self.assertEqual(self.vibes(pg), [CONFIRM], "board contacted today")
        # H-2 the final confirm of the two-step restore.
        pg.click("[data-view=data]")
        with pg.expect_download() as dl:
            pg.click("[data-backup]")
        pg.set_input_files("[data-restore-file]", dl.value.path())
        pg.wait_for_selector("[data-restore-yes]")
        self.reset(pg)
        pg.click("[data-restore-yes]")
        pg.wait_for_selector("#toast >> text=Restored")
        self.assertEqual(self.vibes(pg), [CONFIRM], "restore confirm")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
