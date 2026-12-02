"""Reading a job from its link. The network is faked: tests never leave this machine."""
import http.client, json, unittest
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

# Real-world shapes that used to raise (AttributeError, TypeError, ValueError) and bring the API down with a 500.
LIST_ADDRESS = """<html><head><title>Analyst | Initech</title><script type="application/ld+json">
{"@type":"JobPosting","title":"Analyst","hiringOrganization":[{"@type":"Organization","name":"Initech"},{"name":"Other"}],
"jobLocation":{"@type":"Place","address":[{"@type":"PostalAddress","addressLocality":"Arlington","addressRegion":"VA"},
{"@type":"PostalAddress","addressLocality":"Boston","addressRegion":"MA"}]}}
</script></head></html>"""

NON_NUMERIC_PAY = """<html><script type="application/ld+json">{"@type":"JobPosting","title":"Analyst",
"baseSalary":{"currency":"USD","value":{"minValue":"abc","maxValue":"ninety"}}}</script></html>"""

COMPETITIVE_PAY = """<html><script type="application/ld+json">{"@type":"JobPosting","title":"Analyst",
"baseSalary":{"currency":"USD","value":"competitive"}}</script></html>"""

NESTED_NON_DICT = """<html><script type="application/ld+json">{"@type":"JobPosting","title":"Analyst",
"jobLocation":["Paris",42,null,{"address":["Berlin",{"addressLocality":"Rome"}]},{"address":null}]}</script></html>"""

PUBLIC = lambda host: ["93.184.216.34"]


def page(body, status=200, ctype="text/html; charset=utf-8", headers=None):
    return lambda url: (status, {"content-type": ctype, **(headers or {})}, body.encode())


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

    def test_list_address_and_list_organization(self):
        r = p.read(LIST_ADDRESS, "https://boards.example.com/initech/2")
        f = r["fields"]
        self.assertEqual(r["source"], "posting")
        self.assertEqual((f["title"], f["company"], f["location"]), ("Analyst", "Initech", "Arlington, VA; Boston, MA"))

    def test_non_numeric_salary_is_dropped_not_fatal(self):
        for html_text in (NON_NUMERIC_PAY, COMPETITIVE_PAY):
            r = p.read(html_text)
            self.assertEqual(r["source"], "posting")
            self.assertEqual((r["fields"]["title"], r["fields"].get("pay")), ("Analyst", None))

    def test_nested_non_dict_job_location(self):
        f = p.read(NESTED_NON_DICT)["fields"]
        self.assertEqual((f["title"], f["location"]), ("Analyst", "Paris; Berlin; Rome"))

    def test_extraction_failure_falls_back_to_page(self):
        # a bug or an unexpected shape inside the structured data must not fail the request
        with mock.patch.object(p, "_location", side_effect=RuntimeError("unexpected shape")):
            r = p.read(GREENHOUSE_LIKE)
        self.assertEqual((r["source"], r["fields"]["title"]), ("page", "Data Analyst - Initech Careers"))

    def test_read_raises_only_posting_error(self):
        odd = [
            '<script type="application/ld+json">{"@type":"JobPosting","title":{"a":[1,2]},"datePosted":["x"],'
            '"hiringOrganization":{"name":["Acme",{"n":1}]},"jobLocation":42,"baseSalary":[]}</script><title>Fallback</title>',
            '<script type="application/ld+json">' + "[" * 5000 + "]" * 5000 + '</script><title>Deep</title>',
            '<script type="application/ld+json">{"@type":"JobPosting","jobLocation":{"address":{"addressLocality":null}}}'
            '</script><title>Null</title>',
        ]
        for text in odd:
            try:
                r = p.read(text)
            except p.PostingError:
                continue
            self.assertIn("title", r["fields"], msg=text[:60])


class Addresses(unittest.TestCase):
    def test_refuses_local_and_private(self):
        for url, resolved in (("http://localhost:8000/", ["127.0.0.1"]), ("http://router/", ["192.168.1.1"]),
                              ("http://10.0.0.5/", None), ("http://169.254.169.254/latest", None), ("http://[::1]/", None),
                              ("http://tail.example/", ["100.101.102.103"]), ("http://x.example/", ["::ffff:127.0.0.1"]),
                              ("http://mixed.example/", ["93.184.216.34", "10.1.1.1"])):
            with self.assertRaisesRegex(p.PostingError, "local network", msg=url):
                p.check_url(url, lambda h, r=resolved: r)

    def test_refuses_other_schemes_and_credentials(self):
        for url in ("file:///etc/passwd", "ftp://example.com/x", "javascript:alert(1)", "https://user:pw@example.com/", "", None):
            with self.assertRaises(p.PostingError, msg=url):
                p.check_url(url, PUBLIC)

    def test_accepts_public(self):
        self.assertEqual(p.check_url(" https://jobs.example.com/1 ", PUBLIC), "https://jobs.example.com/1")

    def test_redirect_to_private_is_refused(self):
        hops = {"https://short.example/a": (302, {"location": "http://192.168.0.1/admin"}, b"")}
        get = lambda url: hops[url]
        res = lambda h: ["192.168.0.1"] if h == "192.168.0.1" else ["93.184.216.34"]
        with self.assertRaisesRegex(p.PostingError, "local network"):
            p.fetch("https://short.example/a", get, res)

    def test_follows_public_redirects(self):
        hops = {"https://short.example/a": (301, {"location": "/b"}, b""),
                "https://short.example/b": (200, {"content-type": "text/html"}, GRAPH_REMOTE.encode())}
        url, html = p.fetch("https://short.example/a", lambda u: hops[u], PUBLIC)
        self.assertEqual(url, "https://short.example/b")

    def test_redirect_loop(self):
        with self.assertRaisesRegex(p.PostingError, "too many"):
            p.fetch("https://a.example/", lambda u: (302, {"location": "https://a.example/"}, b""), PUBLIC)

    def test_blocked_too_big_and_not_html(self):
        with self.assertRaisesRegex(p.PostingError, "Paste the posting text"):
            p.fetch("https://x.example/", page("", status=999), PUBLIC)  # LinkedIn's "go away"
        with self.assertRaisesRegex(p.PostingError, "too large"):
            p.fetch("https://x.example/", lambda u: (200, {"content-type": "text/html"}, b"x" * (p.MAX_BYTES + 1)), PUBLIC)
        with self.assertRaisesRegex(p.PostingError, "not a web page"):
            p.fetch("https://x.example/", page("%PDF", ctype="application/pdf"), PUBLIC)

    def test_network_failure(self):
        def boom(url):
            raise OSError("timed out")
        with self.assertRaisesRegex(p.PostingError, "Could not load"):
            p.fetch("https://x.example/", boom, PUBLIC)

    def test_malformed_response_is_a_posting_error(self):
        for exc in (http.client.BadStatusLine("garbage"), ValueError("unknown url type")):
            def boom(url, exc=exc):
                raise exc
            with self.assertRaisesRegex(p.PostingError, "Could not load", msg=repr(exc)):
                p.fetch("https://x.example/", boom, PUBLIC)

    def test_from_url_keeps_the_pasted_link(self):
        r = p.from_url("https://jobs.example.com/1?ref=me", page(GREENHOUSE_LIKE), PUBLIC)
        self.assertEqual(r["fields"]["url"], "https://jobs.example.com/1?ref=me")
        self.assertEqual(r["fields"]["company"], "Initech")


if __name__ == "__main__":
    unittest.main()
