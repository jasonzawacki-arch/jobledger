"""Reading a job from its link. The network is faked: tests never leave this machine."""
import http.server, json, threading, unittest
from unittest import mock
from jobledger import posting as p

GREENHOUSE_LIKE = """<!doctype html><html><head><title>Data Analyst - Initech Careers</title>
<script type="application/ld+json">{"@context":"https://schema.org","@type":"JobPosting","title":"Data Analyst",
"hiringOrganization":{"@type":"Organization","name":"Initech"},"datePosted":"2026-10-01T09:00:00Z",
"jobLocation":[{"@type":"Place","address":{"@type":"PostalAddress","addressLocality":"Arlington","addressRegion":"VA","addressCountry":"US"}}],
"baseSalary":{"@type":"MonetaryAmount","currency":"USD","value":{"@type":"QuantitativeValue","minValue":85000,"maxValue":100000,"unitText":"YEAR"}},
"description":"&lt;p&gt;About us&lt;/p&gt;&lt;h3&gt;Requirements&lt;/h3&gt;&lt;ul&gt;&lt;li&gt;Strong SQL &amp;amp; Python&lt;/li&gt;&lt;li&gt;Tableau dashboards&lt;/li&gt;&lt;/ul&gt;"}
</script></head><body>ignored</body></html>"""

GRAPH_REMOTE = """<html><head><script type="application/ld+json">
{"@context":"https://schema.org","@graph":[{"@type":"WebSite","name":"Jobs"},
{"@type":["JobPosting"],"title":"Platform Engineer","hiringOrganization":"Hooli","jobLocationType":"TELECOMMUTE",
"baseSalary":{"currency":"USD","value":{"value":65,"unitText":"HOUR"}},"description":"<ul><li>Terraform</li><li>Kubernetes</li></ul>"}]}
</script></head></html>"""

NO_LD = """<html><head><title>  Senior PM   | Globex </title><meta property="og:site_name" content="Globex">
<meta name="description" content="Lead product for our &amp; billing team."></head><body></body></html>"""

PUBLIC = lambda host: ["93.184.216.34"]


def page(body, status=200, ctype="text/html; charset=utf-8", headers=None):
    return lambda url, ip: (status, {"content-type": ctype, **(headers or {})}, body.encode())


def posting_page(**fields):
    """A page whose only JSON-LD block is one JobPosting built from the keyword fields; the page title differs from it."""
    jp = {"@context": "https://schema.org", "@type": "JobPosting", "title": "Data Analyst", **fields}
    return (f'<html><head><title>Data Analyst - Initech</title>'
            f'<script type="application/ld+json">{json.dumps(jp)}</script></head></html>')


class Read(unittest.TestCase):
    def test_job_posting_data(self):
        r = p.read(GREENHOUSE_LIKE, "https://boards.example.com/initech/1")
        f = r["fields"]
        self.assertEqual(r["source"], "posting")
        self.assertEqual((f["title"], f["company"], f["location"], f["pay"], f["posted_on"]),
                         ("Data Analyst", "Initech", "Arlington, VA", "$85k-100k/yr", "2026-10-01"))
        self.assertIn("- Strong SQL & Python\n- Tableau dashboards", f["description"])  # bullets kept for the matcher
        self.assertNotIn("<", f["description"])

    def test_graph_remote_and_hourly(self):
        f = p.read(GRAPH_REMOTE)["fields"]
        self.assertEqual((f["title"], f["company"], f["location"], f["pay"]), ("Platform Engineer", "Hooli", "Remote", "$65/hr"))
        self.assertEqual(f["description"], "- Terraform\n- Kubernetes")

    def test_falls_back_to_page_title(self):
        r = p.read(NO_LD)
        self.assertEqual(r["source"], "page")
        self.assertEqual(r["fields"]["title"], "Senior PM | Globex")
        self.assertEqual(r["fields"]["company"], "Globex")
        self.assertEqual(r["fields"]["description"], "Lead product for our & billing team.")

    def test_nothing_useful(self):
        with self.assertRaisesRegex(p.PostingError, "Paste the posting text"):
            p.read("<html><body>hi</body></html>")

    def test_broken_json_is_skipped(self):
        bad = '<script type="application/ld+json">{not json</script>' + GRAPH_REMOTE
        self.assertEqual(p.read(bad)["fields"]["title"], "Platform Engineer")

    def test_long_fields_are_trimmed(self):
        big = GRAPH_REMOTE.replace("Platform Engineer", "X" * 500)
        self.assertEqual(len(p.read(big)["fields"]["title"]), 160)

    def test_list_of_addresses_in_one_location(self):
        loc = {"@type": "Place", "address": [
            {"@type": "PostalAddress", "addressLocality": "Arlington", "addressRegion": "VA"},
            {"@type": "PostalAddress", "addressLocality": "Boston", "addressRegion": "MA"}]}
        r = p.read(posting_page(jobLocation=loc))
        self.assertEqual((r["source"], r["fields"]["location"]), ("posting", "Arlington, VA; Boston, MA"))

    def test_odd_job_locations_do_not_raise(self):
        cases = (([[{"address": {"addressLocality": "Arlington", "addressRegion": "VA"}}], "Remote office", 7, None], "Arlington, VA"),
                 ({"address": "Arlington, VA"}, "Arlington, VA"),
                 ({"address": None}, ""), ({"address": 5}, ""), ({"address": [None, 5, []]}, ""),
                 (5, ""), ([None, []], ""))
        for locs, want in cases:
            with self.subTest(jobLocation=locs):
                r = p.read(posting_page(jobLocation=locs))
                self.assertEqual((r["source"], r["fields"]["title"], r["fields"].get("location", "")),
                                 ("posting", "Data Analyst", want))

    def test_list_hiring_organization(self):
        self.assertEqual(p.read(posting_page(hiringOrganization=[{"@type": "Organization", "name": "Initech"},
                                                                 {"name": "Staffing Co"}]))["fields"]["company"], "Initech")
        self.assertEqual(p.read(posting_page(hiringOrganization=["Initech", "Staffing Co"]))["fields"]["company"], "Initech")

    def test_non_numeric_salary_keeps_the_rest_of_the_posting(self):
        pay = {"baseSalary": {"@type": "MonetaryAmount", "currency": "USD", "value": {
            "@type": "QuantitativeValue", "minValue": "negotiable", "maxValue": ["a"], "unitText": "YEAR"}}}
        r = p.read(posting_page(hiringOrganization="Initech", **pay))
        self.assertEqual((r["source"], r["fields"]["title"], r["fields"]["company"]), ("posting", "Data Analyst", "Initech"))
        self.assertNotIn("pay", r["fields"])

    def test_unexpected_failure_inside_a_posting_falls_back_to_the_page(self):
        with mock.patch.object(p, "_location", side_effect=RuntimeError("boom")):
            r = p.read(posting_page(jobLocation={"address": "Arlington, VA"}))
        self.assertEqual((r["source"], r["fields"]["title"]), ("page", "Data Analyst - Initech"))

    def test_deeply_nested_json_falls_back_to_the_page(self):
        deep = "[" * 100000 + "]" * 100000  # json.loads raises RecursionError here, not ValueError
        r = p.read(f'<title>Deep</title><script type="application/ld+json">{deep}</script>')
        self.assertEqual((r["source"], r["fields"]["title"]), ("page", "Deep"))


def salary(value=None, unit="YEAR", currency="USD", **bounds):
    v = {"@type": "QuantitativeValue", "unitText": unit, **bounds}
    if value is not None:
        v["value"] = value
    return {"baseSalary": {"@type": "MonetaryAmount", "currency": currency, "value": v}}


class Pay(unittest.TestCase):
    def test_numbers_with_commas_and_symbols(self):
        self.assertEqual(p._pay(salary(value="85,000")), "$85k/yr")
        self.assertEqual(p._pay(salary(value="$85000")), "$85k/yr")
        self.assertEqual(p._pay(salary(minValue="85,000", maxValue="$85000")), "$85k/yr")
        self.assertEqual(p._pay(salary(minValue="85,000", maxValue=85000)), "$85k/yr")

    def test_only_a_maximum_reads_as_an_upper_limit(self):
        self.assertEqual(p._pay(salary(maxValue=90000)), "up to $90k/yr")
        self.assertEqual(p._pay(salary(maxValue="90,000")), "up to $90k/yr")

    def test_only_a_minimum_reads_as_a_floor(self):
        self.assertEqual(p._pay(salary(minValue=60000)), "from $60k/yr")
        self.assertEqual(p._pay(salary(minValue="60,000")), "from $60k/yr")

    def test_zero_or_negative_figures_are_ignored(self):
        self.assertEqual(p._pay(salary(value=0)), "")
        self.assertEqual(p._pay(salary(value=-5000)), "")
        self.assertEqual(p._pay(salary(minValue=0, maxValue=0)), "")
        self.assertEqual(p._pay(salary(minValue=0, maxValue=90000)), "up to $90k/yr")
        self.assertEqual(p._pay(salary(minValue=-1, maxValue=90000)), "up to $90k/yr")
        self.assertEqual(p._pay(salary(minValue=0, maxValue=100000)), "up to $100k/yr")

    def test_unreadable_figures_are_ignored(self):
        self.assertEqual(p._pay(salary(value="negotiable")), "")
        self.assertEqual(p._pay(salary(minValue="NaN", maxValue="inf")), "")
        self.assertEqual(p._pay(salary(minValue=True)), "")
        self.assertEqual(p._pay({"baseSalary": {"value": {"minValue": {"x": 1}}}}), "")

    def test_range_and_unit_still_read_as_before(self):
        self.assertEqual(p._pay(salary(minValue="85,000", maxValue="100,000")), "$85k-100k/yr")
        self.assertEqual(p._pay(salary(minValue=100000, maxValue=85000)), "$85k-100k/yr")
        self.assertEqual(p._pay(salary(value=65, unit="HOUR")), "$65/hr")
        self.assertEqual(p._pay(salary(value=65, unit="HOUR", currency="GBP")), "£65/hr")


class Addresses(unittest.TestCase):
    def test_refuses_local_and_private(self):
        for url, resolved in (("http://localhost:8000/", ["127.0.0.1"]), ("http://router/", ["192.168.1.1"]),
                              ("http://10.0.0.5/", None), ("http://169.254.169.254/latest", None), ("http://[::1]/", None),
                              ("http://tail.example/", ["100.101.102.103"]), ("http://x.example/", ["::ffff:127.0.0.1"]),
                              ("http://mixed.example/", ["93.184.216.34", "10.1.1.1"])):
            with self.assertRaisesRegex(p.PostingError, "local network", msg=url):
                p.check_url(url, lambda h, r=resolved: r)

    def test_refuses_ipv6_forms_that_carry_a_local_ipv4(self):
        # NAT64 (64:ff9b::/96), 6to4 (2002::/16) and IPv4-compatible (::/96) addresses embed an IPv4 address.
        # On a NAT64 network a name can resolve to one of these, so the embedded address is what gets checked.
        for url, resolved in (("http://nat64.example/", ["64:ff9b::7f00:1"]), ("http://nat64.example/", ["64:ff9b::a00:1"]),
                              ("http://6to4.example/", ["2002:7f00:1::1"]), ("http://compat.example/", ["::7f00:1"]),
                              ("http://[64:ff9b::7f00:1]/", None), ("http://[64:ff9b::a00:1]/", None)):
            with self.assertRaisesRegex(p.PostingError, "local network", msg=url):
                p.check_url(url, lambda h, r=resolved: r or [h.strip("[]")])

    def test_allows_public_ipv4_inside_nat64(self):
        for resolved in (["64:ff9b::808:808"], ["2002:808:808::1"], ["::808:808"]):
            self.assertEqual(p.check_url("https://jobs.example.com/1", lambda h, r=resolved: r), "https://jobs.example.com/1",
                             msg=resolved)

    def test_refuses_other_schemes_and_credentials(self):
        for url in ("file:///etc/passwd", "ftp://example.com/x", "javascript:alert(1)", "https://user:pw@example.com/", "", None):
            with self.assertRaises(p.PostingError, msg=url):
                p.check_url(url, PUBLIC)

    def test_accepts_public(self):
        self.assertEqual(p.check_url(" https://jobs.example.com/1 ", PUBLIC), "https://jobs.example.com/1")

    def test_redirect_to_private_is_refused(self):
        hops = {"https://short.example/a": (302, {"location": "http://192.168.0.1/admin"}, b"")}
        get = lambda url, ip: hops[url]
        res = lambda h: ["192.168.0.1"] if h == "192.168.0.1" else ["93.184.216.34"]
        with self.assertRaisesRegex(p.PostingError, "local network"):
            p.fetch("https://short.example/a", get, res)

    def test_follows_public_redirects(self):
        hops = {"https://short.example/a": (301, {"location": "/b"}, b""),
                "https://short.example/b": (200, {"content-type": "text/html"}, GRAPH_REMOTE.encode())}
        url, html = p.fetch("https://short.example/a", lambda u, ip: hops[u], PUBLIC)
        self.assertEqual(url, "https://short.example/b")

    def test_redirect_loop(self):
        with self.assertRaisesRegex(p.PostingError, "too many"):
            p.fetch("https://a.example/", lambda u, ip: (302, {"location": "https://a.example/"}, b""), PUBLIC)

    def test_blocked_too_big_and_not_html(self):
        with self.assertRaisesRegex(p.PostingError, "Paste the posting text"):
            p.fetch("https://x.example/", page("", status=999), PUBLIC)  # LinkedIn's "go away"
        with self.assertRaisesRegex(p.PostingError, "too large"):
            p.fetch("https://x.example/", lambda u, ip: (200, {"content-type": "text/html"}, b"x" * (p.MAX_BYTES + 1)), PUBLIC)
        with self.assertRaisesRegex(p.PostingError, "not a web page"):
            p.fetch("https://x.example/", page("%PDF", ctype="application/pdf"), PUBLIC)

    def test_network_failure(self):
        def boom(url, ip):
            raise OSError("timed out")
        with self.assertRaisesRegex(p.PostingError, "Could not load"):
            p.fetch("https://x.example/", boom, PUBLIC)

    def test_connects_to_the_address_that_was_checked(self):
        # the name answers a public address first and loopback second: the second answer must never be used
        answers = iter([["93.184.216.34"], ["127.0.0.1"]])
        lookups, dialed = [], []

        def resolve(host):
            lookups.append(host)
            return next(answers)

        def get(url, ip):
            dialed.append(ip)
            return 200, {"content-type": "text/html"}, GRAPH_REMOTE.encode()

        url, html = p.fetch("https://rebind.example/job", get, resolve)
        self.assertEqual((lookups, dialed), (["rebind.example"], ["93.184.216.34"]))
        self.assertEqual(url, "https://rebind.example/job")

    def test_rebinding_redirect_is_checked_on_its_own_hop(self):
        # hop 2 resolves to loopback: refused before anything is connected to
        answers = {"first.example": ["93.184.216.34"], "second.example": ["127.0.0.1"]}
        dialed = []
        hops = {"https://first.example/a": (302, {"location": "https://second.example/b"}, b""),
                "https://second.example/b": (200, {"content-type": "text/html"}, GRAPH_REMOTE.encode())}

        def get(url, ip):
            dialed.append(ip)
            return hops[url]

        with self.assertRaisesRegex(p.PostingError, "local network"):
            p.fetch("https://first.example/a", get, lambda h: answers[h])
        self.assertEqual(dialed, ["93.184.216.34"])

    def test_socket_goes_to_the_checked_ip_with_the_name_kept(self):
        with mock.patch.object(p.socket, "create_connection", side_effect=OSError("stop")) as cc:
            with self.assertRaises(OSError):
                p._http_get("http://rebind.example:8080/job", "93.184.216.34")
            self.assertEqual(cc.call_args[0][0], ("93.184.216.34", 8080))
            with self.assertRaises(OSError):
                p._http_get("https://rebind.example/job", "93.184.216.34")
            self.assertEqual(cc.call_args[0][0], ("93.184.216.34", 443))

    def test_real_request_sends_the_name_as_host(self):
        seen = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen["host"], seen["path"] = self.headers["Host"], self.path
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<title>ok</title>")

            def log_message(self, *a):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            port = server.server_address[1]
            status, headers, body = p._http_get(f"http://rebind.example:{port}/job?x=1", "127.0.0.1")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual((status, body), (200, b"<title>ok</title>"))
        self.assertEqual((seen["host"], seen["path"]), (f"rebind.example:{port}", "/job?x=1"))

    def test_from_url_keeps_the_pasted_link(self):
        r = p.from_url("https://jobs.example.com/1?ref=me", page(GREENHOUSE_LIKE), PUBLIC)
        self.assertEqual(r["fields"]["url"], "https://jobs.example.com/1?ref=me")
        self.assertEqual(r["fields"]["company"], "Initech")


def raw(body: bytes, ctype="text/html"):
    return lambda url, ip: (200, {"content-type": ctype}, body)


CAFE_HEAD = "<html><head>{meta}<title>Café Zürich</title></head><body>ok</body></html>"


class Charset(unittest.TestCase):
    def test_meta_charset_when_header_has_none(self):
        body = CAFE_HEAD.format(meta='<meta charset="windows-1252">').encode("cp1252")
        _, text = p.fetch("https://x.example/", raw(body), PUBLIC)
        self.assertIn("<title>Café Zürich</title>", text)

    def test_http_equiv_charset_when_header_has_none(self):
        meta = '<meta http-equiv="Content-Type" content="text/html; charset=windows-1252">'
        body = CAFE_HEAD.format(meta=meta).encode("cp1252")
        _, text = p.fetch("https://x.example/", raw(body), PUBLIC)
        self.assertIn("<title>Café Zürich</title>", text)

    def test_utf8_bom_is_stripped(self):
        body = b"\xef\xbb\xbf" + CAFE_HEAD.format(meta="").encode("utf-8")
        _, text = p.fetch("https://x.example/", raw(body), PUBLIC)
        self.assertFalse(text.startswith("\ufeff"))
        self.assertIn("<title>Café Zürich</title>", text)

    def test_header_charset_only(self):
        body = CAFE_HEAD.format(meta="").encode("cp1252")
        _, text = p.fetch("https://x.example/", raw(body, "text/html; charset=windows-1252"), PUBLIC)
        self.assertIn("<title>Café Zürich</title>", text)

    def test_quoted_header_charset(self):
        body = CAFE_HEAD.format(meta="").encode("cp1252")
        _, text = p.fetch("https://x.example/", raw(body, 'text/html; charset="windows-1252"'), PUBLIC)
        self.assertIn("<title>Café Zürich</title>", text)

    def test_unknown_charset_falls_back_to_utf8(self):
        body = CAFE_HEAD.format(meta="").encode("utf-8")
        _, text = p.fetch("https://x.example/", raw(body, "text/html; charset=no-such-enc"), PUBLIC)
        self.assertIn("<title>Café Zürich</title>", text)
        body = CAFE_HEAD.format(meta='<meta charset="no-such-enc">').encode("utf-8")
        _, text = p.fetch("https://x.example/", raw(body), PUBLIC)
        self.assertIn("<title>Café Zürich</title>", text)

    def test_meta_past_2048_bytes_is_ignored(self):
        pad = "<!-- " + "x" * 2100 + " -->"
        body = ("<html><head>" + pad + '<meta charset="windows-1252"><title>Café</title>').encode("utf-8")
        _, text = p.fetch("https://x.example/", raw(body), PUBLIC)
        self.assertIn("Café", text)  # read as UTF-8 because the meta tag was out of reach


if __name__ == "__main__":
    unittest.main()
