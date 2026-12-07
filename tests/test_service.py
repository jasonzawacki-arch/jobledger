import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import csv, datetime as dt, io, json, sqlite3, unittest, zoneinfo
from jobledger.db import Database
from jobledger.service import DAY, NotFound, Tracker, ValidationError, download_name
from jobledger.reminders import details, interview_details, _posting_line

T0 = 1_800_000_000.0  # fixed start


class Clock:
    def __init__(self): self.t = T0
    def __call__(self): return self.t
    def advance(self, days): self.t += days * DAY


OPEN = []


def make(tz=dt.timezone.utc):
    c = Clock()
    OPEN.append(Database())
    return Tracker(OPEN[-1], c, tz=tz), c


def tearDownModule():
    while OPEN: OPEN.pop().close()


class Rules(unittest.TestCase):
    def test_required_fields_and_url(self):
        t, _ = make()
        with self.assertRaises(ValidationError): t.add_job({"company": "", "title": "x"})
        with self.assertRaises(ValidationError): t.add_job({"company": "A", "title": "x", "url": "javascript:alert(1)"})
        with self.assertRaises(ValidationError): t.add_job({"company": "A", "title": "x", "posted_on": "tomorrow"})
        # Issue #288: the url rule is case-insensitive, so a job may be saved with an uppercase scheme
        self.assertEqual(t.add_job({"company": "A", "title": "x", "url": "HTTPS://example.com/job"})["url"], "HTTPS://example.com/job")

    def test_stage_moves_log_events_and_track_max(self):
        t, c = make()
        j = t.add_job({"company": "A", "title": "B"})
        c.advance(2); t.move(j["id"], 3)
        c.advance(1); t.move(j["id"], 1)
        got = t.get_job(j["id"])
        self.assertEqual((got["stage"], got["max_stage"]), (1, 3))
        self.assertEqual([e["kind"] for e in got["events"]], ["stage", "stage", "created"])
        with self.assertRaises(ValidationError): t.move(j["id"], 5)
        with self.assertRaises(ValidationError): t.move(j["id"], True)

    def test_rejected_patch_changes_nothing(self):
        # Reproduces item #37: PATCH {company: 'B', stage: 9} answered 400 but had already saved company.
        t, c = make()
        j = t.add_job({"company": "A", "title": "Analyst", "stage": 1})
        before = t.get_job(j["id"])
        for bad in ({"company": "B", "stage": 9}, {"company": "B", "stage": True}, {"company": "B", "stage": None},
                    {"title": "Changed", "follow_up_on": "tomorrow"}, {"company": "B", "stage": 2, "url": "javascript:x"}):
            with self.assertRaises(ValidationError, msg=bad): t.update_job(j["id"], bad)
        after = t.get_job(j["id"])
        self.assertEqual((after["company"], after["title"], after["stage"]), ("A", "Analyst", 1))
        self.assertEqual(after["stage"], before["stage"])
        self.assertEqual(after["updated_at"], before["updated_at"])  # not even a timestamp write
        self.assertEqual([(e["id"], e["kind"], e["text"]) for e in after["events"]],
                         [(e["id"], e["kind"], e["text"]) for e in before["events"]])  # no stage/follow-up event
        # a patch that is entirely valid still applies, fields and stage together
        c.advance(1)
        got = t.update_job(j["id"], {"company": "B", "stage": 2})
        self.assertEqual((got["company"], got["stage"]), ("B", 2))
        self.assertEqual([e["text"] for e in got["events"]][:2], ["Moved from Applied to Screen.", "Applied."])

    def test_close_and_reopen(self):
        t, _ = make()
        j = t.add_job({"company": "A", "title": "B", "stage": 1})
        t.close(j["id"], "ghosted")
        self.assertEqual(t.list_jobs(), [])
        self.assertEqual(len(t.list_jobs(include_closed=True)), 1)
        t.reopen(j["id"])
        self.assertIsNone(t.get_job(j["id"])["closed_reason"])
        with self.assertRaises(ValidationError): t.close(j["id"], "bored")

    def test_follow_up_rules(self):
        t, c = make()
        a = t.add_job({"company": "A", "title": "x", "stage": 1})
        saved = t.add_job({"company": "S", "title": "x"})
        offer = t.add_job({"company": "O", "title": "x", "stage": 1}); t.move(offer["id"], 4)
        c.advance(9)
        due = lambda: {j["id"] for j in t.list_jobs() if j["follow_up_due"]}
        self.assertEqual(due(), set())
        c.advance(1)
        self.assertEqual(due(), {a["id"]})  # idle 10 days; saved and offer never nag
        t.add_note(a["id"], "emailed recruiter")
        self.assertEqual(due(), set())  # activity resets idle
        t.update_job(a["id"], {"follow_up_on": "2027-01-01"})
        c.advance(60)
        self.assertEqual(due(), {a["id"]})  # explicit date wins
        t.close(a["id"], "rejected")
        self.assertEqual(due(), set())

    def test_pulse_funnel(self):
        t, _ = make()
        a = t.add_job({"company": "A", "title": "x", "stage": 1}); t.move(a["id"], 3); t.close(a["id"], "rejected")
        t.add_job({"company": "B", "title": "x", "stage": 1})
        p = t.pulse()
        self.assertEqual(p["reached"], [2, 2, 1, 1, 0])
        self.assertEqual((p["active"], p["total"], p["closed"]["rejected"]), (1, 2, 1))
        self.assertEqual(p["reached_screen_pct"], 50)

    def test_notes(self):
        t, _ = make()
        j = t.add_job({"company": "A", "title": "x"})
        with self.assertRaises(ValidationError): t.add_note(j["id"], "  ")
        with self.assertRaises(ValidationError): t.add_note(j["id"], "x" * 2001)
        with self.assertRaises(NotFound): t.add_note(999, "hi")

    def test_delete_cascades(self):
        t, _ = make()
        j = t.add_job({"company": "A", "title": "x"})
        t.delete_job(j["id"])
        n = t.db.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        self.assertEqual(n, 0)

    def test_csv_formula_guard(self):
        t, _ = make()
        t.add_job({"company": "=HYPERLINK(\"http://x\")", "title": "+cmd", "stage": 1})
        rows = list(csv.reader(io.StringIO(t.export_csv())))
        self.assertTrue(rows[1][rows[0].index("company")].startswith("'="))
        self.assertTrue(rows[1][rows[0].index("title")].startswith("'+ ".strip()))

    def test_backup_round_trip(self):
        t, c = make()
        j = t.add_job({"company": "A", "title": "x", "stage": 1}); t.move(j["id"], 2); t.add_note(j["id"], "n")
        t.close(j["id"], "withdrawn")
        snap = json.loads(json.dumps(t.backup()))
        t2, _ = make()
        t2.add_job({"company": "old", "title": "gone"})
        t2.restore(snap)
        self.assertEqual(t2.backup()["jobs"], snap["jobs"])
        self.assertEqual(len(t2.list_jobs(include_closed=True)), 1)

    def test_restore_rejects_bad_data_and_keeps_existing(self):
        t, _ = make()
        t.add_job({"company": "keep", "title": "me"})
        good = t.backup()
        for bad in ([], {"app": "other"}, {**good, "version": 99}, {**good, "jobs": [{"company": "x"}]}, {**good, "jobs": [{**good["jobs"][0], "stage": 9}]}):
            with self.assertRaises(ValidationError): t.restore(bad)
        self.assertEqual(t.list_jobs()[0]["company"], "keep")

    def test_migrate_refuses_newer_schema(self):
        with Database() as d:
            d.conn.execute("PRAGMA user_version = 99")
            with self.assertRaises(Exception): d.migrate()

    def test_newer_database_file_is_refused_and_released(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.sqlite3")
            with Database(path) as d: d.conn.execute("PRAGMA user_version = 99")
            with self.assertRaises(RuntimeError): Database(path)

    def test_follow_up_date_uses_local_day(self):
        # T0 is 08:00 UTC, which is 03:00 the same day in New York. At 02:00 UTC the next day it is
        # still the evening before in New York, so a follow-up for that next day is not due yet there.
        ny = zoneinfo.ZoneInfo("America/New_York")
        for tz, expect in ((dt.timezone.utc, True), (ny, False)):
            t, c = make(tz)
            j = t.add_job({"company": "A", "title": "x", "stage": 1})
            c.advance(18 / 24)  # 02:00 UTC next day
            tomorrow_utc = dt.datetime.fromtimestamp(c(), dt.timezone.utc).date().isoformat()
            t.update_job(j["id"], {"follow_up_on": tomorrow_utc})
            self.assertEqual(t.get_job(j["id"])["follow_up_due"], expect, tz)

    def test_download_name_pins_n_jobs_for_one_or_more(self):
        # Issue #411: the name builder takes the day and the job count (closed jobs included by the
        # callers) and writes 1 job as "1job": jobledger-backup-2026-12-03-1job.json.
        d = dt.date(2026, 12, 3)
        self.assertEqual(download_name("backup", d, 1), "jobledger-backup-2026-12-03-1job.json")
        self.assertEqual(download_name("backup", d, 0), "jobledger-backup-2026-12-03-0jobs.json")
        self.assertEqual(download_name("backup", d, 4), "jobledger-backup-2026-12-03-4jobs.json")
        self.assertEqual(download_name("export", d, 4), "jobledger-export-2026-12-03-4jobs.csv")
        with self.assertRaises(ValueError):
            download_name("other", d, 4)

    def test_backup_and_export_names_use_local_day_and_total_count(self):
        # Issue #411: the backup and the spreadsheet both carry the local day the download was made,
        # not UTC's. T0 is 08:00 UTC = 03:00 the same day in New York; 18 hours later it is 02:00 UTC
        # the next day but still 21:00 the evening before in New York, so a UTC builder writes
        # tomorrow's date. Closed jobs count too: they ride in the backup and the spreadsheet.
        ny = zoneinfo.ZoneInfo("America/New_York")
        t, c = make(ny)
        a = t.add_job({"company": "A", "title": "x", "stage": 1})
        c.advance(18 / 24)
        ny_day = dt.datetime.fromtimestamp(c(), ny).date()
        utc_day = dt.datetime.fromtimestamp(c(), dt.timezone.utc).date()
        self.assertNotEqual(ny_day, utc_day)  # the premise of the test: the two days differ here
        self.assertEqual(t.backup_filename(), f"jobledger-backup-{ny_day.isoformat()}-1job.json")
        self.assertEqual(t.export_filename(), f"jobledger-export-{ny_day.isoformat()}-1job.csv")
        t.add_job({"company": "B", "title": "y"})
        t.close(a["id"], "rejected")
        self.assertTrue(t.backup_filename().endswith("-2jobs.json"), t.backup_filename())
        self.assertTrue(t.export_filename().endswith("-2jobs.csv"), t.export_filename())


class Search(unittest.TestCase):
    def test_matches_fields_notes_and_contacts(self):
        t, _ = make()
        a = t.add_job({"company": "Acme Corp", "title": "Data Analyst", "location": "Boston", "description": "Needs Tableau"})
        b = t.add_job({"company": "Globex", "title": "Analyst", "stage": 1})
        t.add_note(b["id"], "Spoke with Priya about SQL")
        t.add_contact(b["id"], {"name": "Dana Ruiz", "role": "Recruiter", "email": "dana@globex.example"})
        t.close(a["id"], "rejected")
        self.assertEqual(t.search("acme"), [a["id"]])  # closed jobs are found too
        self.assertEqual(t.search("ANALYST"), [a["id"], b["id"]])  # case-insensitive
        self.assertEqual(t.search("tableau"), [a["id"]])  # posting text
        self.assertEqual(t.search("priya"), [b["id"]])  # notes
        self.assertEqual(t.search("recruiter dana"), [b["id"]])  # contacts, every word must match
        self.assertEqual(t.search("analyst boston"), [a["id"]])
        self.assertEqual(t.search("analyst nowhere"), [])
        self.assertEqual(t.search("   "), [])
        with self.assertRaises(ValidationError): t.search("x" * 201)
        with self.assertRaises(ValidationError): t.search(None)

    def test_like_wildcards_are_plain_text(self):
        t, _ = make()
        t.add_job({"company": "A", "title": "x"})
        self.assertEqual(t.search("%"), [])
        self.assertEqual(t.search("_"), [])


class Reminders(unittest.TestCase):
    def test_reminder_dates(self):
        t, c = make()
        saved = t.add_job({"company": "S", "title": "x"})
        applied = t.add_job({"company": "A", "title": "x", "stage": 1})
        dated = t.add_job({"company": "D", "title": "x"})
        t.update_job(dated["id"], {"follow_up_on": "2027-02-01"})
        g = lambda j: t.get_job(j["id"])
        self.assertIsNone(g(saved)["reminder_on"])  # saved, no date: never nags
        self.assertEqual(g(applied)["reminder_on"], "2027-01-25")  # T0 is 2027-01-15, plus 10 idle days
        self.assertTrue(g(applied)["reminder_is_nudge"])
        self.assertEqual(g(dated)["reminder_on"], "2027-02-01")
        self.assertFalse(g(dated)["reminder_is_nudge"])
        c.advance(3); t.add_note(applied["id"], "nudged")
        self.assertEqual(g(applied)["reminder_on"], "2027-01-28")  # activity pushes the nudge back
        t.move(applied["id"], 4)
        self.assertIsNone(g(applied)["reminder_on"])  # offers never nag
        t.close(dated["id"], "withdrawn")
        self.assertIsNone(g(dated)["reminder_on"])

    def test_calendar_file(self):
        t, _ = make()
        a = t.add_job({"company": "Acme, Inc.", "title": "Analyst; Data \\ Ops", "stage": 1, "url": "https://example.com/job"})
        t.add_contact(a["id"], {"name": "Zoë Ångström-Nakamura", "role": "Recruiter, Talent", "email": "z@example.com"})
        t.add_job({"company": "Saved Co", "title": "x"})  # no reminder, left out
        text = t.calendar()
        self.assertTrue(text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n"))
        self.assertEqual(text.count("BEGIN:VEVENT"), 1)
        self.assertIn("DTSTART:20270125T090000Z\r\n", text)  # this tracker's zone is UTC, so 9:00 is 09:00Z
        self.assertIn("DTEND:20270125T091500Z\r\n", text)
        self.assertIn("UID:jobledger-job-1@jobledger.local", text)
        self.assertIn("TRIGGER:-PT0M", text)
        for line in text.split("\r\n"):
            self.assertLessEqual(len(line.encode()), 75, line)
        unfolded = text.replace("\r\n ", "")
        self.assertIn("SUMMARY:Follow up: Analyst\\; Data \\\\ Ops at Acme\\, Inc.", unfolded)
        self.assertIn("Contact: Zoë Ångström-Nakamura\\, Recruiter\\, Talent\\, z@example.com.", unfolded)
        self.assertIn("Posting: https://example.com/job", unfolded)  # the posting link is in the details
        self.assertEqual(t.calendar(a["id"]).count("BEGIN:VEVENT"), 1)
        with self.assertRaises(ValidationError): t.calendar(2)  # saved job with no date
        with self.assertRaises(NotFound): t.calendar(99)

    def test_posting_link_survives_any_case_of_the_scheme(self):
        # Issue #288: the url field accepts any case of the scheme (see _clean), so the calendar
        # details builders have to as well. HTTPS://example.com/job keeps its Posting line in the
        # follow-up ics, the interview ics and both Google Calendar links.
        from urllib.parse import parse_qs, urlsplit
        t, _ = make()
        url = "HTTPS://example.com/job"
        want = f"Posting: {url}"
        # follow-up ics and its Google link
        fu = t.add_job({"company": "Fu", "title": "Analyst", "stage": 1, "url": url, "follow_up_on": "2027-02-01"})
        self.assertIn(want, t.calendar(fu["id"]).replace("\r\n ", ""))
        self.assertIn(want, parse_qs(urlsplit(t.get_job(fu["id"])["calendar_link"]).query)["details"][0])
        # interview ics and its Google link
        iv = t.add_job({"company": "Iv", "title": "Analyst", "stage": 1, "url": url})
        t.add_interview(iv["id"], {"starts_at": "2027-01-18T14:30"})
        self.assertIn(want, t.calendar(iv["id"]).replace("\r\n ", ""))
        self.assertIn(want, parse_qs(urlsplit(t.get_job(iv["id"])["interviews"][0]["calendar_link"]).query)["details"][0])

    def test_a_url_that_is_not_http_or_https_is_still_left_out(self):
        # Issue #288: only http(s) urls become a Posting line — the same rule the url field enforces
        # (see _clean). A legacy value that is not http(s) (a restored backup written before the
        # rule tightened, say) is dropped from both details builders, not shown as a broken link.
        self.assertIsNone(_posting_line("javascript:alert(1)"))
        self.assertIsNone(_posting_line(""))
        self.assertNotIn("Posting:", details({"title": "x", "company": "A", "stage_name": "Applied", "url": "javascript:x"}))
        self.assertNotIn("Posting:", interview_details({}, {"title": "x", "company": "A", "url": "javascript:x"}))

    def test_calendar_uses_the_viewers_zone(self):
        t, _ = make()
        t.add_job({"company": "A", "title": "x", "stage": 1})
        ny = t.calendar(None, "America/New_York")
        self.assertIn("DTSTART:20270125T140000Z", ny)  # 9:00 AM in New York in January is 14:00 UTC
        floating, _ = make(tz=None)
        floating.add_job({"company": "A", "title": "x", "stage": 1})
        self.assertRegex(floating.calendar(), r"DTSTART:\d{8}T090000\r\n")  # no zone known: "floating" local time
        with self.assertRaises(ValidationError): t.calendar(None, "Not/AZone")

    def test_google_link(self):
        from urllib.parse import parse_qs, urlsplit
        t, _ = make()
        a = t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})
        link = t.get_job(a["id"])["calendar_link"]
        u = urlsplit(link)
        self.assertEqual((u.scheme, u.netloc), ("https", "calendar.google.com"))
        q = parse_qs(u.query)
        self.assertEqual(q["dates"], ["20270125T090000/20270125T091500"])
        self.assertEqual(q["text"], ["Follow up: Analyst at Acme"])
        self.assertIsNone(t.get_job(t.add_job({"company": "S", "title": "x"})["id"])["calendar_link"])


class Interviews(unittest.TestCase):
    def test_add_list_move_delete(self):
        t, c = make()  # T0 is 2027-01-15 08:00 UTC
        j = t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})
        g = t.add_interview(j["id"], {"starts_at": "2027-01-18T14:30", "minutes": 45, "label": "Phone screen", "place": "https://meet.example/x"})
        iv = g["interviews"][0]
        self.assertEqual((iv["starts_at"], iv["minutes"], iv["label"], iv["past"]), ("2027-01-18T14:30", 45, "Phone screen", False))
        self.assertIn("dates=20270118T143000%2F20270118T151500", iv["calendar_link"])
        self.assertIn("Phone screen scheduled for Mon Jan 18, 2:30 PM.", [e["text"] for e in g["events"]])
        self.assertEqual(g["next_interview"], "2027-01-18T14:30")
        self.assertEqual(t.list_jobs()[0]["next_interview"], "2027-01-18T14:30")
        self.assertEqual([u["company"] for u in t.upcoming_interviews()], ["Acme"])
        t.update_interview(j["id"], iv["id"], {"starts_at": "2027-01-19T09:00"})
        self.assertEqual(t.get_job(j["id"])["interviews"][0]["starts_at"], "2027-01-19T09:00")
        c.advance(5)  # Jan 20: it is over
        self.assertTrue(t.get_job(j["id"])["interviews"][0]["past"])
        self.assertIsNone(t.get_job(j["id"])["next_interview"])
        self.assertEqual(t.upcoming_interviews(), [])
        t.delete_interview(j["id"], iv["id"])
        self.assertEqual(t.get_job(j["id"])["interviews"], [])
        with self.assertRaises(NotFound): t.delete_interview(j["id"], iv["id"])

    def test_validation(self):
        t, _ = make()
        j = t.add_job({"company": "A", "title": "x"})
        for bad in ({}, {"starts_at": "tomorrow"}, {"starts_at": "2027-01-18T14:30+05:00"}, {"starts_at": "2027-01-18T14:30", "minutes": 0},
                    {"starts_at": "2027-01-18T14:30", "minutes": True}, {"starts_at": "2027-01-18T14:30", "label": "x" * 121}, None):
            with self.assertRaises(ValidationError, msg=bad): t.add_interview(j["id"], bad)
        with self.assertRaises(NotFound): t.add_interview(99, {"starts_at": "2027-01-18T14:30"})

    def test_upcoming_carries_the_prep_checklist_count(self):
        t, _ = make()
        j = t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})
        t.add_interview(j["id"], {"starts_at": "2027-01-18T14:30"})
        def row(): return (t.upcoming_interviews()[0]["prep_done"], t.upcoming_interviews()[0]["prep_total"])
        self.assertEqual(row(), (0, 0))  # no checklist: the row shows nothing
        g = t.add_prep(j["id"], "Research the team")
        t.add_prep(j["id"], "Practise STAR stories")
        t.add_prep(j["id"], "Prepare questions")
        self.assertEqual(row(), (0, 3))  # none done
        t.set_prep_done(j["id"], g["prep"][0]["id"], True)
        self.assertEqual(row(), (1, 3))  # partial
        for item in t.get_job(j["id"])["prep"]: t.set_prep_done(j["id"], item["id"], True)
        self.assertEqual(row(), (3, 3))  # all done

    def test_upcoming_window_is_wall_clock_and_minute_exact(self):
        # Issue #1164: the window ends on the same wall time `days` days on, through a clock change, and an
        # interview is over once its wall-clock end has passed. The phone's upcoming() cuts the same way.
        ny = zoneinfo.ZoneInfo("America/New_York")
        db = Database()
        self.addCleanup(db.close)
        now = [dt.datetime(2027, 3, 14, 1, 0, tzinfo=ny).timestamp()]  # 01:00 New York, before the 02:00 spring-forward
        t = Tracker(db, lambda: now[0], tz=ny)
        j = t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})["id"]
        for starts_at, minutes in (("2027-03-15T01:00", 30), ("2027-03-15T01:01", 30), ("2027-03-14T01:30", 60)):
            t.add_interview(j, {"starts_at": starts_at, "minutes": minutes})
        # the cutoff is 01:00 on the 15th, to the minute: on it is in, a minute past is out; 01:30 on the 14th is still ahead
        self.assertEqual([u["starts_at"] for u in t.upcoming_interviews(days=1)], ["2027-03-14T01:30", "2027-03-15T01:00"])
        now[0] = dt.datetime(2027, 3, 14, 3, 0, tzinfo=ny).timestamp()  # after the change: 01:30 ended at 02:30 on the wall
        self.assertEqual([u["starts_at"] for u in t.upcoming_interviews(days=1)], ["2027-03-15T01:00", "2027-03-15T01:01"])

    def test_upcoming_interview_pauses_the_nudge(self):
        t, c = make()
        j = t.add_job({"company": "A", "title": "x", "stage": 1})
        t.add_interview(j["id"], {"starts_at": "2027-02-20T10:00"})
        c.advance(20)  # idle well past 10 days, but the interview is still ahead
        g = t.get_job(j["id"])
        self.assertFalse(g["follow_up_due"]); self.assertIsNone(g["reminder_on"])
        t.update_job(j["id"], {"follow_up_on": "2027-02-01"})  # a date you set still counts
        self.assertTrue(t.get_job(j["id"])["follow_up_due"])

    def test_interview_order_and_past_flag_on_a_fixed_clock(self):
        # Issue #1193: upcoming first, soonest first; then the past ones, newest first. A running interview
        # (started, not yet ended) is not past. The clock is fixed at 2027-01-15 08:00 UTC.
        t, c = make()
        j = t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})["id"]
        for starts_at, minutes in (("2027-01-10T10:00", 60), ("2027-01-15T06:00", 60),
                                   ("2027-01-15T07:30", 60), ("2027-01-16T09:00", 45)):
            t.add_interview(j, {"starts_at": starts_at, "minutes": minutes})
        ivs = t.get_job(j)["interviews"]
        self.assertEqual([(i["starts_at"], i["past"]) for i in ivs], [
            ("2027-01-15T07:30", False), ("2027-01-16T09:00", False),
            ("2027-01-15T06:00", True), ("2027-01-10T10:00", True)])

    def test_interviews_in_calendar_backup_and_search(self):
        t, _ = make()
        j = t.add_job({"company": "A", "title": "x"})  # saved: no follow-up of its own
        t.add_interview(j["id"], {"starts_at": "2027-01-18T14:30", "label": "Panel", "place": "Room 4, 1 Main St"})
        one = t.calendar(j["id"]).replace("\r\n ", "")
        self.assertIn("UID:jobledger-interview-1@jobledger.local", one)
        self.assertIn("LOCATION:Room 4\\, 1 Main St", one)
        self.assertIn("TRIGGER:-PT60M", one)
        self.assertIn("jobledger-interview-1", t.calendar())
        self.assertEqual(t.search("panel"), [j["id"]])
        b = json.loads(json.dumps(t.backup()))
        t.delete_interview(j["id"], 1)
        t.restore(b)
        self.assertEqual(t.get_job(j["id"])["interviews"][0]["label"], "Panel")
        bad = json.loads(json.dumps(b)); bad["interviews"][0]["starts_at"] = "nope"
        with self.assertRaises(ValidationError): t.restore(bad)


class InterviewCalendar(unittest.TestCase):
    """Issue #1113: an interview's Google link and .ics event end at the right time, including when the
    interview runs past midnight (the end rolls into the next day) or runs most of a day."""

    def _tracker(self, tz=dt.timezone.utc):
        t, c = make(tz=tz)
        c.t = dt.datetime(2026, 12, 1, 12, tzinfo=dt.timezone.utc).timestamp()  # well before the interviews
        j = t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})
        return t, j["id"]

    def test_an_interview_at_2330_for_90_minutes_ends_the_next_day(self):
        from urllib.parse import parse_qs, urlsplit
        t, jid = self._tracker()
        iv = t.add_interview(jid, {"starts_at": "2026-12-06T23:30", "minutes": 90, "label": "Final"})["interviews"][0]
        self.assertEqual(parse_qs(urlsplit(iv["calendar_link"]).query)["dates"], ["20261206T233000/20261207T010000"])
        self.assertIn("DTSTART:20261206T233000Z\r\nDTEND:20261207T010000Z\r\n", t.calendar(jid, "UTC"))
        # New York is UTC-5 in December: 23:30 -> 04:30Z, 01:00 -> 06:00Z, both on the 7th
        self.assertIn("DTSTART:20261207T043000Z\r\nDTEND:20261207T060000Z\r\n", t.calendar(jid, "America/New_York"))
        # no zone known: the wall-clock times are written as "floating", so DTEND is the 7th at 01:00
        floating, fid = self._tracker(tz=None)
        floating.add_interview(fid, {"starts_at": "2026-12-06T23:30", "minutes": 90})
        self.assertIn("DTEND:20261207T010000\r\n", floating.calendar(fid))

    def test_a_600_minute_interview_at_0900_ends_the_same_day_at_1900(self):
        from urllib.parse import parse_qs, urlsplit
        t, jid = self._tracker()
        iv = t.add_interview(jid, {"starts_at": "2026-12-06T09:00", "minutes": 600})["interviews"][0]
        self.assertEqual(parse_qs(urlsplit(iv["calendar_link"]).query)["dates"], ["20261206T090000/20261206T190000"])
        # 19:00 in New York is midnight UTC, so the zone-adjusted end is the next UTC day
        ics = t.calendar(jid, "America/New_York")
        self.assertIn("DTSTART:20261206T140000Z\r\nDTEND:20261207T000000Z\r\n", ics)


class Source(unittest.TestCase):
    def test_source_field_export_import_and_old_backups(self):
        t, _ = make()
        j = t.add_job({"company": "A", "title": "x", "source": "Referral"})
        self.assertEqual(j["source"], "Referral")
        self.assertEqual(t.update_job(j["id"], {"source": "LinkedIn"})["source"], "LinkedIn")
        with self.assertRaises(ValidationError): t.update_job(j["id"], {"source": "x" * 81})
        out = t.export_csv()
        self.assertIn("source", out.splitlines()[0])
        t2, _ = make(); t2.import_csv(out)
        self.assertEqual(t2.list_jobs()[0]["source"], "LinkedIn")
        old = json.loads(json.dumps(t.backup()))
        for jj in old["jobs"]: del jj["source"]
        del old["interviews"]
        t.restore(old)  # backups from before sources and interviews still restore
        self.assertEqual(t.list_jobs()[0]["source"], "")


class Pulse(unittest.TestCase):
    def test_response_rate_reply_time_weeks_and_sources(self):
        t, c = make()  # Friday 2027-01-15
        a = t.add_job({"company": "A", "title": "x", "stage": 1, "source": "LinkedIn"})
        b = t.add_job({"company": "B", "title": "y", "source": "Referral"})  # saved first
        d = t.add_job({"company": "D", "title": "z", "stage": 1, "source": "LinkedIn"})
        t.add_job({"company": "S", "title": "never applied"})
        c.advance(3); t.move(a["id"], 2)  # heard back after 3 days
        c.advance(1); t.move(b["id"], 1)  # applied on day 4
        c.advance(5); t.close(b["id"], "rejected")  # heard back (a no) after 5 days
        t.close(d["id"], "ghosted")  # silence is not a reply
        p = t.pulse()
        self.assertEqual((p["applied_total"], p["heard_back"], p["response_rate_pct"], p["median_days_to_reply"]), (3, 2, 67, 4))
        self.assertEqual(len(p["weekly_applied"]), 8)
        self.assertEqual([w["applied"] for w in p["weekly_applied"]][-2:], [2, 1])  # week of Jan 11: A, D; week of Jan 18: B
        self.assertEqual(p["weekly_applied"][-1]["week_of"], "2027-01-18")
        self.assertEqual(p["by_source"], [{"source": "LinkedIn", "applied": 2, "heard_back": 1}, {"source": "Referral", "applied": 1, "heard_back": 1}])

    def test_empty(self):
        t, _ = make()
        p = t.pulse()
        self.assertEqual((p["applied_total"], p["response_rate_pct"], p["median_days_to_reply"], p["by_source"]), (0, None, None, []))


if __name__ == "__main__":
    unittest.main()


class Matching(unittest.TestCase):
    RESUME = "- Built a Python REST API with SQLite storage and an audit log (side project)\n- Wrote 53 automated tests and a CI workflow on GitHub Actions\n"
    POST = "Requirements:\n- Python and REST APIs\n- Automated testing and CI/CD\n- Experience with Kubernetes in production\n"

    def test_statuses_and_evidence_are_verbatim_resume_lines(self):
        from jobledger import matcher
        r = matcher.match(self.POST, self.RESUME)
        by = {x["requirement"]: x for x in r["requirements"]}
        self.assertEqual(by["Python and REST APIs"]["status"], "match")
        self.assertEqual(by["Automated testing and CI/CD"]["status"], "match")
        self.assertEqual(by["Experience with Kubernetes in production"]["status"], "gap")
        lines = matcher.resume_lines(self.RESUME)
        for x in r["requirements"]:
            if "evidence" in x:  # the guardrail: nothing is invented
                self.assertIn(x["evidence"]["line"], lines)
                self.assertEqual("".join(p[0] for p in x["evidence"]["parts"]), x["evidence"]["line"])
            else:
                self.assertEqual(x["status"], "gap")

    def test_synonyms(self):
        from jobledger import matcher
        r = matcher.match("- Experience with k8s and Postgres\n", "- Ran Kubernetes clusters and PostgreSQL databases daily\n")
        self.assertEqual(r["requirements"][0]["status"], "match")

    def test_no_resume_or_no_posting(self):
        from jobledger import matcher
        self.assertIsNone(matcher.match(self.POST, "")["score"])
        self.assertEqual(matcher.match("", self.RESUME)["requirements"], [])

    def test_resume_storage_backup_and_old_backups(self):
        t, _ = make()
        j = t.add_job({"company": "A", "title": "x", "description": self.POST})
        self.assertEqual(t.get_resume()["text"], "")
        t.set_resume(self.RESUME)
        self.assertEqual(t.match_job(j["id"])["counts"]["gap"], 1)
        snap = json.loads(json.dumps(t.backup()))
        t2, _ = make(); t2.restore(snap)
        self.assertEqual(t2.get_resume()["text"], self.RESUME.strip())
        snap.pop("resume"); t2.restore(snap)  # backups made before resumes existed still restore
        self.assertEqual(t2.get_resume()["text"], "")
        with self.assertRaises(ValidationError): t.set_resume(5)
        with self.assertRaises(ValidationError): t.set_resume("x" * 40001)
        t.set_resume("  ")
        self.assertEqual(t.get_resume()["text"], "")


class Extras(unittest.TestCase):
    def test_contacts(self):
        t, _ = make()
        j = t.add_job({"company": "A", "title": "x"})
        with self.assertRaises(ValidationError): t.add_contact(j["id"], {"name": ""})
        with self.assertRaises(ValidationError): t.add_contact(j["id"], {"name": "Dana", "email": "not-an-email"})
        with self.assertRaises(ValidationError): t.add_contact(j["id"], {"name": "Dana", "last_contacted_on": "soon"})
        got = t.add_contact(j["id"], {"name": "Dana Lee", "role": "Recruiter", "email": "dana@example.com", "last_contacted_on": "2026-10-01"})
        cid = got["contacts"][0]["id"]
        got = t.update_contact(j["id"], cid, {"last_contacted_on": "2026-10-10"})
        self.assertEqual((got["contacts"][0]["name"], got["contacts"][0]["last_contacted_on"]), ("Dana Lee", "2026-10-10"))
        other = t.add_job({"company": "B", "title": "y"})
        with self.assertRaises(NotFound): t.delete_contact(other["id"], cid)  # cannot reach another job's contact
        self.assertEqual(t.delete_contact(j["id"], cid)["contacts"], [])

    def test_contact_email_duplicate_scope_and_blank(self):
        t, _ = make()
        j = t.add_job({"company": "A", "title": "x"})
        other = t.add_job({"company": "B", "title": "y"})
        added = t.add_contact(j["id"], {"name": "Dana Ruiz", "email": "  Dana@Example.com  "})
        before = added["updated_at"]
        duplicate = t.add_contact(j["id"], {"name": "Dana", "email": "dana@example.COM"})
        self.assertEqual(duplicate["duplicate_contact"]["name"], "Dana Ruiz")
        self.assertEqual(len(duplicate["contacts"]), 1)
        self.assertEqual(duplicate["updated_at"], before)
        self.assertFalse(t.add_contact(j["id"], {"name": "No email"}).get("duplicate_contact"))
        self.assertEqual(len(t.add_contact(j["id"], {"name": "Also no email"})["contacts"]), 3)
        self.assertEqual(len(t.add_contact(other["id"], {"name": "Different job", "email": "dana@example.com"})["contacts"]), 1)

    def test_contact_email_update_refuses_a_taken_email(self):
        # Issue #483: a PATCH that would leave two rows for one person is refused with the same words
        # in both engines, and the contact is left exactly as it was; keeping its own email or
        # clearing it still goes through.
        t, _ = make()
        j = t.add_job({"company": "A", "title": "x"})
        added = t.add_contact(j["id"], {"name": "Dana Ruiz", "email": "dana@example.com"})
        cid = added["contacts"][0]["id"]
        other = t.add_contact(j["id"], {"name": "Sam", "email": "sam@example.com"})["contacts"][1]["id"]
        before = t.get_job(j["id"])
        with self.assertRaises(ValidationError) as cm:
            t.update_contact(j["id"], other, {"email": "  DANA@example.COM  "})
        self.assertEqual(str(cm.exception), "That email is already on Dana Ruiz")
        self.assertEqual(t.get_job(j["id"])["contacts"], before["contacts"])  # contact unchanged
        # keeping the contact's own email, up to case, is not a duplicate of itself
        self.assertEqual(t.update_contact(j["id"], cid, {"email": "DANA@example.com"})["contacts"][0]["email"], "DANA@example.com")
        # clearing it is never a duplicate
        self.assertEqual(t.update_contact(j["id"], other, {"email": ""})["contacts"][1]["email"], "")

    def test_prep_checklist(self):
        t, _ = make()
        j = t.add_job({"company": "A", "title": "x"})
        got = t.add_default_prep(j["id"]); n = len(got["prep"])
        self.assertGreater(n, 3)
        self.assertEqual(len(t.add_default_prep(j["id"])["prep"]), n)  # no duplicates
        t.add_prep(j["id"], "Bring references")
        iid = t.get_job(j["id"])["prep"][0]["id"]
        self.assertTrue(t.set_prep_done(j["id"], iid, True)["prep"][0]["done"])
        with self.assertRaises(ValidationError): t.set_prep_done(j["id"], iid, "yes")
        with self.assertRaises(ValidationError): t.add_prep(j["id"], " ")
        self.assertEqual(len(t.delete_prep(j["id"], iid)["prep"]), n)

    def test_import_round_trip_and_errors(self):
        t, _ = make()
        a = t.add_job({"company": "=Evil()", "title": "Analyst", "stage": 1}); t.move(a["id"], 3); t.close(a["id"], "rejected")
        t.add_job({"company": "Plain", "title": "Role"})
        text = t.export_csv()
        t2, _ = make()
        self.assertEqual(t2.import_csv(text)["imported"], 2)
        jobs = {j["company"]: j for j in t2.list_jobs(include_closed=True)}
        self.assertEqual((jobs["=Evil()"]["stage"], jobs["=Evil()"]["closed_reason"]), (3, "rejected"))  # formula guard undone on import
        self.assertEqual(t2.import_csv("Company,Title\nAcme,Engineer\n")["imported"], 1)
        for bad in ("", "name,role\nA,B\n", "company,title\n,Engineer\n", "company,title,status\nA,B,maybe\n", "company,title,url\nA,B,javascript:x\n"):
            with self.assertRaises(ValidationError): t2.import_csv(bad)
        before = len(t2.list_jobs(include_closed=True))
        with self.assertRaises(ValidationError): t2.import_csv("company,title\nGood,Row\n,Bad\n")
        self.assertEqual(len(t2.list_jobs(include_closed=True)), before)  # all or nothing

    def test_import_undoes_only_the_formula_guard(self):
        # Issue #168: export prefixes a quote only when a cell starts with = + - or @ (the formula
        # guard), so import must take off only that quote. A company named 'Tis Hiring used to lose
        # its apostrophe, and a title starting with = or - its first character, on every round trip.
        from jobledger.service import _csv_safe, _csv_unsafe
        for original in ("'Tis Hiring", "=Lead", "-Dash", "+Plus", "@At", "Tis Hiring", ""):
            self.assertEqual(_csv_unsafe(_csv_safe(original)), original, original)
        self.assertEqual(_csv_unsafe("'"), "'")  # a lone quote is a value of its own
        self.assertEqual(_csv_unsafe("' Tis"), "' Tis")  # only the guard's own quote comes off
        t, _ = make()
        t.add_job({"company": "'Tis Hiring", "title": "=Lead Analyst", "stage": 1})
        t.add_job({"company": "Plain", "title": "-Dash Role"})
        text = t.export_csv()
        self.assertIn("'Tis Hiring,'=Lead Analyst", text)  # not a formula: written as typed
        self.assertIn("Plain,'-Dash Role", text)
        t2, _ = make()
        self.assertEqual(t2.import_csv(text)["imported"], 2)
        self.assertEqual(sorted((j["company"], j["title"]) for j in t2.list_jobs(include_closed=True)),
                         [("'Tis Hiring", "=Lead Analyst"), ("Plain", "-Dash Role")])

    def test_formula_guard_covers_tab_and_carriage_return(self):
        # Issue #209: a cell that starts with a tab or a carriage return also runs as a formula in a
        # spreadsheet (OWASP's CSV injection list), the same as = + - @. Export prefixes one quote;
        # import takes off only that quote, so a real apostrophe ('Tis Hiring) stays.
        from jobledger.service import _csv_safe, _csv_unsafe
        for original in ("\tTabbed", "\rReturned", "\t", "\r", "\t=cmd", "\r=cmd"):
            self.assertEqual(_csv_safe(original), "'" + original, repr(original))
            self.assertEqual(_csv_unsafe(_csv_safe(original)), original, repr(original))
        self.assertEqual(_csv_unsafe("'Tis Hiring"), "'Tis Hiring")
        self.assertEqual(_csv_unsafe("' Tis"), "' Tis")
        t, _ = make()
        j = t.add_job({"company": "Acme", "title": "Analyst", "stage": 1})
        # The field rules trim a pasted value, so the export only meets one that starts with a
        # control when an older build wrote it; the guard still has to cover both ways round.
        t.db.conn.execute("UPDATE jobs SET company = ?, source = ? WHERE id = ?", ("\tGlobex", "\rReferral", j["id"]))
        text = t.export_csv()
        row = next(csv.DictReader(io.StringIO(text)))
        self.assertEqual(row["company"], "'\tGlobex")
        self.assertEqual(row["source"], "'\rReferral")  # a CR makes the writer quote the cell, as it must
        t2, _ = make()
        self.assertEqual(t2.import_csv(text)["imported"], 1)
        got = t2.list_jobs()[0]
        # import removes the guard's quote; the field's own trim then drops the leading control
        self.assertEqual((got["company"], got["source"]), ("Globex", "Referral"))
        t3, _ = make()
        t3.import_csv("company,title\r\n'\tTabbed Co,Analyst\r\n")
        self.assertEqual(t3.list_jobs()[0]["company"], "Tabbed Co")  # the quote goes, nothing else

    def test_import_errors_name_the_row_and_column(self):
        # Issue #139: a rejected import says which 1-based row and which column to fix, so a reader
        # with a 40-row export finds the cell instead of guessing. Nothing is imported either way.
        t, _ = make()
        t.add_job({"company": "Keep", "title": "Me", "stage": 1})
        before = t.backup()["jobs"]
        for text, want in (
            ("company,title,stage\nAcme,Analyst,Interviewed\n",
             "Row 2: Stage is not one of Saved, Applied, Screen, Interview, Offer"),
            ("company,title\nAcme,Analyst\n,Bad\n", "Row 3: Company is required"),
            ("company,title\nAcme,Analyst\n" + "x" * 121 + ",Bad\n", "Row 3: Company is too long (limit 120 characters)"),
        ):
            with self.assertRaises(ValidationError) as cm:
                t.import_csv(text)
            self.assertEqual(str(cm.exception), want)
            self.assertEqual(t.backup()["jobs"], before)  # all or nothing, after every rejected file

    def test_backup_includes_contacts_and_prep(self):
        t, _ = make()
        j = t.add_job({"company": "A", "title": "x"})
        t.add_contact(j["id"], {"name": "Dana"}); t.add_default_prep(j["id"])
        snap = json.loads(json.dumps(t.backup()))
        t2, _ = make(); t2.restore(snap)
        got = t2.get_job(j["id"])
        self.assertEqual(got["contacts"][0]["name"], "Dana")
        self.assertEqual(len(got["prep"]), len(t.get_job(j["id"])["prep"]))
        snap["contacts"][0]["job_id"] = 999
        with self.assertRaises(ValidationError): t2.restore(snap)


class FailingWrite:
    """Stands in for the connection and makes one statement fail the way a full disk or a locked file does."""
    def __init__(self, conn, statement):
        self._conn, self._statement = conn, statement

    def execute(self, sql, *args):
        if self._statement in sql:
            raise sqlite3.OperationalError("database or disk is full")
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


class WriteAtomicity(unittest.TestCase):
    """Issue #1166: a write and its event are one transaction. If the event fails, the row stays as it was."""

    def _failing(self, t, statement, call):
        real = t.db.conn
        t.db.conn = FailingWrite(real, statement)
        try:
            with self.assertRaises(sqlite3.OperationalError):
                call()
        finally:
            t.db.conn = real

    def test_a_failed_event_write_leaves_the_job_exactly_as_it_was(self):
        t, _ = make()
        jid = t.add_job({"company": "Acme", "title": "Cook", "stage": 1})["id"]
        cases = {
            "move": lambda: t.move(jid, 2),
            "close": lambda: t.close(jid, "rejected"),
            "add_note": lambda: t.add_note(jid, "Called them"),
        }
        for name, call in cases.items():
            with self.subTest(method=name):
                before = t.get_job(jid)
                self._failing(t, "INSERT INTO events", call)
                self.assertEqual(t.get_job(jid), before)
        self.assertEqual(t.get_job(jid)["stage"], 1)
        self.assertIsNone(t.get_job(jid)["closed_reason"])

    def test_a_failed_touch_leaves_the_contact_writes_as_they_were(self):
        t, _ = make()
        jid = t.add_job({"company": "Acme", "title": "Cook", "stage": 1})["id"]
        cid = t.add_contact(jid, {"name": "Dana", "email": "dana@example.com"})["contacts"][0]["id"]
        cases = {
            "add_contact": lambda: t.add_contact(jid, {"name": "Lee", "email": "lee@example.com"}),
            "update_contact": lambda: t.update_contact(jid, cid, {"name": "Dana Q"}),
        }
        for name, call in cases.items():
            with self.subTest(method=name):
                before = t.get_job(jid)
                self._failing(t, "UPDATE jobs SET updated_at", call)
                self.assertEqual(t.get_job(jid), before)

    def test_a_failed_checklist_write_leaves_the_checklist_as_it_was(self):
        t, _ = make()
        jid = t.add_job({"company": "Acme", "title": "Cook", "stage": 1})["id"]
        iid = t.add_prep(jid, "Read the posting")["prep"][0]["id"]
        before = t.get_job(jid)
        self._failing(t, "INSERT INTO prep_items", lambda: t.add_prep(jid, "Bring references"))
        self.assertEqual(t.get_job(jid), before)
        self._failing(t, "UPDATE prep_items", lambda: t.set_prep_done(jid, iid, True))
        self.assertEqual(t.get_job(jid), before)
