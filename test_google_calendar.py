"""Blanc Google OAuth + calendar fixes ke tests. Koi live internet nahi - sab mock."""

import json
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import blanc_google
from blanc_connectors import CalendarConnector, parse_ics
from blanc_google import (
    GoogleCalendarAPI,
    GoogleDocsAPI,
    GoogleDriveAPI,
    TokenStore,
    build_auth_url,
    exchange_code,
    extract_code_from_input,
    google_setup_message,
    parse_callback_path,
    refresh_access_token,
    run_oauth_flow,
)

ENV = {"GOOGLE_CLIENT_ID": "cid123.apps.googleusercontent.com",
       "GOOGLE_CLIENT_SECRET": "secret123"}


class FakeGate:
    def __init__(self, allowed=True):
        self.allowed = allowed
        self.requests = []

    def request(self, description):
        self.requests.append(description)
        return self.allowed


def make_store(tmp, expired=False):
    store = TokenStore(Path(tmp) / "google_token.json")
    store.save({
        "access_token": "access-old",
        "refresh_token": "refresh-1",
        "expiry": time.time() - 10 if expired else time.time() + 3600,
    })
    return store


class TestAuthUrl(unittest.TestCase):
    def test_params(self):
        url = build_auth_url("cid123", "http://127.0.0.1:9999/")
        self.assertTrue(url.startswith("https://accounts.google.com/o/oauth2/v2/auth?"))
        params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.assertEqual(params["client_id"], ["cid123"])
        self.assertEqual(params["redirect_uri"], ["http://127.0.0.1:9999/"])
        self.assertEqual(params["response_type"], ["code"])
        self.assertEqual(params["access_type"], ["offline"])
        self.assertEqual(params["prompt"], ["consent"])
        scopes = params["scope"][0].split(" ")
        self.assertIn("https://www.googleapis.com/auth/calendar.events", scopes)
        self.assertIn("https://www.googleapis.com/auth/drive.readonly", scopes)
        self.assertIn("https://www.googleapis.com/auth/documents.readonly", scopes)

    def test_setup_message_missing_env(self):
        message = google_setup_message({})
        self.assertIn("GOOGLE_CLIENT_ID", message)
        self.assertIn("GOOGLE_CLIENT_SECRET", message)
        self.assertEqual(google_setup_message(ENV), "")


class TestTokenExchange(unittest.TestCase):
    def test_exchange_code_fake_transport(self):
        calls = []

        def transport(url, method, headers, data):
            calls.append((url, method, headers, data))
            return {"access_token": "a1", "refresh_token": "r1", "expires_in": 3600}

        token = exchange_code("code42", ENV, transport=transport,
                              redirect_uri="http://127.0.0.1:9999/")
        self.assertEqual(token["access_token"], "a1")
        url, method, headers, data = calls[0]
        self.assertEqual(url, "https://oauth2.googleapis.com/token")
        self.assertEqual(method, "POST")
        self.assertIn("application/x-www-form-urlencoded", headers["Content-Type"])
        self.assertEqual(data["code"], "code42")
        self.assertEqual(data["grant_type"], "authorization_code")
        self.assertEqual(data["client_id"], ENV["GOOGLE_CLIENT_ID"])
        self.assertEqual(data["client_secret"], ENV["GOOGLE_CLIENT_SECRET"])
        self.assertEqual(data["redirect_uri"], "http://127.0.0.1:9999/")

    def test_refresh_fake_transport(self):
        calls = []

        def transport(url, method, headers, data):
            calls.append((url, method, headers, data))
            return {"access_token": "a2", "expires_in": 3600}

        token = refresh_access_token("refresh-1", ENV, transport=transport)
        self.assertEqual(token["access_token"], "a2")
        self.assertEqual(calls[0][3]["grant_type"], "refresh_token")
        self.assertEqual(calls[0][3]["refresh_token"], "refresh-1")

    def test_missing_env_no_transport_call(self):
        calls = []
        token = exchange_code("code42", {}, transport=lambda *a: calls.append(a) or {})
        self.assertIn("GOOGLE_CLIENT_ID", token["error"])
        self.assertEqual(calls, [])

    def test_transport_failure_never_raises(self):
        def boom(*args):
            raise OSError("network band")

        token = exchange_code("code42", ENV, transport=boom)
        self.assertIn("error", token)


class TestTokenStore(unittest.TestCase):
    def test_save_load_roundtrip_and_expiry(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TokenStore(Path(tmp) / "google_token.json")
            saved = store.save(
                {"access_token": "a1", "refresh_token": "r1", "expires_in": 3600},
                now=1000.0,
            )
            self.assertEqual(saved["expiry"], 4600.0)
            loaded = store.load()
            self.assertEqual(loaded["access_token"], "a1")
            self.assertEqual(loaded["refresh_token"], "r1")
            self.assertNotIn("expires_in", loaded)

    def test_load_missing_or_broken(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TokenStore(Path(tmp) / "google_token.json")
            self.assertIsNone(store.load())
            store.path.write_text("ye json nahi hai", encoding="utf-8")
            self.assertIsNone(store.load())

    def test_valid_token_no_refresh_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp)
            calls = []
            token = store.get_valid_access_token(
                ENV, transport=lambda *a: calls.append(a) or {})
            self.assertEqual(token, "access-old")
            self.assertEqual(calls, [])

    def test_expired_token_auto_refresh_and_resave(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, expired=True)
            calls = []

            def transport(url, method, headers, data):
                calls.append(data)
                return {"access_token": "access-new", "expires_in": 3600}

            token = store.get_valid_access_token(ENV, transport=transport)
            self.assertEqual(token, "access-new")
            self.assertEqual(calls[0]["grant_type"], "refresh_token")
            on_disk = json.loads(store.path.read_text(encoding="utf-8"))
            self.assertEqual(on_disk["access_token"], "access-new")
            # Google refresh jawab me refresh_token nahi deta - purana bacha rehna chahiye.
            self.assertEqual(on_disk["refresh_token"], "refresh-1")
            self.assertGreater(on_disk["expiry"], time.time())


class TestOauthFlowHelpers(unittest.TestCase):
    def test_extract_code(self):
        self.assertEqual(extract_code_from_input("abc123"), "abc123")
        self.assertEqual(
            extract_code_from_input("http://127.0.0.1:9999/?code=xyz789&scope=email"),
            "xyz789",
        )
        self.assertIsNone(extract_code_from_input(""))
        self.assertIsNone(extract_code_from_input("http://127.0.0.1/?error=access_denied"))

    def test_parse_callback_path(self):
        self.assertEqual(parse_callback_path("/?code=abc&scope=x"), ("abc", None))
        self.assertEqual(parse_callback_path("/?error=access_denied"),
                         (None, "access_denied"))

    def test_flow_manual_paste_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            token_path = Path(tmp) / "google_token.json"
            printed = []

            def transport(url, method, headers, data):
                self.assertEqual(data["code"], "pasted-code")
                self.assertTrue(data["redirect_uri"].startswith("http://127.0.0.1:"))
                return {"access_token": "a1", "refresh_token": "r1", "expires_in": 3600}

            out = run_oauth_flow(
                ENV, token_path, open_browser=False,
                input_fn=lambda prompt: "http://127.0.0.1:1234/?code=pasted-code",
                transport=transport, print_fn=printed.append,
            )
            self.assertIn("login successful", out)
            self.assertEqual(TokenStore(token_path).load()["access_token"], "a1")
            self.assertTrue(any("accounts.google.com" in line for line in printed))

    def test_flow_localhost_redirect_capture(self):
        with tempfile.TemporaryDirectory() as tmp:
            token_path = Path(tmp) / "google_token.json"

            def fake_open(auth_url):
                params = urllib.parse.parse_qs(urllib.parse.urlparse(auth_url).query)
                redirect = params["redirect_uri"][0]

                def hit():
                    time.sleep(0.1)
                    urllib.request.urlopen(redirect + "?code=browser-code", timeout=5).read()

                threading.Thread(target=hit, daemon=True).start()
                return True

            def transport(url, method, headers, data):
                self.assertEqual(data["code"], "browser-code")
                return {"access_token": "a9", "refresh_token": "r9", "expires_in": 3600}

            with mock.patch.object(blanc_google.webbrowser, "open", fake_open):
                out = run_oauth_flow(
                    ENV, token_path, open_browser=True,
                    input_fn=lambda prompt: self.fail("manual paste nahi mangna chahiye tha"),
                    transport=transport, print_fn=lambda *a: None, timeout=10,
                )
            self.assertIn("login successful", out)
            self.assertEqual(TokenStore(token_path).load()["refresh_token"], "r9")

    def test_flow_missing_env_setup_message(self):
        out = run_oauth_flow({}, "google_token.json", open_browser=False,
                             input_fn=lambda prompt: self.fail("input nahi mangna chahiye"))
        self.assertIn("GOOGLE_CLIENT_ID", out)


class TestGoogleCalendarAPI(unittest.TestCase):
    def test_not_configured_setup_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = GoogleCalendarAPI({}, FakeGate(True), Path(tmp) / "google_token.json")
            self.assertIn("GOOGLE_CLIENT_ID", api.list_upcoming())
            self.assertIn("GOOGLE_CLIENT_ID",
                          api.create_event("X", "2026-12-20T10:00:00+05:30",
                                           "2026-12-20T11:00:00+05:30"))

    def test_configured_but_no_login(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = GoogleCalendarAPI(ENV, FakeGate(True), Path(tmp) / "google_token.json")
            self.assertIn("google_login", api.list_upcoming())

    def test_create_denied_no_api_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(tmp, expired=True)  # refresh bhi nahi hona chahiye
            calls = []
            api = GoogleCalendarAPI(
                ENV, FakeGate(False), store,
                transport=lambda *a: calls.append(a) or {})
            out = api.create_event("Meeting", "2026-12-20T14:00:00+05:30",
                                   "2026-12-20T15:00:00+05:30", "Detail")
            self.assertIn("approval was not granted", out)
            self.assertEqual(calls, [])

    def test_create_no_gate_no_api_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            api = GoogleCalendarAPI(
                ENV, None, make_store(tmp),
                transport=lambda *a: calls.append(a) or {})
            out = api.create_event("Meeting", "2026-12-20T14:00:00+05:30",
                                   "2026-12-20T15:00:00+05:30")
            self.assertIn("approval was not granted", out)
            self.assertEqual(calls, [])

    def test_create_approved_correct_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []

            def transport(url, method, headers, data):
                calls.append((url, method, headers, data))
                return {"id": "ev1", "htmlLink": "https://calendar.google.com/ev1"}

            gate = FakeGate(True)
            api = GoogleCalendarAPI(ENV, gate, make_store(tmp), transport=transport)
            out = api.create_event("Meeting", "2026-12-20T14:00:00+05:30",
                                   "2026-12-20T15:00:00+05:30", "Detail yahan")
            self.assertIn("Event created", out)
            self.assertEqual(len(gate.requests), 1)
            url, method, headers, data = calls[0]
            self.assertEqual(
                url, "https://www.googleapis.com/calendar/v3/calendars/primary/events")
            self.assertEqual(method, "POST")
            self.assertEqual(headers["Authorization"], "Bearer access-old")
            self.assertEqual(data, {
                "summary": "Meeting",
                "start": {"dateTime": "2026-12-20T14:00:00+05:30"},
                "end": {"dateTime": "2026-12-20T15:00:00+05:30"},
                "description": "Detail yahan",
            })

    def test_list_upcoming_fake_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []

            def transport(url, method, headers, data):
                calls.append(url)
                return {"items": [
                    {"summary": "Pehla", "start": {"dateTime": "2026-12-20T14:00:00+05:30"}},
                    {"summary": "All day", "start": {"date": "2026-12-21"}},
                ]}

            api = GoogleCalendarAPI(ENV, FakeGate(True), make_store(tmp),
                                    transport=transport)
            out = api.list_upcoming(
                limit=5, now=datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc))
            self.assertIn("Pehla", out)
            self.assertIn("All day", out)
            self.assertIn("timeMin=2026-12-19T00%3A00%3A00Z", calls[0])
            self.assertIn("singleEvents=true", calls[0])
            self.assertIn("maxResults=5", calls[0])


class TestGoogleDriveDocsAPI(unittest.TestCase):
    def test_drive_list_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            def transport(url, method, headers, data):
                self.assertEqual(headers["Authorization"], "Bearer access-old")
                if "/export" in url:
                    return "Doc ka text yahan hai."
                return {"files": [{"id": "f1", "name": "notes",
                                   "mimeType": "application/vnd.google-apps.document"}]}

            drive = GoogleDriveAPI(ENV, make_store(tmp), transport=transport)
            self.assertIn("notes", drive.list_files())
            self.assertEqual(drive.export_text("f1"), "Doc ka text yahan hai.")

    def test_docs_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            def transport(url, method, headers, data):
                self.assertIn("docs.googleapis.com/v1/documents/doc1", url)
                return {"title": "Mera Doc", "body": {"content": [
                    {"paragraph": {"elements": [{"textRun": {"content": "Namaste\n"}}]}},
                ]}}

            docs = GoogleDocsAPI(ENV, make_store(tmp), transport=transport)
            out = docs.read_doc("doc1")
            self.assertIn("Mera Doc", out)
            self.assertIn("Namaste", out)

    def test_missing_login_honest_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            drive = GoogleDriveAPI(ENV, Path(tmp) / "google_token.json")
            self.assertIn("google_login", drive.list_files())
            docs = GoogleDocsAPI({}, Path(tmp) / "google_token.json")
            self.assertIn("GOOGLE_CLIENT_ID", docs.read_doc("doc1"))


# ---------------------------------------------------------------- ICS calendar
NOW = datetime(2026, 12, 19, 7, 0, tzinfo=timezone.utc)


def ics_calendar(*events):
    return "BEGIN:VCALENDAR\r\n" + "".join(events) + "END:VCALENDAR\r\n"


def ics_event(summary, start, end=None, extra=""):
    lines = ["BEGIN:VEVENT", f"SUMMARY:{summary}", f"DTSTART:{start}"]
    if end:
        lines.append(f"DTEND:{end}")
    if extra:
        lines.append(extra)
    lines.append("END:VEVENT")
    return "\r\n".join(lines) + "\r\n"


def upcoming_out(text, limit=50, now=NOW):
    calendar = CalendarConnector(
        {"GOOGLE_CALENDAR_ICS_URL": "https://example.com/secret.ics"},
        opener=lambda url: text,
    )
    return calendar.upcoming(limit=limit, now=now)


class TestCalendarUpcoming(unittest.TestCase):
    def test_parse_ics_captures_rrule_and_exdate(self):
        text = ics_calendar(ics_event(
            "Roz wala", "20261220T090000Z", "20261220T100000Z",
            "RRULE:FREQ=DAILY;COUNT=3\r\nEXDATE:20261221T090000Z"))
        events = parse_ics(text)
        self.assertEqual(events[0]["rrule"], "FREQ=DAILY;COUNT=3")
        self.assertEqual(events[0]["exdates"], ["20261221T090000Z"])

    def test_past_filtered_and_sorted_ascending(self):
        text = ics_calendar(
            ics_event("Door wala", "20261225T090000Z", "20261225T100000Z"),
            ics_event("Purana", "20261218T090000Z", "20261218T100000Z"),
            ics_event("Paas wala", "20261220T090000Z", "20261220T100000Z"),
        )
        out = upcoming_out(text)
        self.assertNotIn("Purana", out)
        self.assertLess(out.index("Paas wala"), out.index("Door wala"))

    def test_ongoing_and_all_day_today_kept(self):
        text = ics_calendar(
            ics_event("Chal raha", "20261219T060000Z", "20261219T080000Z"),
            ics_event("Aaj all-day", "20261219", "20261220"),
            ics_event("Kal all-day gaya", "20261218", "20261219"),
        )
        out = upcoming_out(text)
        self.assertIn("Chal raha", out)
        self.assertIn("Aaj all-day", out)
        self.assertNotIn("Kal all-day gaya", out)

    def test_all_past_message(self):
        text = ics_calendar(
            ics_event("Purana", "20261201T090000Z", "20261201T100000Z"))
        self.assertIn("no upcoming events", upcoming_out(text))

    def test_rrule_daily_count(self):
        text = ics_calendar(ics_event(
            "Roz", "20261220T090000Z", "20261220T100000Z", "RRULE:FREQ=DAILY;COUNT=3"))
        out = upcoming_out(text)
        self.assertEqual(out.count("Roz"), 3)
        for day in ("20261220T090000Z", "20261221T090000Z", "20261222T090000Z"):
            self.assertIn(day, out)
        self.assertNotIn("20261223", out)

    def test_rrule_daily_past_instances_filtered_count_still_total(self):
        # COUNT=5 matlab kul 5, jinme 2 purane hain - sirf 3 dikhne chahiye.
        text = ics_calendar(ics_event(
            "Roz", "20261217T090000Z", "20261217T100000Z", "RRULE:FREQ=DAILY;COUNT=5"))
        out = upcoming_out(text)
        self.assertEqual(out.count("Roz"), 3)
        self.assertIn("20261221T090000Z", out)

    def test_rrule_weekly_interval_until(self):
        text = ics_calendar(ics_event(
            "Hafta", "20261221T090000Z", "20261221T100000Z",
            "RRULE:FREQ=WEEKLY;INTERVAL=2;UNTIL=20270120T000000Z"))
        out = upcoming_out(text)
        self.assertEqual(out.count("Hafta"), 3)  # 21 Dec, 4 Jan, 18 Jan
        self.assertIn("20270118T090000Z", out)
        self.assertNotIn("20270201", out)

    def test_rrule_monthly_count(self):
        text = ics_calendar(ics_event(
            "Mahina", "20261225T090000Z", "20261225T100000Z",
            "RRULE:FREQ=MONTHLY;COUNT=3"))
        out = upcoming_out(text)
        self.assertEqual(out.count("Mahina"), 3)
        for day in ("20261225", "20270125", "20270225"):
            self.assertIn(day, out)

    def test_rrule_monthly_31st_skips_short_month(self):
        text = ics_calendar(ics_event(
            "Ikattis", "20261231T090000Z", "20261231T100000Z",
            "RRULE:FREQ=MONTHLY;COUNT=3"))
        out = upcoming_out(text)
        # Jan 31, Feb me 31 nahi (skip, ginti me nahi), Mar 31 - horizon 90 din
        # (19 Mar tak) ke andar sirf Dec 31 aur Jan 31 aayenge.
        self.assertIn("20261231", out)
        self.assertIn("20270131", out)
        self.assertNotIn("20270228", out)

    def test_rrule_until_date_only_inclusive(self):
        text = ics_calendar(ics_event(
            "Roz", "20261220T090000Z", "20261220T100000Z",
            "RRULE:FREQ=DAILY;UNTIL=20261222"))
        out = upcoming_out(text)
        self.assertEqual(out.count("Roz"), 3)  # 20, 21, 22 Dec

    def test_rrule_exdate_removes_instance(self):
        text = ics_calendar(ics_event(
            "Roz", "20261220T090000Z", "20261220T100000Z",
            "RRULE:FREQ=DAILY;COUNT=3\r\nEXDATE:20261221T090000Z"))
        out = upcoming_out(text)
        self.assertEqual(out.count("Roz"), 2)
        self.assertNotIn("20261221T090000Z", out)

    def test_rrule_no_end_stops_at_horizon_and_limit(self):
        text = ics_calendar(ics_event(
            "Roz hamesha", "20261220T090000Z", "20261220T100000Z", "RRULE:FREQ=DAILY"))
        out = upcoming_out(text, limit=5)
        self.assertEqual(out.count("Roz hamesha"), 5)
        full = upcoming_out(text, limit=500)
        # 90 din ke horizon ke andar ~89 instances, usse zyada nahi.
        self.assertLessEqual(full.count("Roz hamesha"), 91)
        self.assertGreater(full.count("Roz hamesha"), 80)

    def test_recurring_and_single_mixed_sorted(self):
        text = ics_calendar(
            ics_event("Ek baar", "20261221T120000Z", "20261221T130000Z"),
            ics_event("Roz", "20261220T090000Z", "20261220T100000Z",
                      "RRULE:FREQ=DAILY;COUNT=3"),
        )
        out = upcoming_out(text)
        # Order: 20 Roz, 21 09:00 Roz, 21 12:00 Ek baar, 22 Roz
        self.assertLess(out.index("20261221T090000Z"), out.index("Ek baar"))
        self.assertLess(out.index("Ek baar"), out.index("20261222T090000Z"))


if __name__ == "__main__":
    unittest.main()
