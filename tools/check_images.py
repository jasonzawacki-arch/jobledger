#!/usr/bin/env python3
"""Fail if a referenced doc image is missing, or if the docs still describe the
removed glass/blur look.

Reads README.md and docs/play-listing-copy.md, collects every Markdown image
(``![alt](path)``) and inline ``<img src="...">``, and requires each
repo-relative path to exist on disk. Also fails on the words "glass" and
"blur", which the interface dropped in #87: any surviving mention in these
docs is a stale description, not a feature note.

Run with ``python tools/check_images.py``; exits 0 when green, 1 otherwise.
CI's python job runs it, and ``tests/test_check_images.py`` exercises it against
a temporary copy of the docs.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ("README.md", "docs/play-listing-copy.md")
FORBIDDEN = ("glass", "blur")
MD_IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
HTML_IMAGE = re.compile(r"<img\b[^>]*\bsrc=[\"']([^\"']+)[\"']", re.IGNORECASE)
REMOTE = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)


def image_refs(text: str) -> list[str]:
    """Every image path the text points at, Markdown or inline HTML."""
    refs = [match.group(1) for match in MD_IMAGE.finditer(text)]
    refs += [match.group(1) for match in HTML_IMAGE.finditer(text)]
    return refs


def violations(root: Path = ROOT) -> list[str]:
    """Every problem the docs under ``root`` have: missing image, stale look word."""
    failures: list[str] = []
    for rel in DOCS:
        text = (root / rel).read_text(encoding="utf-8")
        for ref in image_refs(text):
            # Absolute URLs and protocol-relative links are not repo paths.
            if REMOTE.match(ref) or ref.startswith("//"):
                continue
            if not (root / ref).exists():
                failures.append(f"{rel}: missing image {ref}")
        lower = text.lower()
        for word in FORBIDDEN:
            if word in lower:
                failures.append(f'{rel}: describes the removed look (found "{word}")')
    return failures


def main(root: Path = ROOT) -> int:
    failures = violations(root)
    for failure in failures:
        print(failure, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
