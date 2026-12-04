"""Item #164: every read and write used to open its own IndexedDB connection and never close it, so a
long session left one open connection per change and a later schema upgrade could sit onblocked. These
tests read src/engine/store.ts directly (like test_move_guards.py), pinning that load, save, loadMeta
and saveMeta all run through the one helper that closes its connection in a finally.

Issue #544 (Tier 2): read() checked only that jobs and events were arrays, so a record holding a null job
or a job with a string stage passed it, then threw in local.ts's view() on the first render and left a
blank app with no way back. UnreadableRecords runs the real load() in node against a stubbed IndexedDB
and localStorage, so the whole path is exercised: the record is refused, keep() sets it aside under
jobledger.data.corrupt, announce() flags the page for the notice, and the app opens empty.
"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

STORE_PATH = Path(__file__).resolve().parent.parent / "src" / "engine" / "store.ts"
CALLERS = ("load", "save", "loadMeta", "saveMeta")
NODE = shutil.which("node")

# Runs load() from src/engine/store.ts once per record handed in on stdin, with the two stores faked:
# IndexedDB answers with that record as the data key ('data', store.ts's own KEY), localStorage is an
# empty Map. Each result reports what load() returned, the kept copy's text, and whether announce()
# flagged the page.
READ_CHECK = r"""
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
let ts;
try { ts = require('typescript'); } catch { ts = require(process.env.TS_PATH || '/home/claude/.npm-global/lib/node_modules/typescript'); }
const cache = new Map();
function load(p) {
  if (cache.has(p)) return cache.get(p).exports;
  const mod = { exports: {} };
  cache.set(p, mod);
  const out = ts.transpileModule(fs.readFileSync(p, 'utf8'), { compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS } }).outputText;
  const req = (s) => load(path.resolve(path.dirname(p), s.replace(/\.js$/, '') + '.ts'));
  vm.runInThisContext('(function(exports, require, module){' + out + '\n})')(mod.exports, req, mod);
  return mod.exports;
}
const engine = load(path.resolve(process.argv[1]));
const KEY = 'data', AT = 'saved_at', CORRUPT = 'jobledger.data.corrupt';
let ls;
// A request object shaped like IndexedDB's: its handlers are assigned after the call returns, so it
// answers on the next tick, the way the real one answers in a later task.
function reply(result) {
  const req = { result, error: null };
  setImmediate(() => { if (req.onsuccess) req.onsuccess(); });
  return req;
}
function reset(record) {
  ls = new Map();
  globalThis.localStorage = { getItem: (k) => (ls.has(k) ? ls.get(k) : null), setItem: (k, v) => { ls.set(k, String(v)); }, removeItem: (k) => { ls.delete(k); } };
  globalThis.CustomEvent = class { constructor(type) { this.type = type; } };
  globalThis.window = { dispatchEvent: () => true };
  const store = { get: (k) => reply(k === KEY ? record : k === AT ? 1 : undefined) };
  const db = { close: () => {}, transaction: () => ({ objectStore: () => store }) };
  globalThis.indexedDB = { open: () => reply(db) };
}
const records = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const out = [];
  for (const record of records) {
    reset(record);
    const data = await engine.load();
    out.push({ data, corrupt: ls.has(CORRUPT) ? ls.get(CORRUPT) : null, announced: !!globalThis.window.__JL_CORRUPT__ });
  }
  process.stdout.write(JSON.stringify(out));
})().catch((err) => { console.error(err); process.exit(1); });
"""

NOW = 1_800_000_000  # 2027-01-15 08:00 UTC, the fixed start tests/test_service.py uses
EMPTY = {"app": "jobledger", "version": 1, "jobs": [], "events": [], "contacts": [], "prep": [], "interviews": [], "resume": ""}


def make_job(**kw):
    job = {"id": 1, "company": "Initech", "title": "Analyst", "location": "", "pay": "", "url": "", "posted_on": "",
           "description": "", "source": "", "stage": 1, "max_stage": 1, "closed_reason": None, "follow_up_on": None,
           "stage_changed_at": NOW, "created_at": NOW, "updated_at": NOW}
    job.update(kw)
    return job


def make_record(**kw):
    record = {"app": "jobledger", "version": 1, "jobs": [make_job()], "events": [], "contacts": [], "prep": [],
              "interviews": [], "resume": ""}
    record.update(kw)
    return record


# Records whose lists are lists but whose entries the engine cannot render: exactly the shapes that
# used to get past read() and throw in local.ts's view().
UNREADABLE = {
    "null job": make_record(jobs=[None]),
    "string stage": make_record(jobs=[make_job(stage="Applied")]),
    "null event": make_record(events=[None]),
}
VALID = make_record()


class StoreConnections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = STORE_PATH.read_text(encoding="utf-8")

    def body_of(self, name):
        """A function's own source, from its declaration to the first unindented closing brace."""
        m = re.search(r"^(?:export )?(?:async )?function %s\b[\s\S]*?^\}\n" % name, self.src, re.M)
        self.assertIsNotNone(m, "store.ts declares no function %s" % name)
        return m.group(0)

    def test_every_read_and_write_runs_through_the_closing_helper(self):
        for name in CALLERS:
            with self.subTest(name=name):
                self.assertIn("withDb(", self.body_of(name))

    def test_the_helper_closes_its_connection_in_a_finally(self):
        helper = self.body_of("withDb")
        # The close sits in the finally, so it runs when the work rejects as well as when it returns.
        self.assertRegex(helper, r"finally \{[^}]*close\(db\);")
        self.assertLess(helper.index("const db = await open();"), helper.index("finally {"))

    def test_no_connection_is_opened_outside_the_helper(self):
        self.assertEqual(self.src.count("await open()"), 1)
        self.assertIn("await open()", self.body_of("withDb"))
        self.assertEqual(self.src.count("indexedDB.open("), 1)

    def test_closing_a_connection_that_is_already_gone_does_not_throw(self):
        closer = self.body_of("close")
        # A throw out of the finally would replace the real error of the call it runs in.
        self.assertRegex(closer, r"try \{[^}]*db\.close\(\);[^}]*\} catch")


class UnreadableRecords(unittest.TestCase):
    """Issue #544: a saved record that is the right shape but holds an entry the engine cannot read is
    refused at load like any other unreadable one, kept, and offered back, instead of blanking the app.
    The engine runs for real here, against the two stores faked, so the keep()/announce() path is the
    one the phone takes."""

    @classmethod
    def setUpClass(cls):
        cls.records = dict(UNREADABLE, **{"valid record": VALID})
        if not NODE:
            raise unittest.SkipTest("needs node")
        proc = subprocess.run([NODE, "-e", READ_CHECK, str(STORE_PATH)],
                              input=json.dumps(list(cls.records.values())), capture_output=True, text=True, timeout=120)
        if proc.returncode and "Cannot find module" in proc.stderr:
            raise unittest.SkipTest("needs the TypeScript package (`npm ci`)")
        if proc.returncode:
            raise AssertionError(proc.stderr)
        cls.out = dict(zip(cls.records, json.loads(proc.stdout)))

    def test_an_unreadable_entry_is_kept_and_the_app_opens_empty(self):
        for name in UNREADABLE:
            with self.subTest(case=name):
                got = self.out[name]
                self.assertEqual(got["data"], EMPTY, "load() must open empty rather than hand the bad record on")
                self.assertTrue(got["announced"], "the Data-warning notice was not raised")
                self.assertEqual(json.loads(got["corrupt"]), UNREADABLE[name],
                                 "the copy has to be kept untouched for the notice to offer back")

    def test_a_valid_record_loads_unchanged(self):
        got = self.out["valid record"]
        self.assertFalse(got["announced"], "a readable record must not raise the notice")
        self.assertIsNone(got["corrupt"], "a readable record must not be set aside")
        self.assertEqual(got["data"], VALID)


if __name__ == "__main__":
    unittest.main()
