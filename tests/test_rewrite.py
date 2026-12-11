import json, shutil, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo root, so `python3 tests/test_rewrite.py` runs like `unittest discover`
from jobledger import rewrite as rw  # noqa: E402

try:
    from tests.test_api import Server, j  # noqa: E402
except ModuleNotFoundError:  # the HTTP endpoint tests below need uvicorn, as test_api does
    Server = j = None

SRC = "Built a Python REST API with SQLite storage and an audit log (side project)"

LOADER = r'''const ts=require('typescript'),fs=require('node:fs'),vm=require('node:vm');
const js=ts.transpileModule(fs.readFileSync(process.argv[1],'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2020,module:ts.ModuleKind.CommonJS}}).outputText;
const m={exports:{}};vm.runInThisContext('(function(exports,require,module){'+js+String.fromCharCode(10)+'})')(m.exports,require,m);
const cases=JSON.parse(fs.readFileSync(0,'utf8'));
process.stdout.write(JSON.stringify(cases.map((args)=>m.exports[process.argv[2]].apply(null,args))));'''


def run_rewrite_engine(fn, cases):
    """Run `fn` from the phone twin (src/engine/rewrite.ts) over `cases` (each a list of arguments) in node.
    Skipped when Node or the TypeScript package is not installed, as in test_engine_parity."""
    node = shutil.which("node")
    if not node or not (ROOT / "node_modules" / "typescript").is_dir():
        raise unittest.SkipTest("node or the typescript package is not installed")
    out = subprocess.run([node, "-e", LOADER, str(ROOT / "src/engine/rewrite.ts"), fn], input=json.dumps(cases),
                         capture_output=True, text=True, timeout=120, cwd=ROOT)
    if out.returncode:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


class Guard(unittest.TestCase):
    def test_accepts_plain_rewording(self):
        ok, _ = rw.guard(SRC, "Built a Python REST API backed by SQLite, with an audit log (side project)")
        self.assertTrue(ok)

    def test_rejects_invented_content(self):
        for bad, why in (
            ("Built a Python REST API serving 10,000 users with an audit log (side project)", "number"),
            ("Built a Python REST API with SQLite on AWS (side project)", "tool"),
            ("Led a team that built a Python REST API at Google", "name"),
            ("Built a Python REST API with 99 percent uptime", "number"),
            ("", "empty"),
            ("Built it.\nAlso did more.", "multiline"),
        ):
            self.assertFalse(rw.guard(SRC, bad)[0], why)

    def test_numbers_already_in_source_are_fine(self):
        self.assertTrue(rw.guard("Wrote 53 automated tests", "Wrote 53 automated tests for the server")[0])

    def test_diff_marks_changes(self):
        parts = rw.diff_parts("Wrote automated tests", "Wrote automated server tests")
        self.assertEqual("".join(p[0] for p in parts).strip(), "Wrote automated server tests")
        self.assertTrue(any(c and "server" in t for t, c in parts))


class GuardNotesAndNumbers(unittest.TestCase):
    """Issue #1270: the prompt tells the model to keep a note like '(side project)', but guard let it
    disappear; a dropped number ('Cut report time 40%' -> 'Cut report time') went through too. Both are
    now refused, in the words the person reads."""

    NOTE_REASON = "The suggestion dropped a note from your line."
    NUMBER_REASON = "The suggestion dropped a number from your line."

    def test_a_dropped_or_reworded_note_is_refused(self):
        for source, rewrite in (
            ("Built a site (side project)", "Built a site."),
            ("Built a site (side project)", "Built a site (Side Project)"),
            ("Built a site (side project) and a bot (open source)", "Built a site (side project) and a bot."),
            (SRC, "Built a Python REST API with SQLite storage and an audit log."),
        ):
            with self.subTest(source=source, rewrite=rewrite):
                self.assertEqual(rw.guard(source, rewrite), (False, self.NOTE_REASON))

    def test_a_kept_note_passes(self):
        for source, rewrite in (
            ("Built a site (side project)", "Built and shipped a site (side project)"),
            (SRC, "Built a Python REST API backed by SQLite, with an audit log (side project)"),
        ):
            with self.subTest(source=source, rewrite=rewrite):
                self.assertEqual(rw.guard(source, rewrite), (True, ""))

    def test_a_dropped_number_is_refused(self):
        for source, rewrite in (
            ("Cut report time 40%", "Cut report time."),
            ("Cut report time 40%", "Cut the time it took to file the report."),
            ("Wrote 53 automated tests", "Wrote automated tests for the server."),
            ("Managed a $1.2M budget", "Managed the team budget."),
        ):
            with self.subTest(source=source, rewrite=rewrite):
                self.assertEqual(rw.guard(source, rewrite), (False, self.NUMBER_REASON))

    def test_a_kept_number_passes(self):
        for source, rewrite in (
            ("Cut report time 40%", "Cut report time by 40 percent"),
            ("Wrote 53 automated tests", "Wrote 53 automated tests for the server"),
        ):
            with self.subTest(source=source, rewrite=rewrite):
                self.assertEqual(rw.guard(source, rewrite), (True, ""))


# (source, suggestion) pairs the UI diffs: an insert, a delete-only, a replace and an unchanged suggestion.
DIFF_CASES = {
    "insert": ("Built a REST API", "Built a Python REST API"),
    "delete": ("Built a Python REST API with SQLite", "Built a Python REST API"),
    "replace": ("Wrote automated tests for the API", "Wrote automated server tests for the API"),
    "unchanged": ("Built a REST API", "built  a  rest api."),
}


class DiffParts(unittest.TestCase):
    def test_pieces_concatenate_to_the_suggestion_with_single_spaces(self):
        for name, (source, rewrite) in DIFF_CASES.items():
            with self.subTest(name):
                parts = rw.diff_parts(source, rewrite)
                self.assertEqual("".join(t for t, _ in parts), " ".join(rewrite.split()))

    def test_replace_flags_only_the_new_words(self):
        source, rewrite = DIFF_CASES["replace"]
        self.assertEqual(rw.diff_parts(source, rewrite), [
            ["Wrote automated ", False], ["server ", True], ["tests for the API", False]])

    def test_insert_and_delete_and_unchanged(self):
        self.assertEqual(rw.diff_parts(*DIFF_CASES["insert"]), [
            ["Built a ", False], ["Python ", True], ["REST API", False]])
        self.assertEqual(rw.diff_parts(*DIFF_CASES["delete"]), [["Built a Python REST API", False]])
        self.assertEqual(rw.diff_parts(*DIFF_CASES["unchanged"]), [["built a rest api.", False]])


class DiffPartsParity(unittest.TestCase):
    """The phone twin (src/engine/rewrite.ts `diffParts`) gives the same pieces for the same inputs.
    Skipped when Node or the TypeScript package is not installed, as in test_engine_parity."""

    def test_phone_pieces_match_python(self):
        cases = list(DIFF_CASES.values())
        self.assertEqual(run_rewrite_engine("diffParts", cases), [rw.diff_parts(s, r) for s, r in cases])


# (source, suggestion) pairs guard answers: a dropped note, a reworded note, a dropped number, an added
# number, and three rewrites that keep what the person wrote.
GUARD_CASES = [
    ("Built a site (side project)", "Built a site."),
    ("Built a site (side project)", "Built a site (Side Project)"),
    ("Cut report time 40%", "Cut report time"),
    ("Managed a $1.2M budget", "Managed the team budget."),
    (SRC, "Built a Python REST API backed by SQLite, with an audit log (side project)"),
    ("Built a site (side project)", "Built and shipped a site (side project)"),
    ("Cut report time 40%", "Cut report time by 40 percent"),
    (SRC, "Built a Python REST API for 10,000 users (side project)"),
]


class GuardParity(unittest.TestCase):
    """Issue #1270: the phone twin (src/engine/rewrite.ts `guard`) refuses and passes the same pairs with
    the same words, so a suggestion made from the phone cannot lose a note or a number either.
    Skipped when Node or the TypeScript package is not installed, as in test_engine_parity."""

    def test_phone_guard_answers_every_pair_like_python(self):
        phone = run_rewrite_engine("guard", [list(case) for case in GUARD_CASES])
        self.assertEqual(phone, [list(rw.guard(s, r)) for s, r in GUARD_CASES])
        reasons = [reason for _, reason in phone]
        self.assertIn("The suggestion dropped a note from your line.", reasons)
        self.assertIn("The suggestion dropped a number from your line.", reasons)
        self.assertTrue(any(r.startswith("The suggestion added a number or version (") for r in reasons))
        self.assertEqual(reasons.count(""), 3)


class Client(unittest.TestCase):
    """The real HTTP client, pointed at a local fake of the Anthropic API (the real one is never called in tests)."""
    def run_fake(self, status, payload):
        import http.server, threading
        seen = {}
        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen["headers"] = {k.lower(): v for k, v in self.headers.items()}; seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(status); self.send_header("Content-Type", "application/json"); self.end_headers()
                self.wfile.write(json.dumps(payload).encode())
            def log_message(self, *a): pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        old = rw.API_URL; rw.API_URL = f"http://127.0.0.1:{srv.server_port}/v1/messages"
        try:
            return seen, lambda: rw.anthropic_rewrite("sk-ant-x", SRC, "Python APIs", model="test-model")
        finally:
            self._restore = (old, srv)

    def tearDown(self):
        if hasattr(self, "_restore"):
            rw.API_URL = self._restore[0]; self._restore[1].shutdown()

    def test_request_shape_and_parse(self):
        seen, call = self.run_fake(200, {"content": [{"type": "text", "text": " Reworded line. "}]})
        self.assertEqual(call(), "Reworded line.")
        self.assertEqual(seen["headers"]["x-api-key"], "sk-ant-x")
        self.assertEqual(seen["body"]["model"], "test-model")
        self.assertIn(SRC, seen["body"]["messages"][0]["content"])
        self.assertIn("Do not add numbers", seen["body"]["system"])

    def test_error_codes(self):
        credit = {"type": "error", "error": {"type": "invalid_request_error",
                  "message": "Your credit balance is too low to access the Anthropic API."}}
        for status, payload, words in (
            (401, {"error": {}}, ("API key",)),
            (429, {"error": {}}, ("rate limit",)),
            (400, credit, ("no credit left",)),
            (400, {"error": {"message": "max_tokens too large"}}, ("could not process",)),
            (500, {"error": {}}, ("had a problem",)),
            (503, {"error": {}}, ("is busy",)),
            (529, {"error": {}}, ("is busy",)),
        ):
            with self.subTest(status=status, payload=payload):
                _, call = self.run_fake(status, payload)
                with self.assertRaises(rw.RewriteError) as cm: call()
                for word in words: self.assertIn(word, str(cm.exception))
                self.assertNotIn(str(status), str(cm.exception))
                self.tearDown(); del self._restore


@unittest.skipUnless(Server, "needs uvicorn, as tests.test_api does")
class Endpoint(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.reply = "Built a Python REST API backed by SQLite, with an audit log (side project)"

        def fake(key, source, requirement):
            self.calls.append((key, source, requirement))
            if isinstance(self.reply, Exception): raise self.reply
            return self.reply
        self.s = Server(rewriter=fake)
        c = self.s.call
        c("PUT", "/api/resume", {"text": "- " + SRC})
        self.jid = j(c("POST", "/api/jobs", {"company": "A", "title": "B", "description": "- Experience building Python REST APIs"}))[1]["id"]
        self.req = "Experience building Python REST APIs"

    def tearDown(self): self.s.stop()

    def post(self, body, key="sk-ant-test"):
        import urllib.request, urllib.error
        r = urllib.request.Request(self.s.base + f"/api/jobs/{self.jid}/rewrite", method="POST", data=json.dumps(body).encode(),
                                   headers={"Content-Type": "application/json", **({"X-Anthropic-Key": key} if key else {})})
        try:
            with urllib.request.urlopen(r) as resp: return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as e: return e.code, json.loads(e.read())

    def test_success_uses_resume_line_not_client_text(self):
        st, out = self.post({"requirement": self.req})
        self.assertEqual((st, out["ok"], out["source"]), (200, True, SRC))
        self.assertEqual(self.calls[0][1], SRC)

    def test_guard_failure_is_reported_not_shown(self):
        self.reply = "Built a Python REST API used by 5,000 people"
        st, out = self.post({"requirement": self.req})
        self.assertEqual((st, out["ok"]), (200, False))
        self.assertNotIn("suggestion", out)

    def test_needs_key_and_known_requirement(self):
        self.assertEqual(self.post({"requirement": self.req}, key="")[0], 400)
        self.assertEqual(self.post({"requirement": self.req}, key="nope")[0], 400)
        self.assertEqual(self.post({"requirement": "something I made up"})[0], 400)
        self.assertEqual(self.calls, [])

    def test_model_errors_become_502(self):
        self.reply = rw.RewriteError("Anthropic did not accept that API key.")
        st, out = self.post({"requirement": self.req})
        self.assertEqual(st, 502); self.assertIn("API key", out["error"])


if __name__ == "__main__":
    unittest.main()
