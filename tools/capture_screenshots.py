#!/usr/bin/env python3
"""Regenerate the screenshots README.md and the Play listing point at, from the
sample-data preview. Run ``npm run build`` and ``python preview/build_preview.py``
first; requires Playwright with Chromium (the same browser the repo's browser
tests use).

Usage: python tools/capture_screenshots.py

The Playwright browser is optional in this repo (the test suite skips itself
when it is missing); this script is the same: it prints what to install and
exits rather than failing halfway. When the demo's DOM changes, the selectors
below fail with a pointer to this file rather than writing wrong images.
"""
from __future__ import annotations

import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"  # serve the dist root; preview.html is the sample-data page

# (file, width, height, color scheme, which view)
SHOTS = (
    ("docs/board-light.png", 1280, 900, "light", "board"),
    ("docs/job-light.png", 1280, 900, "light", "job"),
    ("docs/job-dark.png", 1280, 900, "dark", "job"),
    ("docs/job-full-dark.png", 1280, 900, "dark", "job"),
    ("docs/pulse-phone.png", 400, 1200, "dark", "pulse"),
)

JOB_CARD = "[data-job-card], .job-card, [draggable=true]"


def serve() -> tuple[str, ThreadingHTTPServer]:
    handler = partial(SimpleHTTPRequestHandler, directory=str(DIST))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}/preview.html", server


def capture(base: str) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            for file, width, height, scheme, view in SHOTS:
                page = browser.new_page(
                    viewport={"width": width, "height": height}, color_scheme=scheme
                )
                page.goto(base)
                page.wait_for_load_state("networkidle")
                if view == "job":
                    card = page.locator(JOB_CARD).first
                    if card.count() == 0:
                        raise RuntimeError(
                            f"no job card in the demo; adjust JOB_CARD in {__file__}"
                        )
                    card.click()
                    page.wait_for_load_state("networkidle")
                elif view == "pulse":
                    page.get_by_text("Pulse", exact=True).first.click()
                    page.wait_for_load_state("networkidle")
                page.screenshot(path=str(ROOT / file))
                page.close()
        finally:
            browser.close()


def main() -> None:
    if not (DIST / "preview.html").exists():
        sys.exit(
            "dist/preview.html is missing; run `npm run build` and "
            "`python preview/build_preview.py` first."
        )
    try:
        import playwright  # noqa: F401
    except ImportError:
        sys.exit(
            "Playwright is not installed. Run `pip install playwright` and "
            "`python -m playwright install chromium`, then rerun."
        )
    base, server = serve()
    try:
        capture(base)
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
