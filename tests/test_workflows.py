"""Issue #1079: a workflow must install from the lockfile with `npm ci`, never `npm install`.

`npm install` can rewrite package-lock.json and pick different transitive versions than the
`npm ci` that ci.yml tests against, so the deployed bundle would not be what CI built. This guard
fails the build if any workflow under .github/workflows/ runs `npm install` (or its `npm i` alias).
"""
import re
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
NPM_INSTALL = re.compile(r"\bnpm\s+(install|i)\b")


class WorkflowLockfileTest(unittest.TestCase):
    def test_no_workflow_runs_npm_install(self):
        files = sorted(WORKFLOWS.glob("*.yml")) + sorted(WORKFLOWS.glob("*.yaml"))
        self.assertTrue(files, "no workflows found under .github/workflows/")
        offenders = []
        for path in files:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if NPM_INSTALL.search(line):
                    offenders.append("%s:%d: %s" % (path.name, number, line.strip()))
        self.assertEqual(offenders, [], "workflows must use `npm ci`, not `npm install`")


if __name__ == "__main__":
    unittest.main()
