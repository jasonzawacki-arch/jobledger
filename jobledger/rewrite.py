"""Optional wording suggestions using the user's own Anthropic API key.

Off unless the user adds a key. The key is sent with each request, used once and never stored or logged by the server.
The model only ever sees one resume line plus one requirement, and its answer is checked by `guard` before it is shown.
The guard blocks the obvious ways a rewrite can invent things (new numbers, new names or tools) and the ways it can
quietly lose something the person wrote (a bracketed note, a number). It is a safety net, not a proof: the UI always
shows the original line next to the suggestion with every change highlighted.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import urllib.error
import urllib.request
from typing import Callable

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-haiku-5-5"
SYSTEM = (
    "You reword one line from a person's resume so it reads more clearly for one job requirement. "
    "Rules: use only facts already in the line. Do not add numbers, tools, technologies, employers, titles, results or years. "
    "Do not make the work sound bigger than it was. Keep every number and any note such as '(side project)'. "
    "Keep it to one sentence, at most 35 words. "
    "If the line cannot be improved, return it unchanged. Reply with the sentence only."
)

WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9+#./'-]*")
NOTE = re.compile(r"\([^()]*\)")


class RewriteError(Exception):
    """Something went wrong talking to the model; the message is safe to show."""


def _tokens(s: str) -> set[str]:
    return {w.lower().strip(".'-/") for w in WORD.findall(s)}


def _numbers(s: str) -> list[str]:
    """Every word of the line that carries a digit: 40, 53, 1.2M, 2024."""
    return [w for w in WORD.findall(s) if any(ch.isdigit() for ch in w)]


def guard(source: str, rewrite: str) -> tuple[bool, str]:
    """Returns (ok, reason). Rejects rewrites that add numbers, names or tools, drop a note or a number, or that are not one plain sentence."""
    rewrite = rewrite.strip()
    if not rewrite:
        return False, "The suggestion was empty."
    if "\n" in rewrite or len(rewrite) > max(240, int(len(source) * 1.6)):
        return False, "The suggestion was too long or not a single sentence."
    # a note the person wrote in brackets, such as '(side project)', must survive the rewrite word for word
    for note in NOTE.findall(source):
        if note not in rewrite:
            return False, "The suggestion dropped a note from your line."
    src, kept = _tokens(source), _tokens(rewrite)
    # every number is a claim the person made; losing one changes what the line says
    for w in _numbers(source):
        if w.lower().strip(".'-/") not in kept:
            return False, "The suggestion dropped a number from your line."
    for w in _numbers(rewrite):
        if w.lower().strip(".'-/") not in src:
            return False, f"The suggestion added a number or version ({w}) that is not in your line."
    # new capitalized words (names, tools, employers) that are not the first word and not already in the source
    words = WORD.findall(rewrite)
    for w in words[1:]:
        if (w[0].isupper() or (w.isupper() and len(w) > 1)) and w.lower().strip(".'-/") not in src:
            return False, f"The suggestion added a name or tool ({w}) that is not in your line."
    return True, ""


def diff_parts(source: str, rewrite: str) -> list[list]:
    """[text, changed] pieces of the rewrite, marking words that are not in the source line."""
    a, b = source.split(), rewrite.split()
    sm = difflib.SequenceMatcher(a=[w.lower().strip(".,;") for w in a], b=[w.lower().strip(".,;") for w in b], autojunk=False)
    out = []
    for tag, _, _, j1, j2 in sm.get_opcodes():
        if j2 > j1:
            # a space after every piece but the last, so the UI can concatenate them
            if out:
                out[-1][0] += " "
            out.append([" ".join(b[j1:j2]), tag != "equal"])
    return out


def _is_billing_error(e: urllib.error.HTTPError) -> bool:
    """A 400 from Anthropic whose body says the account is out of credit or has a billing problem."""
    try:
        text = e.read().decode("utf-8", "replace").lower()
    except OSError:
        return False
    return "credit" in text or "billing" in text


def anthropic_rewrite(api_key: str, source: str, requirement: str, model: str | None = None, timeout: float = 30) -> str:
    body = {
        "model": model or os.environ.get("JL_MODEL", DEFAULT_MODEL),
        "max_tokens": 200,
        "system": SYSTEM,
        "messages": [{"role": "user", "content": f"Job requirement: {requirement}\n\nResume line: {source}"}],
    }
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), method="POST", headers={
        "x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise RewriteError("Anthropic did not accept that API key.") from None
        if e.code == 429:
            raise RewriteError("Anthropic says you are over your rate limit. Try again in a minute.") from None
        if e.code == 400 and _is_billing_error(e):
            raise RewriteError("Your Anthropic account has no credit left.") from None
        if e.code in (503, 529):
            raise RewriteError("Anthropic is busy. Try again in a minute.") from None
        if e.code >= 500:
            raise RewriteError("Anthropic had a problem. Try again later.") from None
        raise RewriteError("Anthropic could not process that request.") from None
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise RewriteError("Could not reach Anthropic from the server.") from None
    try:
        return "".join(b["text"] for b in data["content"] if b.get("type") == "text").strip()
    except (KeyError, TypeError):
        raise RewriteError("Anthropic sent a reply this app could not read.") from None


Rewriter = Callable[[str, str, str], str]  # (api_key, source line, requirement) -> suggestion
