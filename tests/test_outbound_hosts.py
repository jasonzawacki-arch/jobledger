"""Item #627: every outbound host the code can call is named in the public privacy page, and the
Google Play entry cannot reach the GitHub release check.

1. Every https:// host literal in src/*.ts and src/engine/*.ts must be in ALLOWED_OUTBOUND_HOSTS and
   named as https://<host> in src/privacy.html. (Literals are checked whether or not they sit in a
   fetch or navigation call: a URL that ships in the bundle can still be reached.)
2. The Play entry (src/boot-play.ts and every module it imports, relative imports only, type-only
   imports skipped) must not contain api.github.com.
"""
import re, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
PRIVACY = SRC / "privacy.html"
PLAY_ENTRY = SRC / "boot-play.ts"

HOST_RE = re.compile(r"https://([a-zA-Z0-9.-]+)")
# Value imports and re-exports with a relative path; `import type` lines are erased at build time.
IMPORT_RE = re.compile(r"""^\s*(?:import|export)\s+(?!type\b)(?:[^'"]*?\sfrom\s+)?['"](\.{1,2}/[^'"]+)['"]""")
PLAY_FORBIDDEN_HOST = "api.github.com"

# The one allowlist of outbound hosts. To allow a new host, add it here AND name it as
# https://<host> in src/privacy.html in the same change; the test fails until both are true.
# Each entry says where the host appears in code.
ALLOWED_OUTBOUND_HOSTS = {
    "api.github.com": "Release check (src/update.ts). The Play build never calls it; see the Play test.",
    "calendar.google.com": "User-tapped 'Add to calendar' link (src/engine/local.ts).",
    "api.anthropic.com": "Wording-suggestion request (src/engine/local.ts). Play does not call it.",
    "www.googleapis.com": "Drive sync API (src/engine/gsync.ts). Unreachable while GOOGLE_CLIENT_ID is empty.",
    "accounts.google.com": "Google sign-in script (src/engine/gsync.ts). Loaded only for Drive sync.",
    "your-computer.tail1234.ts.net": "Example server address in interface placeholder text (src/app.ts). Not a request.",
}


def https_hosts(text):
    return {m.rstrip(".") for m in HOST_RE.findall(text)}


def resolve_import(spec, from_file):
    base = (from_file.parent / re.sub(r"\.js$", "", spec)).resolve()
    return base if base.suffix == ".ts" else base.with_name(base.name + ".ts")


def play_closure():
    """Map each module reachable from the Play entry to the (file, line) that imported it."""
    seen = {PLAY_ENTRY.resolve(): None}
    queue = [PLAY_ENTRY.resolve()]
    while queue:
        current = queue.pop()
        for lineno, line in enumerate(current.read_text(encoding="utf-8").splitlines(), 1):
            m = IMPORT_RE.match(line)
            if not m:
                continue
            target = resolve_import(m.group(1), current)
            if target not in seen:
                seen[target] = (current, lineno)
                queue.append(target)
    return seen


class OutboundHosts(unittest.TestCase):
    def test_every_code_host_is_allowlisted_and_named_in_privacy_page(self):
        privacy_hosts = https_hosts(PRIVACY.read_text(encoding="utf-8"))
        sources = sorted(SRC.glob("*.ts")) + sorted((SRC / "engine").glob("*.ts"))
        self.assertTrue(sources, "no source files found under src/")

        problems = []
        for path in sources:
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for host in https_hosts(line):
                    where = f"{path.relative_to(ROOT)}:{lineno} https://{host}"
                    if host not in ALLOWED_OUTBOUND_HOSTS:
                        problems.append(f"{where} is not in ALLOWED_OUTBOUND_HOSTS (tests/test_outbound_hosts.py)")
                    elif host not in privacy_hosts:
                        problems.append(f"{where} is not named as https://{host} in src/privacy.html")

        for host in sorted(ALLOWED_OUTBOUND_HOSTS):
            if host not in privacy_hosts:
                problems.append(f"ALLOWED_OUTBOUND_HOSTS lists {host}, which src/privacy.html does not name")

        self.assertEqual(problems, [], "outbound hosts not covered by the privacy page:\n" + "\n".join(problems))

    def test_play_entry_cannot_reach_github_release_check(self):
        closure = play_closure()
        self.assertIn(PLAY_ENTRY.resolve(), closure)

        problems = []
        for module in sorted(closure):
            for lineno, line in enumerate(module.read_text(encoding="utf-8").splitlines(), 1):
                if PLAY_FORBIDDEN_HOST in line:
                    problems.append(f"{module.relative_to(ROOT)}:{lineno} contains {PLAY_FORBIDDEN_HOST}")
        self.assertEqual(problems, [], "the Play entry can reach " + PLAY_FORBIDDEN_HOST + ":\n" + "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
