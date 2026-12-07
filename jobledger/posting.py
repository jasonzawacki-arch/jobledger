"""Fill in a job from its posting link.

Most job sites (Greenhouse, Lever, Workday, Indeed, company career pages) embed the posting as schema.org
JobPosting data for search engines. We read that first; otherwise we fall back to the page title and description.

The server fetches the page, so the address is checked first: only http(s), and never an address on this
computer or the local network (that would let a pasted link probe your router or other devices). Redirects
are checked the same way. Each request connects to the address that was checked, so a name cannot switch to a
local one between the check and the download. The download is size-capped, and nothing is fetched unless you ask.
"""
from __future__ import annotations

import codecs
import datetime as dt
import html
import http.client
import ipaddress
import json
import math
import re
import socket
import ssl
from html.parser import HTMLParser
from typing import Callable, Optional
from urllib.parse import urljoin, urlsplit

MAX_BYTES = 3_000_000
TIMEOUT = 12
MAX_REDIRECTS = 5
CHARSET_SNIFF_BYTES = 2048  # how far into the body we look for <meta charset> when the header names none
_HEADER_CHARSET = re.compile(r"charset\s*=\s*[\"']?\s*([\w.:-]+)", re.I)
_META_CHARSET = re.compile(rb"<meta\b[^>]*?charset\s*=\s*[\"']?\s*([A-Za-z0-9_.:-]+)", re.I)
UA = "Mozilla/5.0 (JobLedger; personal job tracker) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129 Safari/537.36"


class PostingError(Exception):
    """Something the user can act on: a bad link, a blocked address, or a page that could not be read."""


# ---------- address checks

Resolver = Callable[[str], list[str]]


def _resolve(host: str) -> list[str]:
    return sorted({ai[4][0] for ai in socket.getaddrinfo(host, None)})


def check_url(url: str, resolve: Resolver = _resolve) -> str:
    """Returns the URL if it is safe to fetch, otherwise raises PostingError saying why."""
    return _check(url, resolve)[0]


def _check(url: str, resolve: Resolver) -> tuple[str, str]:
    """Like check_url, and also returns the address to connect to (the one every check passed)."""
    if not isinstance(url, str) or not url.strip():
        raise PostingError("Paste the posting's web address")
    url = url.strip()
    if len(url) > 2000:
        raise PostingError("That link is too long")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise PostingError("Use a link that starts with http:// or https://")
    host = parts.hostname
    if not host:
        raise PostingError("That link has no site name")
    if parts.username or parts.password:
        raise PostingError("Links with a user name or password are not allowed")
    try:
        parts.port
    except ValueError:
        raise PostingError("That link has a bad port number") from None
    try:
        addrs = [host] if _is_ip(host) else resolve(host)
    except (socket.gaierror, UnicodeError, OSError):
        raise PostingError("Could not find that site. Check the link.") from None
    if not addrs:
        raise PostingError("Could not find that site. Check the link.")
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif isinstance(ip, ipaddress.IPv6Address) and _embedded_ipv4(ip) is not None:
            ip = _embedded_ipv4(ip)
        if not ip.is_global or ip.is_multicast:
            raise PostingError("That address is on this computer or your local network, so it is not fetched")
    return url, addrs[0]


_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
_SIX_TO_FOUR = ipaddress.IPv6Network("2002::/16")
_IPV4_COMPATIBLE = ipaddress.IPv6Network("::/96")


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> Optional[ipaddress.IPv4Address]:
    """The IPv4 address inside a NAT64, 6to4 or IPv4-compatible IPv6 address, or None for any other address."""
    if ip in _NAT64 or ip in _IPV4_COMPATIBLE:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip in _SIX_TO_FOUR:
        return ipaddress.IPv4Address((int(ip) >> 80) & 0xFFFFFFFF)
    return None


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


# ---------- fetching

class _PinnedHTTP(http.client.HTTPConnection):
    """Connects to the approved address; the Host header still carries the name."""

    def __init__(self, host: str, ip: str, **kw):
        super().__init__(host, **kw)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _PinnedHTTPS(_PinnedHTTP):
    """Connects to the approved address; TLS checks the certificate and SNI against the name."""

    def connect(self):
        raw = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=self.host)


Fetcher = Callable[[str, str], tuple[int, dict, bytes]]


def _http_get(url: str, ip: str) -> tuple[int, dict, bytes]:
    parts = urlsplit(url)
    secure = parts.scheme == "https"
    conn_cls = _PinnedHTTPS if secure else _PinnedHTTP
    conn = conn_cls(parts.hostname, ip, port=parts.port or (443 if secure else 80), timeout=TIMEOUT)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    try:
        conn.request("GET", target, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
                                             "Accept-Language": "en-US,en;q=0.8"})
        r = conn.getresponse()
        body = r.read(MAX_BYTES + 1)
        return r.status, {k.lower(): v for k, v in r.getheaders()}, body
    finally:
        conn.close()


def _decode(body: bytes, ctype: str) -> str:
    """Decodes a page: a byte order mark wins, then the header's charset, then <meta charset> in the first
    2048 bytes, then UTF-8. An unknown charset name falls back to UTF-8 rather than failing the read."""
    if body.startswith(codecs.BOM_UTF8):
        return body[len(codecs.BOM_UTF8):].decode("utf-8", errors="replace")
    m = _HEADER_CHARSET.search(ctype)
    if m:
        name = m.group(1)
    else:
        sniff = _META_CHARSET.search(body[:CHARSET_SNIFF_BYTES])
        name = sniff.group(1).decode("ascii") if sniff else "utf-8"
    try:
        return body.decode(name, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def fetch(url: str, get: Fetcher = _http_get, resolve: Resolver = _resolve) -> tuple[str, str]:
    """Downloads a page, following up to five redirects and checking each address. Returns (final url, html)."""
    for _ in range(MAX_REDIRECTS + 1):
        url, ip = _check(url, resolve)
        try:
            status, headers, body = get(url, ip)
        except (OSError, http.client.HTTPException):
            raise PostingError("Could not load that page. The site may be down or blocking automatic requests; "
                               "paste the posting text instead.") from None
        if status in (301, 302, 303, 307, 308) and headers.get("location"):
            url = urljoin(url, headers["location"])
            continue
        if status in (401, 403, 429, 999):
            raise PostingError("That site does not allow automatic reading (it asked for a sign-in or blocked the "
                               "request). Paste the posting text instead.")
        if status >= 400:
            raise PostingError(f"The site answered with an error ({status}). Check the link.")
        if len(body) > MAX_BYTES:
            raise PostingError("That page is too large to read")
        ctype = headers.get("content-type", "text/html").lower()
        if "html" not in ctype and "xml" not in ctype:
            raise PostingError("That link is not a web page (it may be a PDF or a download)")
        return url, _decode(body, ctype)
    raise PostingError("That link redirects too many times")


# ---------- reading the page

class _Page(HTMLParser):
    """Collects JSON-LD blocks, meta tags and the <title>; ignores everything else."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ld: list[str] = []
        self.meta: dict[str, str] = {}
        self.title = ""
        self._in: Optional[str] = None
        self._buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "script" and "ld+json" in a.get("type", "").lower():
            self._in, self._buf = "ld", []
        elif tag == "title" and not self.title:
            self._in, self._buf = "title", []
        elif tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and "content" in a:
                self.meta.setdefault(key, a["content"])

    def handle_endtag(self, tag):
        if self._in == "ld" and tag == "script":
            self.ld.append("".join(self._buf))
            self._in = None
        elif self._in == "title" and tag == "title":
            self.title = " ".join("".join(self._buf).split())
            self._in = None

    def handle_data(self, data):
        if self._in:
            self._buf.append(data)


class _Text(HTMLParser):
    """Turns posting HTML into plain text, keeping list items as "- " lines so the matcher sees them as bullets."""
    BLOCK = {"p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "tr", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "li":
            self.out.append("\n- ")
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in self.BLOCK or tag == "li":
            self.out.append("\n")

    def handle_data(self, data):
        if not self._skip:
            self.out.append(data)

    def text(self) -> str:
        lines = [" ".join(l.split()) for l in "".join(self.out).splitlines()]
        lines = [l for l in lines if l and l != "-"]
        return "\n".join(lines)


def html_to_text(fragment: str) -> str:
    # JSON-LD descriptions are often HTML that was escaped once more (&lt;p&gt;), so unescape first if needed
    if "<" not in fragment and "&lt;" in fragment:
        fragment = html.unescape(fragment)
    p = _Text()
    p.feed(fragment)
    p.close()
    return p.text()


def _job_postings(blocks: list[str]):
    def walk(x):
        if isinstance(x, list):
            for y in x:
                yield from walk(y)
        elif isinstance(x, dict):
            t = x.get("@type")
            if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
                yield x
            for k in ("@graph", "mainEntity", "itemListElement"):
                if k in x:
                    yield from walk(x[k])
    for b in blocks:
        b = b.strip().removeprefix("<!--").removesuffix("-->").strip()
        try:
            data = json.loads(b)
        except ValueError:
            try:
                data = json.loads(re.sub(r"[\x00-\x1f]", " ", b))  # stray raw newlines inside strings
            except ValueError:
                continue
        yield from walk(data)


def _s(v) -> str:
    if isinstance(v, dict):
        v = v.get("name") or v.get("@value") or ""
    if isinstance(v, list):
        v = next((_s(x) for x in v if _s(x)), "")
    return " ".join(html.unescape(str(v or "")).split())


def _items(v) -> list:
    """A schema.org value that is one item or a list of them. Lists nested inside lists are flattened."""
    if not isinstance(v, list):
        return [v]
    return [x for y in v for x in _items(y)]


def _place(addr) -> str:
    """One address as text: a plain string or a PostalAddress. Anything else reads as no place."""
    if isinstance(addr, str):
        return _s(addr)
    if not isinstance(addr, dict):
        return ""
    city, region = _s(addr.get("addressLocality")), _s(addr.get("addressRegion"))
    return ", ".join(x for x in (city, region) if x) or _s(addr.get("addressCountry"))


def _location(jp: dict) -> str:
    places = []
    for loc in _items(jp.get("jobLocation")):
        if not isinstance(loc, dict):
            continue
        # a Place's address is text, one PostalAddress, or a list of them; with no address the Place holds the fields
        for addr in _items(loc.get("address", loc)):
            p = _place(addr)
            if p and p not in places:
                places.append(p)
    remote = "TELECOMMUTE" in str(jp.get("jobLocationType", "")).upper()
    text = "; ".join(places[:3]) + (" +" if len(places) > 3 else "")
    if remote:
        text = "Remote" + (f" ({text})" if text else "")
    return text


def _money(n: float) -> str:
    return f"{n / 1000:g}k" if n >= 1000 else f"{n:g}"


def _amount(v) -> Optional[float]:
    """A pay figure from the page: a number, or text like '85,000' or '$85000'. Zero, negative and unreadable give None."""
    if isinstance(v, str):
        v = re.sub(r"[\s,$£€]", "", v)
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        return None
    try:
        n = float(v)
    except ValueError:
        return None
    return n if math.isfinite(n) and n > 0 else None


def _pay(jp: dict) -> str:
    bs = jp.get("baseSalary") or jp.get("estimatedSalary")
    if isinstance(bs, list):
        bs = bs[0] if bs else None
    if not isinstance(bs, dict):
        return ""
    cur = _s(bs.get("currency")) or "USD"
    sym = {"USD": "$", "GBP": "£", "EUR": "€", "CAD": "CA$", "AUD": "A$"}.get(cur.upper(), cur + " ")
    v = bs.get("value", bs)
    unit = ""
    if isinstance(v, dict):
        unit = _s(v.get("unitText"))
        lo, hi, one = _amount(v.get("minValue")), _amount(v.get("maxValue")), _amount(v.get("value"))
    else:
        lo = hi = None
        one = _amount(v)
    per = {"HOUR": "/hr", "DAY": "/day", "WEEK": "/wk", "MONTH": "/mo", "YEAR": "/yr"}.get(unit.upper(), "")
    if lo is not None and hi is not None:
        if lo == hi:
            return f"{sym}{_money(lo)}{per}"
        return f"{sym}{_money(min(lo, hi))}-{_money(max(lo, hi))}{per}"
    if hi is not None:
        return f"up to {sym}{_money(hi)}{per}"
    if lo is not None:
        return f"from {sym}{_money(lo)}{per}"
    return f"{sym}{_money(one)}{per}" if one is not None else ""


def _date(v) -> str:
    s = _s(v)[:10]
    try:
        return dt.date.fromisoformat(s).isoformat()
    except ValueError:
        return ""


def _posting_fields(jp: dict) -> dict:
    return {
        "title": _s(jp.get("title")),
        "company": _s(jp.get("hiringOrganization")),
        "location": _location(jp),
        "pay": _pay(jp),
        "posted_on": _date(jp.get("datePosted")),
        "description": html_to_text(str(jp.get("description") or "")),
    }


def read(page_html: str, url: str = "") -> dict:
    """Pulls the job fields out of a posting page. Only fields actually found are returned."""
    p = _Page()
    try:
        p.feed(page_html)
        p.close()
    except Exception:  # pragma: no cover - HTMLParser is forgiving, but never fail the request over markup
        pass
    out: dict = {}
    source = "page"
    try:
        jp = next(_job_postings(p.ld), None)
        if jp is not None:
            out, source = _posting_fields(jp), "posting"
    except Exception:  # untrusted page data: a posting we cannot read falls back to the page, never to a 500
        out, source = {}, "page"
    if source == "page":
        title = p.meta.get("og:title") or p.title
        out = {"title": _s(title), "company": _s(p.meta.get("og:site_name")),
               "description": _s(p.meta.get("og:description") or p.meta.get("description"))}
    if url:
        out["url"] = url
    limits = {"company": 120, "title": 160, "location": 120, "pay": 80, "description": 60000, "url": 500}
    out = {k: (v[: limits[k]] if k in limits else v) for k, v in out.items() if v}
    if not out.get("title") and not out.get("description"):
        raise PostingError("Could not find a job posting on that page. Paste the posting text instead.")
    return {"source": source, "fields": out}


def from_url(url: str, get: Fetcher = _http_get, resolve: Resolver = _resolve) -> dict:
    final, page = fetch(url, get, resolve)
    r = read(page, final)
    r["fields"]["url"] = url.strip()[:500]  # keep the link as pasted; the final address may carry tracking
    return r
