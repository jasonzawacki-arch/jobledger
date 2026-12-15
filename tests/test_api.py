import http.client, json, re, tempfile, threading, time, unittest, urllib.error, urllib.request
from pathlib import Path
import uvicorn
from jobledger.api import FAILED_TOKEN_LIMIT, MAX_BODY, MAX_FAILURE_ADDRESSES, FailureLog, make_app


class Server:
    def __init__(self, **kw):
        self.app = make_app(**kw)
        self.srv = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=0, log_level="error"))
        self.th = threading.Thread(target=self.srv.run, daemon=True); self.th.start()
        while not self.srv.started: time.sleep(0.02)
        self.base = f"http://127.0.0.1:{self.srv.servers[0].sockets[0].getsockname()[1]}"

    def stop(self): self.srv.should_exit = True; self.th.join(5)

    def call(self, method, path, body=None, token=None, headers=None, raw=None):
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        req = urllib.request.Request(self.base + path, method=method, data=data,
                                     headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {}), **(headers or {})})
        try:
            with urllib.request.urlopen(req) as r: raw = r.read(); return r.status, raw
        except urllib.error.HTTPError as e: return e.code, e.read()

    def header(self, path, name):
        """A response header value, or None. Used where the header is the thing under test."""
        req = urllib.request.Request(self.base + path)
        try:
            with urllib.request.urlopen(req) as r: return r.headers.get(name)
        except urllib.error.HTTPError as e: return e.headers.get(name)


def j(res): return res[0], json.loads(res[1] or b"null")


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.s = Server()
    @classmethod
    def tearDownClass(cls): cls.s.stop()

    def test_flow(self):
        c = self.s.call
        st, job = j(c("POST", "/api/jobs", {"company": "Acme", "title": "Analyst", "stage": 1}))
        self.assertEqual(st, 201)
        i = job["id"]
        self.assertEqual(j(c("POST", f"/api/jobs/{i}/move", {"stage": 2}))[1]["stage"], 2)
        self.assertEqual(j(c("POST", f"/api/jobs/{i}/notes", {"text": "hello"}))[0], 201)
        self.assertEqual(j(c("PATCH", f"/api/jobs/{i}", {"follow_up_on": "2027-02-02"}))[1]["follow_up_on"], "2027-02-02")
        self.assertEqual(j(c("POST", f"/api/jobs/{i}/close", {"reason": "rejected"}))[1]["closed_reason"], "rejected")
        self.assertNotIn(i, [x["id"] for x in j(c("GET", "/api/jobs"))[1]])  # closed jobs leave the default list
        self.assertEqual(j(c("POST", f"/api/jobs/{i}/reopen"))[1]["closed_reason"], None)
        self.assertEqual(j(c("GET", "/api/pulse"))[1]["active"] >= 1, True)
        self.assertEqual(c("GET", "/api/export.csv")[0], 200)
        snap = j(c("GET", "/api/backup"))[1]
        self.assertEqual(j(c("POST", "/api/restore", snap))[0], 200)
        self.assertEqual(c("DELETE", f"/api/jobs/{i}")[0], 204)
        self.assertEqual(c("GET", f"/api/jobs/{i}")[0], 404)

    def raw_post(self, headers, chunks=()):
        """A POST whose headers and body are sent exactly as given, for size limits urllib cannot express."""
        conn = http.client.HTTPConnection("127.0.0.1", int(self.s.base.rsplit(":", 1)[1]), timeout=10)
        try:
            conn.putrequest("POST", "/api/restore", skip_accept_encoding=True)
            for k, v in headers.items(): conn.putheader(k, v)
            conn.endheaders()
            try:
                for chunk in chunks: conn.send(chunk)
            except OSError:
                pass  # the server may answer and close before the rest of an oversized body is sent
            r = conn.getresponse()
            return r.status, json.loads(r.read() or b"null")
        finally:
            conn.close()

    def test_body_over_limit_declared_is_refused_unread(self):
        # The declared size alone is enough: no body bytes are sent, and the 413 still comes back.
        st, out = self.raw_post({"Content-Type": "application/json", "Content-Length": str(MAX_BODY + 1)})
        self.assertEqual((st, out), (413, {"error": "Request is too large"}))

    def test_body_over_limit_streamed_is_refused(self):
        # No Content-Length: the server must count the chunks as they arrive and stop at the limit.
        piece = b" " * 100_000
        def chunks():
            sent = 0
            while sent < MAX_BODY + 1:
                sent += len(piece)
                yield b"%x\r\n%s\r\n" % (len(piece), piece)
            yield b"0\r\n\r\n"
        st, out = self.raw_post({"Content-Type": "application/json", "Transfer-Encoding": "chunked"}, chunks())
        self.assertEqual((st, out), (413, {"error": "Request is too large"}))

    def test_body_exactly_at_limit_still_works(self):
        # A valid backup padded with trailing spaces to exactly MAX_BODY bytes is accepted by /api/restore.
        snap = j(self.s.call("GET", "/api/backup"))[1]
        raw = json.dumps(snap).encode()
        padded = raw + b" " * (MAX_BODY - len(raw))
        self.assertEqual(len(padded), MAX_BODY)
        st, out = self.raw_post({"Content-Type": "application/json", "Content-Length": str(MAX_BODY)}, [padded])
        self.assertEqual(st, 200)

    def test_resume_and_match(self):
        c = self.s.call
        self.assertEqual(j(c("PUT", "/api/resume", {"text": "- Built Python APIs with SQLite and tests"}))[0], 200)
        i = j(c("POST", "/api/jobs", {"company": "M", "title": "T", "description": "- Experience building Python APIs\n- Kubernetes operations"}))[1]["id"]
        st, m = j(c("GET", f"/api/jobs/{i}/match"))
        self.assertEqual((st, m["counts"]["match"], m["counts"]["gap"]), (200, 1, 1))
        self.assertEqual(j(c("PUT", "/api/resume", {"text": 7}))[0], 400)
        self.assertEqual(c("GET", "/api/jobs/9999/match")[0], 404)

    def test_contacts_prep_import(self):
        c = self.s.call
        i = j(c("POST", "/api/jobs", {"company": "X", "title": "Y"}))[1]["id"]
        st, job = j(c("POST", f"/api/jobs/{i}/contacts", {"name": "Dana", "email": "d@example.com"}))
        self.assertEqual((st, job["contacts"][0]["name"]), (201, "Dana"))
        cid = job["contacts"][0]["id"]
        self.assertEqual(j(c("PATCH", f"/api/jobs/{i}/contacts/{cid}", {"role": "Recruiter"}))[1]["contacts"][0]["role"], "Recruiter")
        self.assertEqual(j(c("POST", f"/api/jobs/{i}/contacts", {"name": "Bad", "email": "nope"}))[0], 400)
        self.assertEqual(j(c("DELETE", f"/api/jobs/{i}/contacts/{cid}"))[1]["contacts"], [])
        job = j(c("POST", f"/api/jobs/{i}/prep/defaults"))[1]
        pid = job["prep"][0]["id"]
        self.assertTrue(j(c("PATCH", f"/api/jobs/{i}/prep/{pid}", {"done": True}))[1]["prep"][0]["done"])
        self.assertEqual(j(c("POST", f"/api/jobs/{i}/prep", {"text": "One more"}))[0], 201)
        self.assertEqual(c("DELETE", f"/api/jobs/{i}/prep/99999")[0], 404)
        self.assertEqual(j(c("POST", "/api/import", {"csv": "company,title\nImported Co,Analyst\n"}))[1], {"imported": 1})
        self.assertEqual(j(c("POST", "/api/import", {"csv": "nope"}))[0], 400)

    def test_listed_jobs_carry_their_people(self):
        # Issue #46: the board card offers "Contacted" only when the job has someone on it,
        # so the board's own list has to carry each job's contacts, oldest first.
        c = self.s.call
        i = j(c("POST", "/api/jobs", {"company": "Peopleco", "title": "Analyst", "stage": 1}))[1]["id"]
        self.assertEqual(j(c("GET", f"/api/jobs/{i}"))[1]["contacts"], [])
        first = j(c("POST", f"/api/jobs/{i}/contacts", {"name": "Dana"}))[1]["contacts"][0]["id"]
        j(c("POST", f"/api/jobs/{i}/contacts", {"name": "Eli"}))
        listed = next(x for x in j(c("GET", "/api/jobs"))[1] if x["id"] == i)
        self.assertEqual([x["name"] for x in listed["contacts"]], ["Dana", "Eli"])
        self.assertEqual(listed["contacts"][0]["id"], first)
        # other jobs without people still list, with an empty list rather than a missing key
        other = j(c("POST", "/api/jobs", {"company": "Lonely", "title": "Analyst"}))[1]["id"]
        listed = next(x for x in j(c("GET", "/api/jobs"))[1] if x["id"] == other)
        self.assertEqual(listed["contacts"], [])

    def test_errors(self):
        c = self.s.call
        self.assertEqual(j(c("POST", "/api/jobs", {"company": "", "title": "x"}))[0], 400)
        self.assertEqual(j(c("POST", "/api/jobs", [1]))[0], 400)
        self.assertEqual(c("GET", "/api/jobs/abc")[0], 404)
        self.assertEqual(c("GET", "/api/jobs/9999")[0], 404)
        req = urllib.request.Request(self.s.base + "/api/jobs", method="POST", data=b"{nope", headers={"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as cm: urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 400)

    def test_every_response_carries_the_security_headers(self):
        # Issue #688: the page, /api JSON, an error and a download all refuse framing and sniffing.
        want = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'"}
        self.assertEqual(self.s.call("GET", "/api/jobs/999999")[0], 404)
        for path in ("/", "/api/jobs", "/api/jobs/999999", "/api/export.csv"):
            for name, value in want.items():
                self.assertEqual(self.s.header(path, name), value, f"{name} on {path}")

    def test_ui_missing_is_clear(self):
        st, raw = self.s.call("GET", "/")
        self.assertIn(st, (200, 404))

    def test_backup_and_export_headers_carry_the_local_name(self):
        # Issue #411: the server's Content-Disposition names the file the way the app's own download
        # saves it — the local day and the job count — so a curl download lands under the same name.
        import datetime as dt
        from jobledger.service import download_name
        today = self.s.app.state.tracker._today()
        st, raw = self.s.call("GET", "/api/backup")
        self.assertEqual(st, 200)
        jobs = len(json.loads(raw)["jobs"])
        want = f'attachment; filename="{download_name("backup", today, jobs)}"'
        self.assertEqual(self.s.header("/api/backup", "Content-Disposition"), want)
        # the spreadsheet carries the same day and count, with a .csv suffix
        self.assertEqual(self.s.header("/api/export.csv", "Content-Disposition"),
                         f'attachment; filename="{download_name("export", today, jobs)}"')
        # and the name shape pins the reading: jobledger-<kind>-YYYY-MM-DD-<N>jobs.<ext>
        for kind, ext in (("backup", "json"), ("export", "csv")):
            self.assertRegex(self.s.header("/api/backup" if kind == "backup" else "/api/export.csv", "Content-Disposition"),
                             re.compile(rf'^attachment; filename="jobledger-{kind}-\d{{4}}-\d{{2}}-\d{{2}}-\d+jobs?\.{ext}"$'))


class Auth(unittest.TestCase):
    def test_token(self):
        s = Server(token="s3cret")
        try:
            self.assertEqual(s.call("GET", "/api/health")[0], 200)
            self.assertEqual(s.call("GET", "/api/jobs")[0], 401)
            self.assertEqual(s.call("GET", "/api/jobs", token="wrong")[0], 401)
            self.assertEqual(s.call("GET", "/api/jobs", token="s3cret")[0], 200)
            self.assertEqual(s.call("GET", "/api/jobs?token=s3cret")[0], 401)  # never in the URL
            # With a token, any host name is fine (e.g. behind an HTTPS tunnel), but other sites still cannot write.
            self.assertEqual(s.call("GET", "/api/jobs", token="s3cret", headers={"Host": "me.example.net"})[0], 200)
            self.assertEqual(s.call("POST", "/api/jobs", {"company": "A", "title": "x"}, token="s3cret",
                                    headers={"Host": "me.example.net", "Origin": "https://me.example.net"})[0], 201)
            self.assertEqual(s.call("POST", "/api/jobs", {"company": "A", "title": "x"}, token="s3cret",
                                    headers={"Host": "me.example.net", "Origin": "https://evil.example"})[0], 403)
        finally:
            s.stop()


class FakeClock:
    """Injected as make_app's clock, so the window can be moved on without sleeping (issue #1272)."""
    def __init__(self): self.now = 1_800_000_000.0
    def __call__(self): return self.now


class FailedTokenLimit(unittest.TestCase):
    def test_five_wrong_tokens_in_a_minute_lock_the_address_out(self):
        clock = FakeClock()
        s = Server(token="s3cret", clock=clock)
        try:
            for _ in range(5):
                self.assertEqual(s.call("GET", "/api/jobs", token="wrong")[0], 401)
            # The 6th is refused before its token is checked, so the right one gets 429 too.
            st, raw = s.call("GET", "/api/jobs", token="s3cret")
            self.assertEqual((st, json.loads(raw)["error"]), (429, "Too many wrong tokens from this address. Wait a minute, then try again."))
            self.assertEqual(s.call("GET", "/api/jobs", token="wrong")[0], 429)
            # Still locked just before the window has run out, and refused requests do not extend the lock.
            clock.now += 59
            self.assertEqual(s.call("GET", "/api/jobs", token="s3cret")[0], 429)
            # At 60 seconds the first failure has aged out, so the address may try again.
            clock.now += 1
            self.assertEqual(s.call("GET", "/api/jobs", token="s3cret")[0], 200)
        finally:
            s.stop()

    def test_retry_after_says_how_long_to_wait(self):
        clock = FakeClock()
        s = Server(token="s3cret", clock=clock)
        try:
            for _ in range(5):
                s.call("GET", "/api/jobs", token="wrong")
            req = urllib.request.Request(s.base + "/api/jobs", headers={"Authorization": "Bearer s3cret"})
            with self.assertRaises(urllib.error.HTTPError) as cm: urllib.request.urlopen(req)
            self.assertEqual(cm.exception.code, 429)
            self.assertEqual(cm.exception.headers["Retry-After"], "60")
        finally:
            s.stop()

    def test_a_right_token_before_the_limit_works_and_clears_only_its_own_count(self):
        clock = FakeClock()
        s = Server(token="s3cret", clock=clock)
        try:
            for _ in range(4):
                self.assertEqual(s.call("GET", "/api/jobs", token="wrong")[0], 401)
            self.assertEqual(s.call("GET", "/api/jobs", token="s3cret")[0], 200)
            # The right token cleared the four, so five more wrong ones are allowed before the lock.
            for _ in range(5):
                self.assertEqual(s.call("GET", "/api/jobs", token="wrong")[0], 401)
            self.assertEqual(s.call("GET", "/api/jobs", token="s3cret")[0], 429)
        finally:
            s.stop()

    def test_the_window_slides_so_old_failures_stop_counting(self):
        clock = FakeClock()
        s = Server(token="s3cret", clock=clock)
        try:
            for _ in range(4):
                s.call("GET", "/api/jobs", token="wrong")
            clock.now += 30
            self.assertEqual(s.call("GET", "/api/jobs", token="wrong")[0], 401)  # 5th failure, at t+30
            # The first four are now 61 seconds old and have expired; only the 5th still counts.
            clock.now += 31
            for _ in range(4):
                self.assertEqual(s.call("GET", "/api/jobs", token="wrong")[0], 401)
            self.assertEqual(s.call("GET", "/api/jobs", token="wrong")[0], 429)  # 5 in the window again
        finally:
            s.stop()


class FailureTable(unittest.TestCase):
    def test_at_most_a_thousand_addresses_are_remembered(self):
        clock = FakeClock()
        log = FailureLog(clock)
        for i in range(MAX_FAILURE_ADDRESSES + 1):
            log.failed(f"10.0.{i // 256}.{i % 256}")
        self.assertEqual(len(log.times), 1000)
        self.assertNotIn("10.0.0.0", log.times)  # the one that failed longest ago was forgotten
        self.assertIn("10.0.3.231", log.times)

    def test_a_failure_for_a_known_address_does_not_evict_anyone(self):
        clock = FakeClock()
        log = FailureLog(clock, max_addresses=2)
        log.failed("a"); log.failed("b"); log.failed("a")
        self.assertEqual(list(log.times), ["b", "a"])

    def test_a_right_token_clears_only_that_address(self):
        clock = FakeClock()
        log = FailureLog(clock)
        for _ in range(FAILED_TOKEN_LIMIT):
            log.failed("a"); log.failed("b")
        log.succeeded("a")
        self.assertEqual(log.retry_in("a"), 0)
        self.assertGreater(log.retry_in("b"), 0)


class CrossSite(unittest.TestCase):
    """Another website open in the same browser must not be able to change or read your data."""

    @classmethod
    def setUpClass(cls): cls.s = Server()
    @classmethod
    def tearDownClass(cls): cls.s.stop()

    def jobs(self):
        return len(json.loads(self.s.call("GET", "/api/jobs?closed=1")[1]))

    def test_other_origin_cannot_write(self):
        before = self.jobs()
        for path, body in (("/api/jobs", {"company": "Evil", "title": "x"}), ("/api/restore", {"app": "jobledger"})):
            st, _ = self.s.call("POST", path, body, headers={"Origin": "https://evil.example"})
            self.assertEqual(st, 403, path)
        self.assertEqual(self.s.call("POST", "/api/jobs", {"company": "Evil", "title": "x"}, headers={"Origin": "null"})[0], 403)
        self.assertEqual(self.s.call("POST", "/api/jobs", {"company": "Evil", "title": "x"}, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.s.call("DELETE", "/api/jobs/1", headers={"Origin": "http://localhost:1"})[0], 403)  # another port is another site
        self.assertEqual(self.jobs(), before)

    def test_simple_form_body_is_rejected(self):
        # A plain form or no-cors fetch can only send text/plain, form or multipart bodies.
        for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"):
            st, _ = self.s.call("POST", "/api/jobs", raw=b'{"company":"Evil","title":"x"}', headers={"Content-Type": ctype})
            self.assertEqual(st, 400, ctype)

    def test_same_origin_works(self):
        origin = self.s.base  # what the app's own page sends
        self.assertEqual(self.s.call("POST", "/api/jobs", {"company": "Mine", "title": "x"}, headers={"Origin": origin})[0], 201)
        self.assertEqual(self.s.call("POST", "/api/jobs", {"company": "Mine", "title": "x"},
                                     headers={"Origin": origin.replace("127.0.0.1", "localhost"), "Host": origin.split("//")[1].replace("127.0.0.1", "localhost")})[0], 201)

    def test_rebound_host_name_is_refused(self):
        # DNS rebinding: evil.example made to resolve to 127.0.0.1 is same-origin to the browser, so check the Host.
        self.assertEqual(self.s.call("GET", "/api/jobs", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.s.call("GET", "/api/backup", headers={"Host": "evil.example:8000"})[0], 403)

    def test_listed_host_is_allowed(self):
        s = Server(hosts=["laptop.local"])
        try:
            self.assertEqual(s.call("GET", "/api/jobs", headers={"Host": "laptop.local:8000"})[0], 200)
            self.assertEqual(s.call("GET", "/api/jobs", headers={"Host": "evil.example"})[0], 403)
        finally:
            s.stop()


class Shutdown(unittest.TestCase):
    def test_database_closed_on_stop(self):
        import sqlite3
        s = Server()
        s.stop()
        with self.assertRaises(sqlite3.ProgrammingError):
            s.app.state.db.conn.execute("SELECT 1")


class SearchAndCalendar(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.s = Server()
    @classmethod
    def tearDownClass(cls): cls.s.stop()

    def test_search_and_ics(self):
        c = self.s.call
        _, a = j(c("POST", "/api/jobs", {"company": "Initech", "title": "Analyst", "stage": 1}))
        _, b = j(c("POST", "/api/jobs", {"company": "Hooli", "title": "PM"}))
        self.assertEqual(j(c("GET", "/api/search?q=initech"))[1], {"ids": [a["id"]]})
        self.assertEqual(c("GET", "/api/search?q=" + "x" * 201)[0], 400)
        req = urllib.request.Request(self.s.base + f"/api/jobs/{a['id']}/calendar.ics")
        with urllib.request.urlopen(req) as r:
            self.assertTrue(r.headers["Content-Type"].startswith("text/calendar"))
            self.assertIn("attachment", r.headers["Content-Disposition"])
            self.assertIn(b"BEGIN:VEVENT", r.read())
        self.assertEqual(c("GET", f"/api/jobs/{b['id']}/calendar.ics")[0], 400)  # saved, no date
        st, raw = c("GET", "/api/calendar.ics")
        self.assertEqual(st, 200)
        self.assertIn(b"Initech", raw); self.assertNotIn(b"Hooli", raw)

    def test_download_names_carry_the_local_day_and_type(self):
        # Issue #1041: every download names its file with the local day and sends the type that matches
        # it, so a phone browser saves a .ics, .csv or .json rather than a bare name or text/plain.
        from jobledger.service import calendar_name, download_name
        c = self.s.call
        today = self.s.app.state.tracker._today()
        _, a = j(c("POST", "/api/jobs", {"company": "Globex", "title": "Clerk", "stage": 1}))
        jobs = len(json.loads(c("GET", "/api/backup")[1])["jobs"])
        cases = [
            (f"/api/jobs/{a['id']}/calendar.ics", "text/calendar", calendar_name(a["id"], today)),
            ("/api/calendar.ics", "text/calendar", calendar_name(None, today)),
            ("/api/export.csv", "text/csv", download_name("export", today, jobs)),
            ("/api/backup", "application/json", download_name("backup", today, jobs)),
        ]
        for path, ctype, name in cases:
            with self.subTest(path=path):
                with urllib.request.urlopen(urllib.request.Request(self.s.base + path)) as r:
                    self.assertTrue(r.headers["Content-Type"].startswith(ctype), r.headers["Content-Type"])
                    self.assertEqual(r.headers["Content-Disposition"], f'attachment; filename="{name}"')
                    self.assertRegex(name, r"\d{4}-\d{2}-\d{2}")


class PostingAndInterviews(unittest.TestCase):
    def test_posting_endpoint_and_interviews(self):
        from jobledger import posting
        def fake(url):
            if "bad" in url:
                raise posting.PostingError("Could not load that page")
            return {"source": "posting", "fields": {"company": "Initech", "title": "Analyst", "url": url}}
        s = Server(read_posting=fake)
        try:
            st, r = j(s.call("POST", "/api/posting", {"url": "https://jobs.example/1"}))
            self.assertEqual((st, r["fields"]["company"]), (200, "Initech"))
            st, r = j(s.call("POST", "/api/posting", {"url": "https://bad.example/"}))
            self.assertEqual((st, r["error"]), (400, "Could not load that page"))
            self.assertEqual(s.call("POST", "/api/posting", {"url": "https://jobs.example/1"}, headers={"Origin": "https://evil.example"})[0], 403)
            _, job = j(s.call("POST", "/api/jobs", {"company": "A", "title": "x"}))
            st, g = j(s.call("POST", f"/api/jobs/{job['id']}/interviews", {"starts_at": "2031-05-06T10:00", "label": "Panel"}))
            self.assertEqual((st, g["interviews"][0]["label"]), (201, "Panel"))
            iid = g["interviews"][0]["id"]
            self.assertEqual(j(s.call("PATCH", f"/api/jobs/{job['id']}/interviews/{iid}", {"minutes": 30}))[1]["interviews"][0]["minutes"], 30)
            self.assertEqual(j(s.call("GET", "/api/pulse"))[1]["upcoming_interviews"], [])  # more than two weeks away
            self.assertEqual(j(s.call("DELETE", f"/api/jobs/{job['id']}/interviews/{iid}"))[1]["interviews"], [])
            self.assertEqual(s.call("DELETE", f"/api/jobs/{job['id']}/interviews/{iid}")[0], 404)
        finally:
            s.stop()

    def test_real_reader_refuses_local_addresses(self):
        s = Server()
        try:
            st, r = j(s.call("POST", "/api/posting", {"url": s.base + "/api/backup"}))
            self.assertEqual(st, 400)
            self.assertIn("local network", r["error"])
        finally:
            s.stop()


class PhoneAppOrigins(unittest.TestCase):
    def test_listed_phone_app_can_connect_with_the_token(self):
        app_site = "https://me.github.io"
        s = Server(token="pw", origins=[app_site + "/"])
        try:
            h = {"Origin": app_site}
            req = urllib.request.Request(s.base + "/api/jobs", method="OPTIONS",
                                         headers={**h, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization, content-type"})
            with urllib.request.urlopen(req) as r:
                self.assertEqual(r.status, 204)
                self.assertEqual(r.headers["Access-Control-Allow-Origin"], app_site)
                self.assertIn("authorization", r.headers["Access-Control-Allow-Headers"])
                self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")  # #688: preflights too
                self.assertEqual(r.headers["X-Frame-Options"], "DENY")
            st, _ = s.call("POST", "/api/jobs", {"company": "A", "title": "x"}, token="pw", headers={**h, "Sec-Fetch-Site": "cross-site"})
            self.assertEqual(st, 201)
            self.assertEqual(s.call("GET", "/api/jobs", headers=h)[0], 401)  # still needs the password
            self.assertEqual(s.call("POST", "/api/jobs", {"company": "B", "title": "x"}, token="pw", headers={"Origin": "https://evil.example"})[0], 403)
            req = urllib.request.Request(s.base + "/api/health", headers={"Origin": "https://evil.example"})
            with urllib.request.urlopen(req) as r:
                self.assertIsNone(r.headers["Access-Control-Allow-Origin"])  # other sites cannot read answers
        finally:
            s.stop()

    def test_origins_need_a_token(self):
        with self.assertRaisesRegex(ValueError, "JL_TOKEN"):
            make_app(origins=["https://me.github.io"])


class AssetRoute(unittest.TestCase):
    """The catch-all `/{name}` is the only route that reads files; it must serve the listed assets and nothing else."""
    ASSETS = {"manifest.webmanifest": "application/manifest+json", "sw.js": "text/javascript", "icon-192.png": "image/png",
              "icon-512.png": "image/png", "icon-maskable-512.png": "image/png"}
    REFUSED = ["/secret.txt", "/sw-phone.js", "/index.html", "/%2e%2e%2fsecret.txt", "/..%2fjobledger%2fapi.py"]

    def site(self, token=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        (d / "index.html").write_text("<!doctype html>home")
        for name in self.ASSETS: (d / name).write_bytes(b"asset:" + name.encode())
        (d / "secret.txt").write_bytes(b"TOP-SECRET")
        s = Server(static_dir=str(d), token=token)
        self.addCleanup(s.stop)
        return s

    def no_redirects(self, s, path):
        """(status, headers, body) for a GET that is not followed to another address."""
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **kw): return None
        opener = urllib.request.build_opener(NoRedirect)
        try:
            with opener.open(s.base + path) as r: return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e: return e.code, e.headers, e.read()

    def check_assets_and_refusals(self, s):
        # Starlette answers a trailing slash with a 307 to the bare name (redirect_slashes), not a 404. The redirect
        # carries no file content and points at the same public asset, so it is written down here as current behaviour.
        status, headers, body = self.no_redirects(s, "/manifest.webmanifest/")
        self.assertEqual(status, 307)
        self.assertEqual(headers["Location"].rsplit("/", 1)[-1], "manifest.webmanifest")
        self.assertEqual(body, b"")
        for name, media in self.ASSETS.items():
            with urllib.request.urlopen(s.base + "/" + name) as r:
                self.assertEqual(r.status, 200, name)
                self.assertEqual(r.headers["Content-Type"].split(";")[0], media, name)
                self.assertEqual(r.headers["Cache-Control"], "no-cache", name)
                self.assertEqual(r.read(), b"asset:" + name.encode(), name)
        for path in self.REFUSED:
            status, _, body = self.no_redirects(s, path)
            self.assertEqual(status, 404, path)
            self.assertNotIn(b"TOP-SECRET", body, path)  # no file content leaks, whatever the message says
            self.assertNotIn(b"asset:", body, path)
            self.assertNotIn(b"<!doctype html>home", body, path)
            self.assertNotIn(b"def make_app", body, path)

    def test_listed_assets_serve_and_everything_else_is_404(self):
        self.check_assets_and_refusals(self.site())

    def test_same_rules_with_a_token(self):
        s = self.site(token="s3cret")
        self.check_assets_and_refusals(s)
        # Assets stay public with a token set; the API stays gated.
        self.assertEqual(s.call("GET", "/api/jobs")[0], 401)
        self.assertEqual(s.call("GET", "/api/jobs", token="s3cret")[0], 200)


class EveryWriteRouteRefusesOddBodies(unittest.TestCase):
    """Walks the route table, so a new write route that forgets the object check answers 400/404, never a 500."""

    # Routes that answer 2xx to a body that is not an object, by method and path, with the reason.
    # Neither handler reads the body, so there is nothing to refuse.
    ALLOWED_2XX = {
        ("POST", "/api/jobs/{id}/reopen"): "reopens the job without reading the body",
        ("POST", "/api/jobs/{id}/prep/defaults"): "adds the default checklist without reading the body",
    }
    BODIES = [[], 5, "x", None, {"x": []}]

    @classmethod
    def setUpClass(cls):
        cls.s = Server()
        c = cls.s.call
        job = j(c("POST", "/api/jobs", {"company": "Acme", "title": "Analyst"}))[1]
        cls.ids = {"id": job["id"]}
        cls.ids["contacts"] = j(c("POST", f"/api/jobs/{job['id']}/contacts", {"name": "Dana"}))[1]["contacts"][0]["id"]
        cls.ids["interviews"] = j(c("POST", f"/api/jobs/{job['id']}/interviews", {"starts_at": "2031-05-06T10:00"}))[1]["interviews"][0]["id"]
        cls.ids["prep"] = j(c("POST", f"/api/jobs/{job['id']}/prep", {"text": "Read the posting"}))[1]["prep"][0]["id"]

    @classmethod
    def tearDownClass(cls): cls.s.stop()

    def fill(self, path):
        """The route with a real job id and a real contact, interview or checklist id in each slot."""
        path = path.replace("{id}", str(self.ids["id"]))
        return re.sub(r"/(contacts|interviews|prep)/\{sid\}", lambda m: f"/{m.group(1)}/{self.ids[m.group(1)]}", path)

    def test_every_write_route_refuses_odd_bodies_with_a_400_or_404(self):
        seen, covered = 0, set()
        for route in self.s.app.routes:
            for method in sorted(set(getattr(route, "methods", None) or ()) & {"POST", "PUT", "PATCH"}):
                seen += 1
                key = (method, route.path)
                for body in self.BODIES:
                    with self.subTest(method=method, path=route.path, body=body):
                        st, raw = self.s.call(method, self.fill(route.path), raw=json.dumps(body).encode())
                        self.assertNotEqual(st, 500, f"{method} {route.path} crashed on {body!r}")
                        if key in self.ALLOWED_2XX:
                            covered.add(key)
                        if 200 <= st < 300:
                            # Only an object body may succeed (unknown fields are ignored), or an allow-listed route.
                            self.assertTrue(isinstance(body, dict) or key in self.ALLOWED_2XX,
                                            f"{method} {route.path} answered {st} to {body!r}")
                            continue
                        self.assertIn(st, (400, 404), f"{method} {route.path} answered {st}")
                        self.assertIsInstance(json.loads(raw).get("error"), str)
        self.assertGreater(seen, 0)
        self.assertEqual(set(self.ALLOWED_2XX) - covered, set(), "allow-list names a route that no longer exists")


if __name__ == "__main__":
    unittest.main()


class BlockingWorkLeavesTheLoopFree(unittest.TestCase):
    """Issue #1153: a slow import (or restore, backup, export, search, pulse) runs in a worker thread,
    so the phone's other requests are still answered while it works."""

    def test_health_answers_while_a_slow_import_runs(self):
        s = Server()
        self.addCleanup(s.stop)
        tracker = s.app.state.tracker
        real = tracker.import_csv
        started = threading.Event()

        def slow(text):
            started.set()
            time.sleep(0.5)
            return real(text)
        tracker.import_csv = slow
        done = {}
        th = threading.Thread(target=lambda: done.update(res=s.call("POST", "/api/import", {"csv": "company,title\nAcme,Analyst\n"})))
        th.start()
        self.assertTrue(started.wait(2))
        t0 = time.monotonic()
        st, _ = s.call("GET", "/api/health")
        took = time.monotonic() - t0
        th.join(5)
        self.assertEqual(st, 200)
        self.assertLess(took, 0.2)
        self.assertEqual(done["res"][0], 201)
