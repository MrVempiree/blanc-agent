"""blanc_catalog ke tests. Network bilkul nahi, transport mock hai."""

import json
import os
import tempfile
import unittest

import blanc_catalog as bc

EXPECTED_IDS = [
    "gmail", "outlook_imap", "google_calendar", "google_drive",
    "google_docs", "google_sheets", "dropbox", "github", "gitlab",
    "bitbucket", "jira", "linear", "telegram", "whatsapp", "discord",
    "slack", "x", "reddit", "youtube", "spotify", "notion", "trello",
    "todoist", "airtable", "hackerone", "bugcrowd", "patchstack",
    "wordfence", "webhook", "rss", "weather", "crypto_price", "supabase",
]
CATEGORIES = {
    "Mail, Calendar, Files", "Dev", "Chat, Social", "Productivity",
    "Bug Bounty", "Generic",
}
AUTH_TYPES = {"api_key", "token", "app_password", "oauth", "webhook",
              "none", "custom"}
SECRET = "ghp_supersecretvalue1234"


class CatalogIntegrityTest(unittest.TestCase):
    def test_ids_exact_and_unique(self):
        ids = [entry["id"] for entry in bc.CATALOG]
        self.assertEqual(sorted(ids), sorted(EXPECTED_IDS))
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_entry_complete(self):
        for entry in bc.CATALOG:
            with self.subTest(id=entry["id"]):
                for key in ("id", "name", "category", "auth",
                            "description", "fields", "setup", "tools",
                            "test"):
                    self.assertIn(key, entry)
                self.assertIn(entry["category"], CATEGORIES)
                self.assertIn(entry["auth"], AUTH_TYPES)
                self.assertTrue(entry["name"].strip())
                self.assertTrue(entry["description"].strip())
                self.assertTrue(entry["setup"].strip())
                self.assertTrue(entry["tools"])
                field_keys = set()
                for field in entry["fields"]:
                    for key in ("key", "label", "env_key", "secret",
                                "placeholder"):
                        self.assertIn(key, field)
                    self.assertIsInstance(field["secret"], bool)
                    self.assertTrue(field["env_key"].isupper())
                    self.assertNotIn(field["key"], field_keys)
                    field_keys.add(field["key"])
                if entry["auth"] == "none":
                    self.assertEqual(entry["fields"], [])
                if entry["test"] is not None:
                    spec = entry["test"]
                    self.assertIn("method", spec)
                    self.assertTrue(spec["url"].startswith(
                        ("http://", "https://", "{")))
                    self.assertTrue(spec["ok_statuses"])
                    self.assertTrue(
                        "auth_header" in spec or "auth_type" in spec)

    def test_guided_only_entries_are_honest(self):
        by_id = {e["id"]: e for e in bc.CATALOG}
        for cid in ("patchstack", "wordfence"):
            self.assertEqual(by_id[cid]["auth"], "none")
            self.assertEqual(by_id[cid]["fields"], [])
            self.assertIn("guided", by_id[cid]["setup"].lower())
            self.assertIn("tracker", by_id[cid]["setup"].lower())
        for cid in ("rss", "weather", "crypto_price"):
            self.assertEqual(by_id[cid]["auth"], "none")
            self.assertEqual(by_id[cid]["fields"], [])


class MaskAndEnvFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env_path = os.path.join(self.tmp.name, ".env")

    def test_mask_secret(self):
        self.assertEqual(bc.mask_secret(""), "")
        self.assertEqual(bc.mask_secret(None), "")
        self.assertEqual(bc.mask_secret("abc"), "****")
        self.assertEqual(bc.mask_secret(SECRET), "****1234")

    def test_read_missing_file(self):
        self.assertEqual(bc.read_env_file(self.env_path), {})

    def test_write_preserves_other_lines_and_removes_empty(self):
        with open(self.env_path, "w", encoding="utf-8") as fh:
            fh.write("# comment rahega\nOTHER=keepme\nGITHUB_TOKEN=old\n")
        bc.write_env_values(self.env_path,
                            {"GITHUB_TOKEN": SECRET, "NEW_KEY": "x y"})
        with open(self.env_path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("# comment rahega", text)
        self.assertIn("OTHER=keepme", text)
        env = bc.read_env_file(self.env_path)
        self.assertEqual(env["GITHUB_TOKEN"], SECRET)
        self.assertEqual(env["NEW_KEY"], "x y")
        bc.write_env_values(self.env_path, {"GITHUB_TOKEN": ""})
        env = bc.read_env_file(self.env_path)
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertEqual(env["OTHER"], "keepme")


class SaveDisconnectEnableTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env_path = os.path.join(self.tmp.name, ".env")

    def test_save_round_trip_and_status(self):
        result = bc.save_connector_fields(
            self.env_path, "github", {"token": SECRET})
        self.assertEqual(result["status"], "configured")
        self.assertNotIn(SECRET, json.dumps(result))
        env = bc.read_env_file(self.env_path)
        self.assertEqual(env["GITHUB_TOKEN"], SECRET)
        entry = next(e for e in bc.get_catalog(env)
                     if e["id"] == "github")
        self.assertEqual(entry["status"], "configured")
        self.assertTrue(entry["enabled"])
        token_field = next(f for f in entry["fields"]
                           if f["key"] == "token")
        self.assertEqual(token_field["value"], "****1234")
        self.assertTrue(token_field["configured"])

    def test_masked_resave_does_not_overwrite(self):
        bc.save_connector_fields(self.env_path, "github",
                                 {"token": SECRET})
        bc.save_connector_fields(self.env_path, "github",
                                 {"token": "****1234",
                                  "username": "MrVempiree"})
        env = bc.read_env_file(self.env_path)
        self.assertEqual(env["GITHUB_TOKEN"], SECRET)
        self.assertEqual(env["GITHUB_USERNAME"], "MrVempiree")

    def test_unknown_connector_and_field_rejected(self):
        with self.assertRaises(ValueError):
            bc.save_connector_fields(self.env_path, "nahi_hai", {})
        with self.assertRaises(ValueError):
            bc.save_connector_fields(self.env_path, "github",
                                     {"galat": "x"})

    def test_enable_disable_and_disconnect(self):
        bc.save_connector_fields(self.env_path, "github",
                                 {"token": SECRET})
        self.assertTrue(bc.set_connector_enabled(
            self.env_path, "github", False))
        env = bc.read_env_file(self.env_path)
        entry = next(e for e in bc.get_catalog(env)
                     if e["id"] == "github")
        self.assertFalse(entry["enabled"])
        self.assertTrue(bc.disconnect_connector(self.env_path, "github"))
        env = bc.read_env_file(self.env_path)
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertNotIn("CONN_GITHUB_ENABLED", env)
        entry = next(e for e in bc.get_catalog(env)
                     if e["id"] == "github")
        self.assertEqual(entry["status"], "not_configured")
        self.assertTrue(entry["enabled"])  # default on
        self.assertFalse(bc.disconnect_connector(self.env_path, "nope"))
        self.assertFalse(bc.set_connector_enabled(
            self.env_path, "nope", True))

    def test_get_catalog_never_leaks_secret(self):
        env = {"GITHUB_TOKEN": SECRET, "GMAIL_APP_PASSWORD": SECRET,
               "WHATSAPP_TOKEN": SECRET}
        blob = json.dumps(bc.get_catalog(env))
        self.assertNotIn(SECRET, blob)
        self.assertIn("****1234", blob)

    def test_auth_none_is_ready_and_summary_counts(self):
        summary = bc.connector_status_summary(env={})
        self.assertEqual(summary["counts"]["total"], len(EXPECTED_IDS))
        self.assertEqual(
            summary["counts"]["ready"]
            + summary["counts"]["configured"]
            + summary["counts"]["not_configured"],
            len(EXPECTED_IDS))
        weather = next(c for c in summary["connectors"]
                       if c["id"] == "weather")
        self.assertEqual(weather["status"], "ready")
        github = next(c for c in summary["connectors"]
                      if c["id"] == "github")
        self.assertEqual(github["status"], "not_configured")


class TestConnectorTest(unittest.TestCase):
    def test_auth_none_ok(self):
        result = bc.test_connector("weather", {})
        self.assertTrue(result["ok"])
        self.assertIn("needs no key", result["message"])

    def test_missing_fields(self):
        result = bc.test_connector("github", {})
        self.assertFalse(result["ok"])
        self.assertFalse(result["configured"])
        self.assertIn("GitHub Token", result["message"])

    def test_no_live_test_spec_is_honest(self):
        env = {"GMAIL_ADDRESS": "a@gmail.com",
               "GMAIL_APP_PASSWORD": SECRET}
        result = bc.test_connector("gmail", env)
        self.assertFalse(result["ok"])
        self.assertTrue(result["configured"])
        self.assertIn("live test runs through this connector's tool",
                      result["message"])
        self.assertNotIn(SECRET, json.dumps(result))

    def test_mock_transport_ok_builds_auth_header(self):
        seen = {}

        def transport(method, url, headers, body):
            seen.update(method=method, url=url, headers=headers,
                        body=body)
            return 200, '{"login": "x"}'

        result = bc.test_connector(
            "github", {"GITHUB_TOKEN": SECRET}, transport=transport)
        self.assertTrue(result["ok"])
        self.assertEqual(seen["method"], "GET")
        self.assertEqual(seen["url"], "https://api.github.com/user")
        self.assertEqual(seen["headers"]["Authorization"],
                         "Bearer " + SECRET)
        self.assertNotIn(SECRET, json.dumps(result))

    def test_mock_transport_failure_and_network_error_no_leak(self):
        result = bc.test_connector(
            "github", {"GITHUB_TOKEN": SECRET},
            transport=lambda *a: (401, "bad " + SECRET))
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], 401)
        self.assertNotIn(SECRET, json.dumps(result))

        def boom(method, url, headers, body):
            raise OSError("fail " + url + " " + SECRET)

        result = bc.test_connector(
            "telegram", {"TELEGRAM_BOT_TOKEN": SECRET},
            transport=boom)
        self.assertFalse(result["ok"])
        self.assertNotIn(SECRET, json.dumps(result))

    def test_basic_auth_and_url_placeholder(self):
        seen = {}

        def transport(method, url, headers, body):
            seen.update(url=url, headers=headers)
            return 200, "{}"

        env = {"JIRA_BASE_URL": "https://team.atlassian.net/",
               "JIRA_EMAIL": "a@b.com", "JIRA_API_TOKEN": SECRET}
        result = bc.test_connector("jira", env, transport=transport)
        self.assertTrue(result["ok"])
        self.assertEqual(
            seen["url"],
            "https://team.atlassian.net/rest/api/3/myself")
        self.assertTrue(
            seen["headers"]["Authorization"].startswith("Basic "))
        self.assertNotIn(SECRET, json.dumps(result))

    def test_optional_only_connector_status(self):
        # Bugcrowd token optional hai: khali = not_configured
        entry = next(e for e in bc.get_catalog({})
                     if e["id"] == "bugcrowd")
        self.assertEqual(entry["status"], "not_configured")
        result = bc.test_connector("bugcrowd", {})
        self.assertFalse(result["configured"])
        # Calendar sirf ICS URL se configured, live test tool se hoga
        env = {"GOOGLE_CALENDAR_ICS_URL": "https://x.example/ical"}
        entry = next(e for e in bc.get_catalog(env)
                     if e["id"] == "google_calendar")
        self.assertEqual(entry["status"], "configured")
        result = bc.test_connector("google_calendar", env)
        self.assertTrue(result["configured"])
        self.assertIn("live test runs through", result["message"])

    def test_unknown_connector(self):
        result = bc.test_connector("nahi_hai", {})
        self.assertFalse(result["ok"])


class CustomConnectorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = os.path.join(self.tmp.name, "custom.json")

    def _add(self):
        return bc.add_custom_connector(self.store, {
            "name": "Meri API",
            "base_url": "https://api.example.com/",
            "auth_type": "api_key",
            "secret": SECRET,
            "endpoints": [
                {"name": "user_detail", "method": "GET",
                 "path": "/users/{user_id}",
                 "description": "Ek user dekho"},
                {"name": "create_user", "method": "POST",
                 "path": "/users", "description": "User banao"},
            ],
        })

    def test_add_list_masked_and_remove(self):
        saved = self._add()
        self.assertEqual(saved["id"], "custom_meri_api")
        self.assertEqual(saved["secret"], "****1234")
        self.assertNotIn(SECRET, json.dumps(saved))
        listed = bc.list_custom_connectors(self.store)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["secret"], "****1234")
        self.assertNotIn(SECRET, json.dumps(listed))
        # get_catalog me bhi custom entry, secret masked hi
        catalog = bc.get_catalog(env={}, custom_store_path=self.store)
        custom = next(e for e in catalog if e["id"] == "custom_meri_api")
        self.assertEqual(custom["category"], "Custom")
        self.assertEqual(custom["status"], "configured")
        self.assertNotIn(SECRET, json.dumps(catalog))
        self.assertTrue(bc.remove_custom_connector(
            self.store, "custom_meri_api"))
        self.assertEqual(bc.list_custom_connectors(self.store), [])
        self.assertFalse(bc.remove_custom_connector(
            self.store, "custom_meri_api"))

    def test_validation(self):
        with self.assertRaises(ValueError):
            bc.add_custom_connector(self.store, {
                "name": "", "base_url": "https://x.com",
                "endpoints": [{"name": "a", "method": "GET",
                               "path": "/a"}]})
        with self.assertRaises(ValueError):
            bc.add_custom_connector(self.store, {
                "name": "X", "base_url": "ftp://x.com",
                "endpoints": [{"name": "a", "method": "GET",
                               "path": "/a"}]})
        with self.assertRaises(ValueError):
            bc.add_custom_connector(self.store, {
                "name": "X", "base_url": "https://x.com",
                "auth_type": "bearer",  # secret missing
                "endpoints": [{"name": "a", "method": "GET",
                               "path": "/a"}]})
        with self.assertRaises(ValueError):
            bc.add_custom_connector(self.store, {
                "name": "X", "base_url": "https://x.com",
                "endpoints": [{"name": "a", "method": "TELEPORT",
                               "path": "/a"}]})

    def test_get_call_builds_url_query_and_auth(self):
        self._add()
        seen = {}

        def transport(method, url, headers, body):
            seen.update(method=method, url=url, headers=headers,
                        body=body)
            return 200, '{"id": 7}'

        result = bc.call_custom_connector(
            self.store, "custom_meri_api", "user_detail",
            params={"user_id": 7, "full": "yes"},
            transport=transport)
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], 200)
        self.assertEqual(
            seen["url"], "https://api.example.com/users/7?full=yes")
        self.assertEqual(seen["headers"]["X-API-Key"], SECRET)
        self.assertNotIn(SECRET, json.dumps(result))

    def test_post_blocked_without_approval(self):
        self._add()
        calls = []

        def transport(method, url, headers, body):
            calls.append((method, url))
            return 201, "{}"

        for approve in (None, lambda action: False):
            result = bc.call_custom_connector(
                self.store, "custom_meri_api", "create_user",
                body={"name": "Lavish"}, approve=approve,
                transport=transport)
            self.assertFalse(result["ok"])
            self.assertTrue(result["blocked"])
            self.assertIn("Approval was not given", result["message"])
        self.assertEqual(calls, [])  # transport kabhi call nahi hua

    def test_post_approved_goes_and_secret_scrubbed(self):
        self._add()
        seen = {}
        actions = []

        def transport(method, url, headers, body):
            seen.update(method=method, url=url, headers=headers,
                        body=body)
            return 201, "created with key " + SECRET

        result = bc.call_custom_connector(
            self.store, "custom_meri_api", "create_user",
            body={"name": "Lavish"},
            approve=lambda action: actions.append(action) or True,
            transport=transport)
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], 201)
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(json.loads(seen["body"].decode("utf-8")),
                         {"name": "Lavish"})
        self.assertEqual(seen["headers"]["Content-Type"],
                         "application/json")
        self.assertNotIn(SECRET, json.dumps(result))
        self.assertNotIn(SECRET, actions[0])

    def test_unknown_custom_or_endpoint(self):
        self._add()
        result = bc.call_custom_connector(
            self.store, "custom_nope", "user_detail",
            transport=lambda *a: (200, ""))
        self.assertFalse(result["ok"])
        result = bc.call_custom_connector(
            self.store, "custom_meri_api", "nope",
            transport=lambda *a: (200, ""))
        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()
