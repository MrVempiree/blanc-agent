"""blanc_connectors_extra ke tests - mocked transport, koi asal network nahi.

Chalao: python -m unittest test_connectors_extra -v
"""

import base64
import json
import unittest
from unittest import mock

import blanc_connectors_extra as extra
from blanc_connectors_extra import TOOL_SPECS, execute_connector_tool

VALID_CONNECTOR_IDS = {
    "generic", "outlook_imap", "google_sheets", "dropbox", "gitlab",
    "bitbucket", "jira", "linear", "discord", "slack", "reddit", "youtube",
    "spotify", "notion", "trello", "todoist", "airtable", "supabase",
    "hackerone", "bugcrowd", "patchstack", "wordfence", "webhook", "rss",
    "weather", "crypto_price",
}

EXPECTED_TOOLS = {
    "connector_list", "connector_status", "connector_call",
    "outlook_mail_search", "outlook_mail_send", "sheets_read", "sheets_append",
    "dropbox_list", "dropbox_upload_text", "gitlab_projects",
    "gitlab_create_issue", "bitbucket_repos", "jira_search",
    "jira_create_issue", "linear_issues", "linear_create_issue",
    "discord_send_webhook", "discord_channel_messages", "slack_send_webhook",
    "slack_channels", "reddit_search", "reddit_post", "youtube_search",
    "youtube_channel", "spotify_search", "notion_search", "notion_create_page",
    "trello_boards", "trello_create_card", "todoist_tasks", "todoist_add_task",
    "airtable_list_records", "airtable_create_record", "supabase_select",
    "supabase_insert", "hackerone_programs", "hackerone_reports",
    "bugcrowd_status", "patchstack_guide", "wordfence_guide", "webhook_send",
    "rss_read", "weather_now", "crypto_price",
}

WRITE_TOOLS = {
    "connector_call", "outlook_mail_send", "sheets_append",
    "dropbox_upload_text", "gitlab_create_issue", "jira_create_issue",
    "linear_create_issue", "discord_send_webhook", "slack_send_webhook",
    "reddit_post", "notion_create_page", "trello_create_card",
    "todoist_add_task", "airtable_create_record", "supabase_insert",
    "webhook_send",
}


class FakeTransport:
    """transport(method, url, headers, body_bytes) -> (status, text), calls yaad rakhta hai."""

    def __init__(self, responses=None, default=(200, "{}")):
        self.calls = []
        self.responses = list(responses or [])
        self.default = default

    def __call__(self, method, url, headers, body_bytes):
        self.calls.append({
            "method": method, "url": url, "headers": dict(headers or {}),
            "body": body_bytes,
        })
        if self.responses:
            return self.responses.pop(0)
        return self.default

    def body_json(self, index=0):
        return json.loads(self.calls[index]["body"].decode("utf-8"))


def approve_yes(action):
    return True


class SpecIntegrityTests(unittest.TestCase):
    def test_specs_unique_and_complete(self):
        names = [s["name"] for s in TOOL_SPECS]
        self.assertEqual(len(names), len(set(names)), "tool naam duplicate hai")
        self.assertEqual(set(names), EXPECTED_TOOLS)
        self.assertEqual(len(TOOL_SPECS), 44)

    def test_spec_shape_and_connector_ids(self):
        for spec in TOOL_SPECS:
            self.assertEqual(
                set(spec), {"name", "connector_id", "description", "parameters", "write"},
                spec["name"])
            self.assertIn(spec["connector_id"], VALID_CONNECTOR_IDS, spec["name"])
            self.assertTrue(spec["description"].strip(), spec["name"])
            self.assertIsInstance(spec["write"], bool, spec["name"])
            params = spec["parameters"]
            self.assertEqual(params["type"], "object", spec["name"])
            self.assertIsInstance(params["properties"], dict, spec["name"])
            for required in params["required"]:
                self.assertIn(required, params["properties"], spec["name"])

    def test_write_flags(self):
        actual = {s["name"] for s in TOOL_SPECS if s["write"]}
        self.assertEqual(actual, WRITE_TOOLS)

    def test_no_duplicate_of_existing_connectors(self):
        names = {s["name"] for s in TOOL_SPECS}
        for old in ("gmail_search", "github_repos", "calendar_events",
                    "drive_list", "docs_read", "x_post", "telegram_send",
                    "whatsapp_send"):
            self.assertNotIn(old, names)

    def test_safety_notes_in_descriptions(self):
        by_name = {s["name"]: s for s in TOOL_SPECS}
        self.assertIn("service_role", by_name["supabase_select"]["description"])
        self.assertIn("paper", by_name["crypto_price"]["description"].lower())
        self.assertIn("Bareilly", by_name["weather_now"]["description"])
        self.assertIn("POST", by_name["dropbox_list"]["description"])
        self.assertFalse(by_name["dropbox_list"]["write"])


class MissingConfigTests(unittest.TestCase):
    def test_missing_config_message_no_transport(self):
        transport = FakeTransport()
        out = execute_connector_tool("gitlab_projects", {}, {}, transport=transport)
        self.assertIn("Connect GitLab from the Connectors page first", out)
        self.assertIn("GITLAB_TOKEN", out)
        self.assertEqual(transport.calls, [])

    def test_missing_config_names_display(self):
        cases = [
            ("notion_search", "Notion"),
            ("jira_search", "Jira"),
            ("supabase_select", "Supabase"),
            ("hackerone_programs", "HackerOne"),
            ("outlook_mail_search", "Outlook"),
        ]
        for tool, display in cases:
            transport = FakeTransport()
            out = execute_connector_tool(
                tool, {"jql": "x", "table": "t"}, {}, transport=transport)
            self.assertIn(f"Connect {display} from the Connectors page first", out, tool)
            self.assertEqual(transport.calls, [], tool)

    def test_reddit_post_missing_credentials_honest(self):
        transport = FakeTransport()
        env = {"REDDIT_CLIENT_ID": "cid", "REDDIT_CLIENT_SECRET": "csecret123"}
        out = execute_connector_tool(
            "reddit_post", {"subreddit": "test", "title": "hi"}, env,
            approve=approve_yes, transport=transport)
        self.assertIn("Connect Reddit from the Connectors page first", out)
        self.assertIn("REDDIT_USERNAME", out)
        self.assertEqual(transport.calls, [])

    def test_unknown_tool_no_crash(self):
        out = execute_connector_tool("nope_tool", {}, {}, transport=FakeTransport())
        self.assertIn("Unknown tool", out)

    def test_missing_required_arg_no_transport_no_approval(self):
        transport = FakeTransport()
        approvals = []
        out = execute_connector_tool(
            "gitlab_create_issue", {"project_id": "1"},
            {"GITLAB_TOKEN": "tok12345"},
            approve=lambda a: approvals.append(a) or True, transport=transport)
        self.assertIn("title", out)
        self.assertEqual(transport.calls, [])
        self.assertEqual(approvals, [])


class AuthHeaderTests(unittest.TestCase):
    def test_gitlab_private_token_header(self):
        transport = FakeTransport(default=(200, "[]"))
        execute_connector_tool("gitlab_projects", {},
                               {"GITLAB_TOKEN": "glpat-SECRET1"}, transport=transport)
        call = transport.calls[0]
        self.assertEqual(call["headers"]["PRIVATE-TOKEN"], "glpat-SECRET1")
        self.assertIn("https://gitlab.com/api/v4/projects", call["url"])

    def test_notion_bearer_and_version(self):
        transport = FakeTransport()
        execute_connector_tool("notion_search", {"query": "x"},
                               {"NOTION_TOKEN": "ntn_SECRET2"}, transport=transport)
        call = transport.calls[0]
        self.assertEqual(call["headers"]["Authorization"], "Bearer ntn_SECRET2")
        self.assertEqual(call["headers"]["Notion-Version"], "2022-06-28")
        self.assertEqual(call["url"], "https://api.notion.com/v1/search")

    def test_jira_basic_auth(self):
        transport = FakeTransport()
        env = {"JIRA_BASE_URL": "https://example.atlassian.net/",
               "JIRA_EMAIL": "a@b.com", "JIRA_API_TOKEN": "jiraSECRET3"}
        execute_connector_tool("jira_search", {"jql": "project = ABC"}, env,
                               transport=transport)
        expected = "Basic " + base64.b64encode(b"a@b.com:jiraSECRET3").decode()
        call = transport.calls[0]
        self.assertEqual(call["headers"]["Authorization"], expected)
        self.assertEqual(call["url"],
                         "https://example.atlassian.net/rest/api/3/search/jql")
        self.assertEqual(transport.body_json()["jql"], "project = ABC")

    def test_hackerone_basic_auth(self):
        transport = FakeTransport()
        env = {"HACKERONE_USERNAME": "researcher", "HACKERONE_TOKEN": "h1SECRET4"}
        execute_connector_tool("hackerone_programs", {}, env, transport=transport)
        expected = "Basic " + base64.b64encode(b"researcher:h1SECRET4").decode()
        call = transport.calls[0]
        self.assertEqual(call["headers"]["Authorization"], expected)
        self.assertIn("api.hackerone.com/v1/hackers/programs", call["url"])

    def test_supabase_apikey_and_bearer(self):
        transport = FakeTransport(default=(200, "[]"))
        env = {"SUPABASE_URL": "https://xyz.supabase.co", "SUPABASE_KEY": "sbSECRET5"}
        execute_connector_tool("supabase_select", {"table": "users"}, env,
                               transport=transport)
        call = transport.calls[0]
        self.assertEqual(call["headers"]["apikey"], "sbSECRET5")
        self.assertEqual(call["headers"]["Authorization"], "Bearer sbSECRET5")
        self.assertIn("/rest/v1/users", call["url"])

    def test_linear_key_without_bearer(self):
        transport = FakeTransport()
        execute_connector_tool("linear_issues", {},
                               {"LINEAR_API_KEY": "lin_api_SECRET6"},
                               transport=transport)
        self.assertEqual(transport.calls[0]["headers"]["Authorization"],
                         "lin_api_SECRET6")

    def test_discord_bot_and_slack_bearer(self):
        transport = FakeTransport()
        execute_connector_tool("discord_channel_messages", {"channel_id": "123"},
                               {"DISCORD_BOT_TOKEN": "botSECRET7"},
                               transport=transport)
        self.assertEqual(transport.calls[0]["headers"]["Authorization"],
                         "Bot botSECRET7")
        transport2 = FakeTransport()
        execute_connector_tool("slack_channels", {},
                               {"SLACK_BOT_TOKEN": "xoxb-SECRET8"},
                               transport=transport2)
        self.assertEqual(transport2.calls[0]["headers"]["Authorization"],
                         "Bearer xoxb-SECRET8")

    def test_sheets_token_vs_api_key(self):
        transport = FakeTransport()
        execute_connector_tool("sheets_read", {"spreadsheet_id": "abc"},
                               {"GOOGLE_SHEETS_TOKEN": "ya29.SECRET9"},
                               transport=transport)
        self.assertEqual(transport.calls[0]["headers"]["Authorization"],
                         "Bearer ya29.SECRET9")
        transport2 = FakeTransport()
        execute_connector_tool("sheets_read", {"spreadsheet_id": "abc"},
                               {"GOOGLE_SHEETS_API_KEY": "AIzaSECRET10"},
                               transport=transport2)
        self.assertIn("key=AIzaSECRET10", transport2.calls[0]["url"])
        self.assertNotIn("Authorization", transport2.calls[0]["headers"])


class ApprovalGateTests(unittest.TestCase):
    WRITE_CASES = [
        ("gitlab_create_issue", {"project_id": "1", "title": "Bug"},
         {"GITLAB_TOKEN": "tok12345"}),
        ("discord_send_webhook", {"content": "hello"},
         {"DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/1/WHSECRET"}),
        ("slack_send_webhook", {"text": "hello"},
         {"SLACK_WEBHOOK_URL": "https://hooks.slack.com/services/WHSECRET"}),
        ("sheets_append", {"spreadsheet_id": "abc", "row": ["a", 1]},
         {"GOOGLE_SHEETS_TOKEN": "ya29.SECRET"}),
        ("webhook_send", {"url": "https://example.com/hook", "payload": {"a": 1}}, {}),
        ("notion_create_page", {"title": "Page", "parent_page_id": "p1"},
         {"NOTION_TOKEN": "ntn_SECRET"}),
        ("supabase_insert", {"table": "t", "record": {"a": 1}},
         {"SUPABASE_URL": "https://x.supabase.co", "SUPABASE_KEY": "sbSECRET"}),
        ("reddit_post", {"subreddit": "test", "title": "hi"},
         {"REDDIT_CLIENT_ID": "cid", "REDDIT_CLIENT_SECRET": "cs12345",
          "REDDIT_USERNAME": "u", "REDDIT_PASSWORD": "pw12345"}),
    ]

    def test_write_blocked_without_approval(self):
        for tool, args, env in self.WRITE_CASES:
            transport = FakeTransport()
            out = execute_connector_tool(tool, args, env, transport=transport)
            self.assertIn("approval was not granted", out, tool)
            self.assertEqual(transport.calls, [], tool)

    def test_write_blocked_when_approval_false(self):
        for tool, args, env in self.WRITE_CASES:
            transport = FakeTransport()
            out = execute_connector_tool(tool, args, env,
                                         approve=lambda a: False,
                                         transport=transport)
            self.assertIn("approval was not granted", out, tool)
            self.assertEqual(transport.calls, [], tool)

    def test_approved_write_goes_and_action_has_no_secret(self):
        actions = []
        transport = FakeTransport(default=(201, '{"id": 5}'))
        out = execute_connector_tool(
            "gitlab_create_issue", {"project_id": "grp/proj", "title": "Bug mila"},
            {"GITLAB_TOKEN": "glpat-SECRET1"},
            approve=lambda a: actions.append(a) or True, transport=transport)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(transport.calls[0]["method"], "POST")
        self.assertIn("projects/grp%2Fproj/issues", transport.calls[0]["url"])
        self.assertEqual(transport.body_json()["title"], "Bug mila")
        self.assertIn("created", out)
        self.assertNotIn("glpat-SECRET1", actions[0])
        self.assertIn("Bug mila", actions[0])

    def test_approved_discord_webhook(self):
        transport = FakeTransport(default=(204, ""))
        out = execute_connector_tool(
            "discord_send_webhook", {"content": "hello discord"},
            {"DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/1/WHSECRET"},
            approve=approve_yes, transport=transport)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(transport.body_json()["content"], "hello discord")
        self.assertNotIn("WHSECRET", out)

    def test_read_tools_need_no_approval(self):
        # Dropbox list POST hai lekin read hai - bina approval chalega.
        transport = FakeTransport(default=(200, '{"entries": []}'))
        out = execute_connector_tool("dropbox_list", {"path": "/Docs"},
                                     {"DROPBOX_TOKEN": "dbSECRET"},
                                     transport=transport)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(transport.calls[0]["method"], "POST")
        self.assertIn("list_folder", transport.calls[0]["url"])
        self.assertIn("Dropbox", out)


class RssWeatherCryptoTests(unittest.TestCase):
    RSS = """<?xml version="1.0"?>
    <rss version="2.0"><channel><title>Test</title>
    <item><title>Pehli Post</title><link>https://example.com/1</link>
    <pubDate>Sat, 19 Dec 2026 10:00:00 GMT</pubDate></item>
    <item><title>Dusri Post</title><link>https://example.com/2</link></item>
    </channel></rss>"""

    ATOM = """<?xml version="1.0"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
    <entry><title>Atom Post</title><link href="https://example.com/a"/>
    <updated>2026-12-19T10:00:00Z</updated></entry></feed>"""

    def test_rss_parsing(self):
        transport = FakeTransport(default=(200, self.RSS))
        out = execute_connector_tool("rss_read", {"url": "https://example.com/feed"},
                                     {}, transport=transport)
        self.assertIn("Pehli Post", out)
        self.assertIn("https://example.com/1", out)
        self.assertIn("Dusri Post", out)

    def test_atom_parsing_and_limit(self):
        items = extra.parse_rss(self.ATOM, limit=10)
        self.assertEqual(items[0]["title"], "Atom Post")
        self.assertEqual(items[0]["link"], "https://example.com/a")
        items = extra.parse_rss(self.RSS, limit=1)
        self.assertEqual(len(items), 1)

    def test_rss_bad_xml_honest(self):
        transport = FakeTransport(default=(200, "ye xml nahi hai"))
        out = execute_connector_tool("rss_read", {"url": "https://example.com/x"},
                                     {}, transport=transport)
        self.assertIn("could not be parsed", out)

    def test_weather_default_bareilly_url(self):
        body = json.dumps({"current": {"temperature_2m": 18.5,
                                       "apparent_temperature": 17.0,
                                       "relative_humidity_2m": 60,
                                       "wind_speed_10m": 8.0,
                                       "time": "2026-12-19T15:00"}})
        transport = FakeTransport(default=(200, body))
        out = execute_connector_tool("weather_now", {}, {}, transport=transport)
        url = transport.calls[0]["url"]
        self.assertIn("api.open-meteo.com/v1/forecast", url)
        self.assertIn("latitude=28.367", url)
        self.assertIn("longitude=79.4304", url)
        self.assertIn("Bareilly", out)
        self.assertIn("default", out)
        self.assertIn("18.5", out)

    def test_weather_custom_coords(self):
        transport = FakeTransport(default=(200, '{"current": {"temperature_2m": 30}}'))
        out = execute_connector_tool(
            "weather_now", {"latitude": 28.6, "longitude": 77.2}, {},
            transport=transport)
        self.assertIn("latitude=28.6", transport.calls[0]["url"])
        self.assertNotIn("Bareilly", out)

    def test_crypto_url_and_paper_label(self):
        body = json.dumps({"error": [], "result": {
            "XXBTZUSD": {"c": ["97000.5", "0.1"], "h": ["98000", "98500"],
                         "l": ["96000", "95500"]}}})
        transport = FakeTransport(default=(200, body))
        out = execute_connector_tool("crypto_price", {"pair": "BTC"}, {},
                                     transport=transport)
        self.assertIn("api.kraken.com/0/public/Ticker", transport.calls[0]["url"])
        self.assertIn("pair=XBTUSD", transport.calls[0]["url"])
        self.assertIn("97000.5", out)
        self.assertIn("paper", out.lower())
        self.assertIn("real trading", out)


class SecretScrubbingTests(unittest.TestCase):
    def test_echoed_secret_scrubbed_from_success(self):
        transport = FakeTransport(
            default=(200, '{"echo": "glpat-SECRET1", "name": "proj"}'))
        out = execute_connector_tool("gitlab_projects", {},
                                     {"GITLAB_TOKEN": "glpat-SECRET1"},
                                     transport=transport)
        self.assertNotIn("glpat-SECRET1", out)
        self.assertIn("***", out)
        self.assertIn("proj", out)

    def test_echoed_secret_scrubbed_from_error(self):
        transport = FakeTransport(
            default=(401, '{"message": "bad token ntn_SECRET2"}'))
        out = execute_connector_tool("notion_search", {"query": "x"},
                                     {"NOTION_TOKEN": "ntn_SECRET2"},
                                     transport=transport)
        self.assertIn("401", out)
        self.assertNotIn("ntn_SECRET2", out)

    def test_basic_auth_and_token_fields_scrubbed(self):
        transport = FakeTransport(default=(
            200, '{"access_token": "leaked-token-123", "ok": true}'))
        out = execute_connector_tool(
            "hackerone_programs", {},
            {"HACKERONE_USERNAME": "researcher", "HACKERONE_TOKEN": "h1SECRET4"},
            transport=transport)
        self.assertNotIn("leaked-token-123", out)
        basic = base64.b64encode(b"researcher:h1SECRET4").decode()
        self.assertNotIn(basic, out)

    def test_trello_key_in_url_not_in_output(self):
        transport = FakeTransport(default=(
            200, '[{"name": "Board", "url": "https://trello.com/b/1?key=TRELLOKEY99&token=TRELLOTOK99"}]'))
        out = execute_connector_tool(
            "trello_boards", {},
            {"TRELLO_API_KEY": "TRELLOKEY99", "TRELLO_TOKEN": "TRELLOTOK99"},
            transport=transport)
        self.assertIn("key=TRELLOKEY99", transport.calls[0]["url"])
        self.assertNotIn("TRELLOKEY99", out)
        self.assertNotIn("TRELLOTOK99", out)

    def test_webhook_url_secret_not_in_approval_or_output(self):
        actions = []
        transport = FakeTransport(default=(200, "ok WHSECRET"))
        out = execute_connector_tool(
            "discord_send_webhook", {"content": "hi"},
            {"DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/1/WHSECRET"},
            approve=lambda a: actions.append(a) or True, transport=transport)
        self.assertNotIn("WHSECRET", actions[0])
        self.assertNotIn("WHSECRET", out)


class GuideAndBugcrowdTests(unittest.TestCase):
    def test_patchstack_guide_honest(self):
        transport = FakeTransport()
        out = execute_connector_tool(
            "patchstack_guide", {"plugin": "some-plugin", "vuln_type": "XSS"},
            {}, transport=transport)
        self.assertIn("no public API", out)
        self.assertIn("tracker", out)
        self.assertIn("duplicate", out.lower())
        self.assertNotIn("was submitted", out.replace("falsely claim it was submitted", ""))
        self.assertEqual(transport.calls, [])

    def test_wordfence_guide_honest(self):
        out = execute_connector_tool("wordfence_guide", {}, {},
                                     transport=FakeTransport())
        self.assertIn("no public API", out)
        self.assertIn("tracker", out)
        self.assertIn("Wordfence", out)

    def test_bugcrowd_without_token_guided(self):
        transport = FakeTransport()
        out = execute_connector_tool("bugcrowd_status", {}, {}, transport=transport)
        self.assertIn("limited", out)
        self.assertIn("bugcrowd.com", out)
        self.assertEqual(transport.calls, [])

    def test_bugcrowd_with_token_tries_api_then_guide_on_fail(self):
        transport = FakeTransport(default=(403, "forbidden"))
        out = execute_connector_tool(
            "bugcrowd_status", {}, {"BUGCROWD_TOKEN": "bcSECRET11"},
            transport=transport)
        self.assertEqual(len(transport.calls), 1)
        self.assertIn("api.bugcrowd.com", transport.calls[0]["url"])
        self.assertIn("limited", out)
        self.assertNotIn("bcSECRET11", out)


class OAuthFlowTests(unittest.TestCase):
    def test_reddit_search_token_flow(self):
        transport = FakeTransport(responses=[
            (200, '{"access_token": "reddit-token-xyz", "token_type": "bearer"}'),
            (200, '{"data": {"children": []}}'),
        ])
        env = {"REDDIT_CLIENT_ID": "cid", "REDDIT_CLIENT_SECRET": "cs12345",
               "REDDIT_USER_AGENT": "BlancTest/1.0"}
        out = execute_connector_tool("reddit_search", {"query": "bug bounty"},
                                     env, transport=transport)
        self.assertEqual(len(transport.calls), 2)
        self.assertIn("reddit.com/api/v1/access_token", transport.calls[0]["url"])
        self.assertIn(b"grant_type=client_credentials", transport.calls[0]["body"])
        self.assertEqual(transport.calls[1]["headers"]["Authorization"],
                         "Bearer reddit-token-xyz")
        self.assertIn("oauth.reddit.com/search", transport.calls[1]["url"])
        self.assertNotIn("reddit-token-xyz", out)

    def test_spotify_search_token_flow(self):
        transport = FakeTransport(responses=[
            (200, '{"access_token": "spotify-token-xyz"}'),
            (200, '{"tracks": {"items": []}}'),
        ])
        env = {"SPOTIFY_CLIENT_ID": "sid", "SPOTIFY_CLIENT_SECRET": "ss12345"}
        out = execute_connector_tool("spotify_search", {"query": "arijit"},
                                     env, transport=transport)
        self.assertIn("accounts.spotify.com/api/token", transport.calls[0]["url"])
        self.assertIn("api.spotify.com/v1/search", transport.calls[1]["url"])
        self.assertNotIn("spotify-token-xyz", out)


class OutlookTests(unittest.TestCase):
    ENV = {"OUTLOOK_IMAP_USER": "lavish@outlook.com",
           "OUTLOOK_IMAP_PASSWORD": "appSECRET12"}

    def test_imap_search_mocked(self):
        fake_mail = mock.Mock()
        fake_mail.search.return_value = ("OK", [b"1 2"])
        fake_mail.fetch.return_value = (
            "OK", [(b"1 (BODY[HEADER] {50}",
                    b"From: a@b.com\r\nSubject: Hello Blanc\r\n"
                    b"Date: Sat, 19 Dec 2026 10:00:00 +0530\r\n\r\n")])
        with mock.patch.object(extra.imaplib, "IMAP4_SSL",
                               return_value=fake_mail) as imap_cls:
            out = execute_connector_tool(
                "outlook_mail_search", {"query": "Blanc", "limit": 1}, self.ENV,
                transport=FakeTransport())
        imap_cls.assert_called_once_with("outlook.office365.com")
        fake_mail.login.assert_called_once_with("lavish@outlook.com", "appSECRET12")
        self.assertIn("Hello Blanc", out)
        self.assertNotIn("appSECRET12", out)

    def test_smtp_send_blocked_without_approval(self):
        with mock.patch.object(extra.smtplib, "SMTP") as smtp_cls:
            out = execute_connector_tool(
                "outlook_mail_send",
                {"to": "a@b.com", "subject": "Hi", "body": "text"}, self.ENV,
                transport=FakeTransport())
        self.assertIn("approval was not granted", out)
        smtp_cls.assert_not_called()

    def test_smtp_send_approved(self):
        fake_server = mock.Mock()
        with mock.patch.object(extra.smtplib, "SMTP",
                               return_value=fake_server) as smtp_cls:
            out = execute_connector_tool(
                "outlook_mail_send",
                {"to": "a@b.com", "subject": "Hi", "body": "text"}, self.ENV,
                approve=approve_yes, transport=FakeTransport())
        smtp_cls.assert_called_once()
        self.assertEqual(smtp_cls.call_args[0][0], "smtp.office365.com")
        fake_server.starttls.assert_called_once()
        fake_server.login.assert_called_once_with(
            "lavish@outlook.com", "appSECRET12")
        fake_server.send_message.assert_called_once()
        self.assertIn("Mail sent", out)
        self.assertNotIn("appSECRET12", out)


class GenericCatalogTests(unittest.TestCase):
    def test_list_and_status_fallback_without_catalog(self):
        with mock.patch.object(extra, "_load_catalog", return_value=None):
            out = execute_connector_tool(
                "connector_list", {}, {"GITLAB_TOKEN": "tok12345"},
                transport=FakeTransport())
            self.assertIn("GitLab", out)
            self.assertIn("connected", out)
            self.assertNotIn("tok12345", out)
            status = execute_connector_tool(
                "connector_status", {"connector_id": "notion"}, {},
                transport=FakeTransport())
            self.assertIn("Notion", status)
            self.assertIn("not connected", status)

    def test_connector_call_without_catalog_honest(self):
        with mock.patch.object(extra, "_load_catalog", return_value=None):
            out = execute_connector_tool(
                "connector_call",
                {"connector_id": "myapi", "action": "ping", "args": {}},
                {}, approve=approve_yes, transport=FakeTransport())
        self.assertIn("not available yet", out)

    def test_connector_call_blocked_without_approval(self):
        with mock.patch.object(extra, "_load_catalog", return_value=None):
            out = execute_connector_tool(
                "connector_call",
                {"connector_id": "myapi", "action": "ping", "args": {}},
                {}, transport=FakeTransport())
        self.assertIn("approval was not granted", out)

    def test_connector_call_uses_catalog_when_present(self):
        fake_catalog = mock.Mock()
        fake_catalog.call_custom_connector.return_value = "custom jawab"
        # Mock ka signature *args/**kwargs hota hai; asal function jaisa banao.
        def call_custom_connector(connector_id, action, args, env, approve, transport):
            return f"custom jawab: {connector_id}/{action}"
        fake_catalog.call_custom_connector = call_custom_connector
        with mock.patch.object(extra, "_load_catalog", return_value=fake_catalog):
            out = execute_connector_tool(
                "connector_call",
                {"connector_id": "myapi", "action": "ping", "args": {"x": 1}},
                {}, approve=approve_yes, transport=FakeTransport())
        self.assertIn("custom jawab: myapi/ping", out)


class CatalogAliasTests(unittest.TestCase):
    def test_catalog_env_aliases_work(self):
        # Connectors page wale naam (DROPBOX_ACCESS_TOKEN aadi) bhi chalein.
        transport = FakeTransport(default=(200, '{"entries": []}'))
        out = execute_connector_tool(
            "dropbox_list", {}, {"DROPBOX_ACCESS_TOKEN": "dbSECRET"},
            transport=transport)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(transport.calls[0]["headers"]["Authorization"],
                         "Bearer dbSECRET")
        self.assertNotIn("Connectors page first", out)

    def test_connector_call_real_catalog_signature(self):
        seen = {}

        def call_custom_connector(store_path, custom_id, endpoint_name,
                                  params=None, body=None, approve=None,
                                  transport=None):
            seen.update(store_path=store_path, custom_id=custom_id,
                        endpoint_name=endpoint_name, params=params, body=body)
            # Approval pehle hi mil chuka hai, catalog dobara nahi mangega.
            self.assertTrue(approve("koi bhi action"))
            return {"ok": True, "status": 200, "text": "custom jawab"}

        fake_catalog = mock.Mock()
        fake_catalog.call_custom_connector = call_custom_connector
        with mock.patch.object(extra, "_load_catalog", return_value=fake_catalog):
            out = execute_connector_tool(
                "connector_call",
                {"connector_id": "custom_myapi", "action": "ping",
                 "args": {"params": {"id": "5"}, "body": {"x": 1}}},
                {"BLANC_CUSTOM_CONNECTORS_PATH": "/tmp/custom.json"},
                approve=approve_yes, transport=FakeTransport())
        self.assertIn("custom jawab", out)
        self.assertEqual(seen["store_path"], "/tmp/custom.json")
        self.assertEqual(seen["custom_id"], "custom_myapi")
        self.assertEqual(seen["endpoint_name"], "ping")
        self.assertEqual(seen["params"], {"id": "5"})
        self.assertEqual(seen["body"], {"x": 1})

    def test_connector_list_and_status_from_catalog(self):
        import types
        fake_catalog = types.SimpleNamespace()
        fake_catalog.get_catalog = lambda env=None, custom_store_path=None: [
            {"id": "gitlab", "name": "GitLab", "category": "Dev",
             "status": "configured"},
            {"id": "notion", "name": "Notion", "category": "Productivity",
             "status": "not_configured"},
        ]
        fake_catalog.connector_status_summary = (
            lambda env=None, custom_store_path=None: {
                "counts": {"total": 2, "ready": 0, "configured": 1,
                           "not_configured": 1},
                "connectors": [
                    {"id": "gitlab", "name": "GitLab", "status": "configured"},
                    {"id": "notion", "name": "Notion",
                     "status": "not_configured"},
                ]})
        with mock.patch.object(extra, "_load_catalog", return_value=fake_catalog):
            out = execute_connector_tool("connector_list", {}, {},
                                         transport=FakeTransport())
            self.assertIn("gitlab | GitLab", out)
            status = execute_connector_tool("connector_status", {}, {},
                                            transport=FakeTransport())
            self.assertIn("2 in total", status)
            self.assertIn("GitLab", status)
            one = execute_connector_tool(
                "connector_status", {"connector_id": "notion"}, {},
                transport=FakeTransport())
            self.assertIn("not connected yet", one)


class MiscToolTests(unittest.TestCase):
    def test_youtube_search_url(self):
        transport = FakeTransport()
        execute_connector_tool("youtube_search", {"query": "bug bounty"},
                               {"YOUTUBE_API_KEY": "AIzaSECRET10"},
                               transport=transport)
        url = transport.calls[0]["url"]
        self.assertIn("youtube/v3/search", url)
        self.assertIn("key=AIzaSECRET10", url)

    def test_airtable_create_body(self):
        transport = FakeTransport(default=(200, '{"records": []}'))
        execute_connector_tool(
            "airtable_create_record",
            {"base_id": "app123", "table": "Tasks", "fields": {"Name": "x"}},
            {"AIRTABLE_TOKEN": "patSECRET"}, approve=approve_yes,
            transport=transport)
        self.assertEqual(transport.body_json(),
                         {"records": [{"fields": {"Name": "x"}}]})

    def test_webhook_send_payload_and_host_only(self):
        actions = []
        transport = FakeTransport(default=(200, "ok"))
        out = execute_connector_tool(
            "webhook_send",
            {"url": "https://example.com/hook?token=WHSECRET99",
             "payload": {"a": 1}},
            {}, approve=lambda a: actions.append(a) or True, transport=transport)
        self.assertIn("example.com", actions[0])
        self.assertNotIn("WHSECRET99", actions[0])
        self.assertNotIn("WHSECRET99", out)
        self.assertEqual(transport.body_json(), {"a": 1})

    def test_http_error_english(self):
        transport = FakeTransport(default=(500, "server gaya"))
        out = execute_connector_tool("todoist_tasks", {},
                                     {"TODOIST_TOKEN": "tdSECRET"},
                                     transport=transport)
        self.assertIn("500", out)
        self.assertIn("failed", out)

    def test_transport_exception_no_crash_no_secret(self):
        def boom(method, url, headers, body):
            raise RuntimeError("network gaya tok12345 ke saath")
        out = execute_connector_tool("gitlab_projects", {},
                                     {"GITLAB_TOKEN": "tok12345"},
                                     transport=boom)
        self.assertIn("failed", out)
        self.assertNotIn("tok12345", out)


if __name__ == "__main__":
    unittest.main()
