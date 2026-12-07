"""Issue #1079: every workflow installs dependencies from the lockfile, so the deployed bundle is the one CI built and tested.

`npm install` may rewrite package-lock.json and pick different transitive versions than `npm ci`,
so pages.yml built a bundle that ci.yml never tested. These tests read the workflow files directly,
so they run without Node, Playwright or a build: no workflow may call `npm install` (or its `npm i`
alias), and pages.yml must install with `npm ci` and cache npm the way ci.yml does.
"""
import re
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
# `npm install` and its `npm i` alias both rewrite the lockfile; `npm ci` is the only install that does not.
LOCKFILE_REWRITE = re.compile(r"\bnpm\s+(?:install|i)\b")


class WorkflowInstallTests(unittest.TestCase):
    def workflow_files(self):
        files = sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))
        self.assertTrue(files, f"no workflow files found under {WORKFLOWS}")
        return files

    def test_no_workflow_runs_npm_install(self):
        offenders = []
        for path in self.workflow_files():
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                if LOCKFILE_REWRITE.search(line):
                    offenders.append(f"{path.name}:{number}: {line.strip()}")
        self.assertEqual(offenders, [], "use `npm ci` so the lockfile is not rewritten:\n" + "\n".join(offenders))

    def test_pages_builds_from_the_lockfile_with_npm_cache(self):
        text = (WORKFLOWS / "pages.yml").read_text(encoding="utf-8")
        self.assertRegex(text, r"run:\s*npm ci\s*&&\s*npm run typecheck\s*&&\s*npm run build")
        self.assertRegex(text, r"node-version:\s*22,\s*cache:\s*npm")


if __name__ == "__main__":
    unittest.main()
