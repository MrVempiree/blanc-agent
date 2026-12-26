"""Blanc browser + connectors ke tests. Koi live internet nahi - sab mock/fixture."""

import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from blanc_browser import (
    BrowserAutomation,
    extract_page,
    fetch_url_text,
    parse_duckduckgo_html,
    web_search,
)
from blanc_connectors import (
    CalendarConnector,
    DocsConnector,
    DriveConnector,
    GitHubConnector,
    GmailConnector,
    XConnector,
    parse_ics,
)


class FakeGate:
    def __init__(self, allowed=True):
        self.allowed = allowed
        self.requests = []

    def request(self, description):
        self.requests.append(description)
        return self.allowed


DDG_FIXTURE = """
<html><body>
<div class="result results_links results_links_deep web-result">
  <h2 class="result__title">
    <a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fpage%3Fa%3D1&amp;rut=abc">Example &amp; Page</a>
  </h2>
  <a class="result__snippet" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fpage">Ye <b>example</b> snippet hai.</a>
</div>
<div class="result results_links results_links_deep web-result">
  <h2 class="result__title">
    <a class="result__a" href="https://second.example.org/post">Second Result</a>
  </h2>
  <a class="result__snippet">Dusra snippet yahan.</a>
</div>
</body></html>
"""

ICS_FIXTURE = (
    "BEGIN:VCALENDAR\r\n"
    "VERSION:2.0\r\n"
    "BEGIN:VEVENT\r\n"
    "UID:abc@google.com\r\n"
    "SUMMARY:Blanc reminder\\, kal ka kaam\r\n"
    "DTSTART;TZID=Asia/Kolkata:20261219T140000\r\n"
    "DTEND;TZID=Asia/Kolkata:20261219T150000\r\n"
    "LOCATION:Bareilly\\, UP\r\n"
    "DESCRIPTION:Pehli line\r\n"
    " dusri line folded hai\r\n"
    "END:VEVENT\r\n"
    "BEGIN:VEVENT\r\n"
    "SUMMARY:UTC event\r\n"
    "DTSTART:20261220T083000Z\r\n"
    "DTEND:20261220T093000Z\r\n"
    "END:VEVENT\r\n"
    "END:VCALENDAR\r\n"
)


class TestDuckDuckGo(unittest.TestCase):
    def test_parse_fixture(self):
        results = parse_duckduckgo_html(DDG_FIXTURE)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["title"], "Example & Page")
        self.assertEqual(results[0]["url"], "https://example.com/page?a=1")
        self.assertEqual(results[0]["snippet"], "Ye example snippet hai.")
        self.assertEqual(results[1]["url"], "https://second.example.org/post")
        self.assertEqual(results[1]["snippet"], "Dusra snippet yahan.")

    def test_parse_empty(self):
        self.assertEqual(parse_duckduckgo_html(""), [])
        self.assertEqual(parse_duckduckgo_html("<html>kuch nahi</html>"), [])

    def test_web_search_fake_opener(self):
        seen = {}

        def fake_opener(url):
            seen["url"] = url
            return DDG_FIXTURE

        out = web_search("blanc agent", max_results=1, opener=fake_opener)
        self.assertIn("html.duckduckgo.com", seen["url"])
        self.assertIn("blanc+agent", seen["url"])
        self.assertIn("Example & Page", out)
        self.assertIn("https://example.com/page?a=1", out)
        self.assertNotIn("Second Result", out)

    def test_web_search_failure_never_raises(self):
        def boom(url):
            raise OSError("network band hai")

        out = web_search("kuch bhi", opener=boom)
        self.assertIn("failed", out)

    def test_web_search_empty_query(self):
        self.assertIn("empty", web_search("   "))


class TestExtractPage(unittest.TestCase):
    def test_extract_strips_script_style(self):
        raw = (
            "<html><head><title> Mera Title </title>"
            "<style>body{color:red}</style></head>"
            "<body><script>alert('x')</script><h1>Heading</h1>"
            "<p>Pehla para.</p><p>Dusra &amp; para.</p></body></html>"
        )
        title, text = extract_page(raw)
        self.assertEqual(title, "Mera Title")
        self.assertIn("Heading", text)
        self.assertIn("Pehla para.", text)
        self.assertIn("Dusra & para.", text)
        self.assertNotIn("alert", text)
        self.assertNotIn("color:red", text)

    def test_fetch_url_text_fake_opener(self):
        out = fetch_url_text(
            "https://example.com",
            opener=lambda url: "<title>T</title><body><p>Namaste duniya</p></body>",
        )
        self.assertTrue(out.startswith("Title: T"))
        self.assertIn("Namaste duniya", out)

    def test_fetch_url_text_rejects_non_http(self):
        self.assertIn("http", fetch_url_text("file:///etc/passwd"))
        self.assertIn("http", fetch_url_text("javascript:alert(1)"))

    def test_fetch_url_text_failure(self):
        def boom(url):
            raise OSError("down")

        self.assertIn("Could not open", fetch_url_text("https://example.com", opener=boom))


class TestBrowserAutomationMissing(unittest.TestCase):
    def setUp(self):
        self.browser = BrowserAutomation("profile-test", gate=FakeGate(True))
        self.browser._force_unavailable = True

    def test_available_false(self):
        self.assertFalse(self.browser.available())

    def test_methods_give_install_instructions(self):
        for out in (
            self.browser.open("https://example.com"),
            self.browser.read_text(),
            self.browser.click("#btn"),
            self.browser.fill("#name", "Lavish"),
            self.browser.screenshot("shot.png"),
        ):
            self.assertIn("pip install playwright", out)
            self.assertIn("playwright install chromium", out)

    def test_submit_denied_blocks_before_browser(self):
        browser = BrowserAutomation("profile-test", gate=FakeGate(False))
        browser._force_unavailable = True
        out = browser.submit("#submit")
        self.assertIn("approval was not granted", out)

    def test_submit_approved_but_no_playwright(self):
        out = self.browser.submit("#submit")
        self.assertIn("pip install playwright", out)

    def test_close_safe(self):
        self.assertIn("closed", self.browser.close())


class FakeIMAP:
    def __init__(self):
        self.logged_in = None
        self.searched = None

    def login(self, user, password):
        self.logged_in = (user, password)
        return ("OK", [b""])

    def select(self, mailbox):
        return ("OK", [b"2"])

    def search(self, charset, criteria):
        self.searched = criteria
        return ("OK", [b"1 2"])

    def fetch(self, msg_id, spec):
        headers = (
            b"From: Dost <dost@example.com>\r\n"
            b"Subject: Namaste Lavish\r\n"
            b"Date: Fri, 18 Dec 2026 10:00:00 +0530\r\n\r\n"
        )
        return ("OK", [(b"2 (BODY[HEADER] {90}", headers), b")"])

    def logout(self):
        return ("BYE", [b""])


class FakeSMTP:
    def __init__(self):
        self.started_tls = False
        self.logged_in = None
        self.sent = []

    def ehlo(self):
        return (250, b"ok")

    def starttls(self):
        self.started_tls = True
        return (220, b"ok")

    def login(self, user, password):
        self.logged_in = (user, password)
        return (235, b"ok")

    def send_message(self, message):
        self.sent.append(message)
        return {}

    def quit(self):
        return (221, b"bye")


GMAIL_ENV = {"GMAIL_ADDRESS": "lavish@example.com", "GMAIL_APP_PASSWORD": "app-pass"}


class TestGmail(unittest.TestCase):
    def test_missing_creds_setup_string(self):
        gmail = GmailConnector({}, FakeGate(True))
        self.assertIn("GMAIL_APP_PASSWORD", gmail.search_mail("kuch"))
        self.assertIn("GMAIL_APP_PASSWORD", gmail.send_mail("a@b.com", "s", "b"))

    def test_search_with_mock(self):
        fake = FakeIMAP()
        gmail = GmailConnector(GMAIL_ENV, FakeGate(True), imap_factory=lambda: fake)
        out = gmail.search_mail("namaste", limit=5)
        self.assertEqual(fake.logged_in, ("lavish@example.com", "app-pass"))
        self.assertIn('TEXT "namaste"', fake.searched)
        self.assertIn("Namaste Lavish", out)
        self.assertIn("dost@example.com", out)

    def test_send_approved(self):
        fake = FakeSMTP()
        gate = FakeGate(True)
        gmail = GmailConnector(GMAIL_ENV, gate, smtp_factory=lambda: fake)
        out = gmail.send_mail("dost@example.com", "Hello", "Body text")
        self.assertIn("Mail sent", out)
        self.assertTrue(fake.started_tls)
        self.assertEqual(len(fake.sent), 1)
        self.assertEqual(fake.sent[0]["To"], "dost@example.com")
        self.assertEqual(len(gate.requests), 1)

    def test_send_denied_no_smtp_connection(self):
        made = []

        def factory():
            made.append(True)
            return FakeSMTP()

        gmail = GmailConnector(GMAIL_ENV, FakeGate(False), smtp_factory=factory)
        out = gmail.send_mail("dost@example.com", "Hello", "Body")
        self.assertIn("approval was not granted", out)
        self.assertEqual(made, [])


class TestGitHub(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def transport(url, method, headers, data):
            self.calls.append((url, method, headers, data))
            if url.endswith("/user"):
                return {"login": "MrVempiree", "public_repos": 45, "followers": 10,
                        "following": 5, "html_url": "https://github.com/MrVempiree"}
            if "/user/repos" in url:
                return [{"full_name": "MrVempiree/Aureluis-Ai", "language": "Python",
                         "stargazers_count": 3, "description": "AI family"}]
            if url.endswith("/pulls?state=open&per_page=20"):
                return [{"number": 26, "title": "Fix bug", "user": {"login": "MrVempiree"},
                         "html_url": "https://github.com/x/y/pull/26"}]
            if method == "POST" and url.endswith("/issues"):
                return {"number": 7, "html_url": "https://github.com/x/y/issues/7"}
            return {}

        self.transport = transport
        self.env = {"GITHUB_TOKEN": "tok123", "GITHUB_USERNAME": "MrVempiree"}

    def test_missing_token(self):
        github = GitHubConnector({}, FakeGate(True), transport=self.transport)
        self.assertIn("GITHUB_TOKEN", github.profile())

    def test_profile_repos_prs(self):
        github = GitHubConnector(self.env, FakeGate(True), transport=self.transport)
        self.assertIn("MrVempiree", github.profile())
        self.assertIn("Aureluis-Ai", github.list_repos())
        self.assertIn("#26", github.list_prs("gravion-ux/wp-cve-hunter"))
        # Token header gaya, hardcode nahi - env se aaya.
        self.assertEqual(self.calls[0][2]["Authorization"], "Bearer tok123")

    def test_create_issue_approved(self):
        github = GitHubConnector(self.env, FakeGate(True), transport=self.transport)
        out = github.create_issue("MrVempiree/Aureluis-Ai", "Bug hai", "Detail")
        self.assertIn("Issue created", out)
        post_calls = [c for c in self.calls if c[1] == "POST"]
        self.assertEqual(len(post_calls), 1)
        self.assertEqual(post_calls[0][3], {"title": "Bug hai", "body": "Detail"})

    def test_create_issue_denied(self):
        github = GitHubConnector(self.env, FakeGate(False), transport=self.transport)
        out = github.create_issue("MrVempiree/Aureluis-Ai", "Bug hai", "Detail")
        self.assertIn("approval was not granted", out)
        self.assertEqual([c for c in self.calls if c[1] == "POST"], [])


class TestCalendar(unittest.TestCase):
    def test_parse_ics_fixture(self):
        events = parse_ics(ICS_FIXTURE)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["summary"], "Blanc reminder, kal ka kaam")
        self.assertEqual(events[0]["start"], "20261219T140000")
        self.assertEqual(events[0]["end"], "20261219T150000")
        self.assertEqual(events[0]["location"], "Bareilly, UP")
        self.assertEqual(events[0]["description"], "Pehli linedusri line folded hai")
        self.assertEqual(events[1]["start"], "20261220T083000Z")

    def test_upcoming_with_fake_opener(self):
        calendar = CalendarConnector(
            {"GOOGLE_CALENDAR_ICS_URL": "https://example.com/secret.ics"},
            opener=lambda url: ICS_FIXTURE,
        )
        out = calendar.upcoming(limit=10, now=datetime(2026, 12, 18, 12, 0))
        self.assertIn("Blanc reminder", out)
        self.assertIn("UTC event", out)

    def test_missing_url_setup(self):
        calendar = CalendarConnector({})
        self.assertIn("GOOGLE_CALENDAR_ICS_URL", calendar.upcoming())
        self.assertIn("OAuth", calendar.status() + CalendarConnector(
            {"GOOGLE_CALENDAR_ICS_URL": "https://x/y.ics"}).status())

    def test_create_ics_file_roundtrip(self):
        calendar = CalendarConnector({})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "event.ics"
            out = calendar.create_ics_file(
                path, "Test, event", "2026-12-19 14:00", "2026-12-19 15:00", "Detail yahan"
            )
            self.assertIn("created", out)
            events = parse_ics(path.read_text(encoding="utf-8"))
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["summary"], "Test, event")
            self.assertEqual(events[0]["start"], "20261219T140000")
            self.assertEqual(events[0]["description"], "Detail yahan")


X_ENV = {
    "X_API_KEY": "key123",
    "X_API_SECRET": "secret123",
    "X_ACCESS_TOKEN": "token123",
    "X_ACCESS_SECRET": "tokensecret123",
}


class TestX(unittest.TestCase):
    def test_missing_keys(self):
        x = XConnector({}, FakeGate(True))
        self.assertIn("X_API_KEY", x.post("hello"))

    def test_oauth_header_shape(self):
        x = XConnector(X_ENV, FakeGate(True))
        header = x.oauth1_header(
            "POST", "https://api.twitter.com/2/tweets", {},
            nonce="abc123", timestamp=1700000000,
        )
        self.assertTrue(header.startswith("OAuth "))
        for piece in (
            'oauth_consumer_key="key123"',
            'oauth_nonce="abc123"',
            'oauth_signature_method="HMAC-SHA1"',
            'oauth_timestamp="1700000000"',
            'oauth_token="token123"',
            'oauth_version="1.0"',
            "oauth_signature=",
        ):
            self.assertIn(piece, header)
        # Same input par signature hamesha same (deterministic signing).
        again = x.oauth1_header(
            "POST", "https://api.twitter.com/2/tweets", {},
            nonce="abc123", timestamp=1700000000,
        )
        self.assertEqual(header, again)

    def test_post_approved_fake_transport(self):
        calls = []

        def transport(url, method, headers, data):
            calls.append((url, method, headers, data))
            return {"data": {"id": "12345", "text": data["text"]}}

        x = XConnector(X_ENV, FakeGate(True), transport=transport)
        out = x.post("Blanc se pehla post")
        self.assertIn("Posted successfully", out)
        self.assertIn("12345", out)
        self.assertEqual(calls[0][0], "https://api.twitter.com/2/tweets")
        self.assertEqual(calls[0][1], "POST")
        self.assertEqual(calls[0][3], {"text": "Blanc se pehla post"})
        self.assertTrue(calls[0][2]["Authorization"].startswith("OAuth "))

    def test_post_denied_no_transport_call(self):
        calls = []
        x = XConnector(
            X_ENV, FakeGate(False),
            transport=lambda *args: calls.append(args) or {},
        )
        out = x.post("ye nahi jana chahiye")
        self.assertIn("approval was not granted", out)
        self.assertEqual(calls, [])


class TestDriveDocs(unittest.TestCase):
    def test_drive_status_without_token_honest(self):
        drive = DriveConnector({})
        self.assertIn("OAuth", drive.status())
        self.assertIn("OAuth", drive.list_files())

    def test_docs_without_token(self):
        docs = DocsConnector({})
        self.assertIn("OAuth", docs.status())
        self.assertIn("OAuth", docs.read_doc("abc123"))

    def test_drive_list_with_token_fake_transport(self):
        def transport(url, method, headers, data):
            self.assertIn("drive/v3/files", url)
            self.assertEqual(headers["Authorization"], "Bearer tok")
            return {"files": [{"id": "f1", "name": "notes.txt",
                               "mimeType": "text/plain", "modifiedTime": "2026-12-18"}]}

        drive = DriveConnector({"GOOGLE_OAUTH_TOKEN": "tok"}, transport=transport)
        out = drive.list_files()
        self.assertIn("notes.txt", out)
        self.assertIn("f1", out)

    def test_docs_read_with_token_fake_transport(self):
        def transport(url, method, headers, data):
            return {
                "title": "Mera Doc",
                "body": {"content": [
                    {"paragraph": {"elements": [{"textRun": {"content": "Namaste\n"}}]}},
                    {"paragraph": {"elements": [{"textRun": {"content": "Duniya"}}]}},
                ]},
            }

        docs = DocsConnector({"GOOGLE_OAUTH_TOKEN": "tok"}, transport=transport)
        out = docs.read_doc("doc123")
        self.assertIn("Mera Doc", out)
        self.assertIn("Namaste", out)
        self.assertIn("Duniya", out)


if __name__ == "__main__":
    unittest.main()
