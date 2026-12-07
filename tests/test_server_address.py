"""The phone's server address (src/engine/server-address.ts `serverBase`, used by connectServer): run in node
on each case below. An address with a password, query or fragment is refused with a sentence that never
repeats the password, so nothing is silently dropped."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
REFUSED = "Enter just the address (for example https://name.tailnet.ts.net). The password goes in the token box, not the address."
FULL = "Enter the full address, starting with https://"
SCHEME = "The address must start with https://, which Tailscale or your cloud host provides."

# (typed address, expected base or the expected error message)
CASES = [
    ("https://name.tailnet.ts.net", "https://name.tailnet.ts.net"),
    ("https://name.tailnet.ts.net/", "https://name.tailnet.ts.net"),
    ("  https://name.tailnet.ts.net  ", "https://name.tailnet.ts.net"),
    ("https://cloud.example.com/jobledger", "https://cloud.example.com/jobledger"),
    ("https://cloud.example.com/jobledger/", "https://cloud.example.com/jobledger"),
    ("https://cloud.example.com/jobledger///", "https://cloud.example.com/jobledger"),
    ("http://localhost:8000", "http://localhost:8000"),
    ("http://localhost:8000/", "http://localhost:8000"),
    ("http://127.0.0.1:8000", "http://127.0.0.1:8000"),
    ("name.tailnet.ts.net", FULL),
    ("name.tailnet.ts.net/jobledger", FULL),
    ("", FULL),
    ("http://name.tailnet.ts.net", SCHEME),
    ("ftp://name.tailnet.ts.net", SCHEME),
    ("https://me:secret@name.tailnet.ts.net", REFUSED),
    ("https://me@name.tailnet.ts.net", REFUSED),
    ("https://:secret@name.tailnet.ts.net", REFUSED),
    ("https://me:secret@name.tailnet.ts.net/jobledger/", REFUSED),
    ("http://me:secret@localhost:8000", REFUSED),
    ("https://name.tailnet.ts.net?token=abc", REFUSED),
    ("https://name.tailnet.ts.net/jobledger?x=1", REFUSED),
    ("https://name.tailnet.ts.net#token", REFUSED),
    ("https://name.tailnet.ts.net/jobledger#frag", REFUSED),
    ("https://me:secret@name.tailnet.ts.net/?k=v#f", REFUSED),
]

RUNNER = r'''const ts=require('typescript'),fs=require('node:fs'),vm=require('node:vm');
const js=ts.transpileModule(fs.readFileSync(process.argv[1],'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;
const m={exports:{}};vm.runInThisContext('(function(exports,require,module){'+js+String.fromCharCode(10)+'})')(m.exports,require,m);
const cases=JSON.parse(fs.readFileSync(0,'utf8'));
process.stdout.write(JSON.stringify(cases.map((a)=>{try{return {ok:m.exports.serverBase(a)};}catch(e){return {err:e.message};}})));'''


@unittest.skipUnless(NODE and (ROOT / "node_modules" / "typescript").is_dir(), "needs node and the typescript package")
class ServerAddressTable(unittest.TestCase):
    def test_table(self):
        out = subprocess.run([NODE, "-e", RUNNER, str(ROOT / "src/engine/server-address.ts")],
                             input=json.dumps([typed for typed, _ in CASES]),
                             capture_output=True, text=True, timeout=120, cwd=ROOT)
        self.assertEqual(out.returncode, 0, out.stderr)
        results = json.loads(out.stdout)
        for (typed, want), got in zip(CASES, results):
            with self.subTest(typed=typed):
                if want.startswith("https://") or want.startswith("http://"):
                    self.assertEqual(got, {"ok": want})
                else:
                    self.assertEqual(got, {"err": want})

    def test_refusal_never_echoes_the_password(self):
        out = subprocess.run([NODE, "-e", RUNNER, str(ROOT / "src/engine/server-address.ts")],
                             input=json.dumps(["https://me:hunter2@name.tailnet.ts.net", "https://x:hunter2@h/?a=hunter2"]),
                             capture_output=True, text=True, timeout=120, cwd=ROOT)
        self.assertEqual(out.returncode, 0, out.stderr)
        for got in json.loads(out.stdout):
            self.assertEqual(got, {"err": REFUSED})
            self.assertNotIn("hunter2", json.dumps(got))


if __name__ == "__main__":
    unittest.main()
