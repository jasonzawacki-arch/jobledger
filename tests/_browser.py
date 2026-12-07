"""The one place that decides whether a browser test may run.

A browser test needs Playwright and a built bundle. Locally, without either, the test skips as it
always has. CI's browser job sets JL_REQUIRE_BROWSER=1, and there the same missing piece fails the
test instead, so a lost install or build can never turn a browser job green."""
import functools, os, unittest
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None

ROOT = Path(__file__).resolve().parent.parent
MISSING = "browser tests required but Playwright or dist is missing"


def browser_gate(*paths, playwright, required=None, reason="needs playwright and `npm run build`"):
    """Decorator for a test function or TestCase class. `paths` must all exist (the built bundle).
    `required` defaults to JL_REQUIRE_BROWSER=1 in the environment."""
    if required is None:
        required = os.environ.get("JL_REQUIRE_BROWSER") == "1"
    ready = playwright is not None and all(Path(p).exists() for p in paths)

    def decorate(obj):
        if ready:
            return obj
        if not required:
            return unittest.skip(reason)(obj)
        if isinstance(obj, type):
            def setUpClass(cls):
                raise AssertionError(MISSING)
            obj.setUpClass = classmethod(setUpClass)
            return obj

        @functools.wraps(obj)
        def failing(*args, **kwargs):
            raise AssertionError(MISSING)
        return failing
    return decorate


def browser_required(*paths):
    """The gate every browser test in the suite uses."""
    return browser_gate(*paths, playwright=sync_playwright)
