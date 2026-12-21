"""blanc_settings + blanc_webapp ke tests.

Sab temp dir me hota hai — asli .env kabhi touch nahi hoti.
Chalao: python -m unittest test_webapp_settings -v
"""

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import blanc_settings
import blanc_webapp


# ------------------------------------------------------------------ fakes
class FakeMemory:
    def __init__(self):
        self.memories = [{"id": 1, "category": "preference",
                          "text": "Lavish ko Hinglish pasand hai"}]
        self.goals = []
        self.reminders = []
        self.progress = []
        self._next = 10

    def recent_conversation(self, limit=20):
        return [{"role": "user", "content": "hello bro"},
                {"role": "assistant", "content": "Radhe Radhe bro"}]

    def search_memory(self, query):
        return [m for m in self.memories if query.lower() in m["text"].lower()]

    def delete_memory(self, memory_id):
        before = len(self.memories)
        self.memories = [m for m in self.memories if m["id"] != int(memory_id)]
        return len(self.memories) < before

    def correct_memory(self, memory_id, new_text):
        for m in self.memories:
            if m["id"] == int(memory_id):
                m["text"] = new_text
                return True
        return False

    def add_goal(self, title, note=""):
        self._next += 1
        self.goals.append({"id": self._next, "title": title, "note": note})
        return self._next

    def list_goals(self):
        return list(self.goals)

    def add_goal_progress(self, goal_id, note, count=0):
        self.progress.append((goal_id, note, count))
        return len(self.progress)

    def add_reminder(self, text, due=""):
        self._next += 1
        self.reminders.append({"id": self._next, "text": text, "due": due})
        return self._next

    def list_reminders(self, include_done=False):
        return list(self.reminders)


class FakeTools:
    def __init__(self):
        self.calls = []

    def tool_names(self):
        return ["read_file", "web_search", "paper_report"]

    def paper_report(self):
        return "Paper report: nakli balance 100000, real paisa zero."

    def export_backup(self, filename="blanc-backup.json"):
        self.calls.append(("export_backup", filename))
        return f"Backup ban gaya: {filename}"

    def import_backup(self, filename="blanc-backup.json"):
        self.calls.append(("import_backup", filename))
        return "Backup import ho gaya"

    def create_report(self, filename, title, markdown_text):
        self.calls.append(("create_report", filename, title, markdown_text))
        return "Report ban gayi"

    def create_pdf(self, filename, title, text):
        self.calls.append(("create_pdf", filename, title, text))
        return "PDF ban gayi"

    def create_csv(self, filename, rows):
        self.calls.append(("create_csv", filename, rows))
        return "CSV ban gayi"

    def create_slides(self, filename, title, slides):
        self.calls.append(("create_slides", filename, title, slides))
        return "Slides ban gayi"

    def create_dashboard(self, filename, title, cards):
        self.calls.append(("create_dashboard", filename, title, cards))
        return "Dashboard ban gaya"

    def list_scheduled(self):
        return [{"id": 1, "text": "subah report", "due": "kal 9 baje"}]

    def schedule_task(self, text, due, recurrence="", kind="reminder"):
        self.calls.append(("schedule_task", text, due, recurrence, kind))
        return "Scheduled task save ho gaya"

    def add_watch(self, url, keyword=""):
        self.calls.append(("add_watch", url, keyword))
        return "Watch lag gaya"


class FakeWhatsAppBot:
    def __init__(self):
        self.payloads = []

    def verify(self, params):
        if params.get("hub.verify_token") == "sahi-token":
            return params.get("hub.challenge")
        return None

    def handle_payload(self, raw, signature):
        self.payloads.append((raw, signature))
        return {"ok": True, "mila": True}


class ServerCase(unittest.TestCase):
    """Har test ke liye port=0 par asli server, temp .env ke saath."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env_path = Path(self.tmp.name) / ".env"
        self.server = None
        self.thread = None

    def tearDown(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        self.tmp.cleanup()

    def start(self, **kwargs):
        kwargs.setdefault("env", {})
        kwargs.setdefault("env_path", self.env_path)
        self.server = blanc_webapp.make_server(host="127.0.0.1", port=0, **kwargs)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()
        return self.server

    def request(self, method, path, body=None, headers=None, raw=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = raw
        hdrs = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(url, data=data, headers=hdrs,
                                     method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.headers, resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, exc.read().decode("utf-8")

    def get_json(self, path, headers=None):
        status, _, text = self.request("GET", path, headers=headers)
        return status, json.loads(text), text

    def post_json(self, path, body, headers=None):
        status, hdrs, text = self.request("POST", path, body=body,
                                          headers=headers)
        return status, hdrs, json.loads(text), text


# ------------------------------------------------------------------ settings unit
class TestSettingsUnit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env_path = Path(self.tmp.name) / ".env"

    def tearDown(self):
        self.tmp.cleanup()

    def test_mask_key(self):
        self.assertEqual(blanc_settings.mask_key(""), "")
        self.assertEqual(blanc_settings.mask_key(None), "")
        self.assertEqual(blanc_settings.mask_key("sk-1234567890"), "****7890")
        self.assertEqual(blanc_settings.mask_key("ab"), "****")
        self.assertEqual(blanc_settings.mask_key("abcd"), "****")

    def test_read_write_env_preserves_comments(self):
        self.env_path.write_text(
            "# mera comment\nGEMINI_API_KEY=purani\n\nDUSRI=cheez\n",
            encoding="utf-8")
        blanc_settings.write_env_values(
            self.env_path, {"GEMINI_API_KEY": "nayi-key", "NAYA": "value"})
        text = self.env_path.read_text(encoding="utf-8")
        self.assertIn("# mera comment", text)
        self.assertIn("DUSRI=cheez", text)
        values = blanc_settings.read_env_file(self.env_path)
        self.assertEqual(values["GEMINI_API_KEY"], "nayi-key")
        self.assertEqual(values["NAYA"], "value")

    def test_write_env_creates_missing_file(self):
        deep = Path(self.tmp.name) / "sub" / ".env"
        blanc_settings.write_env_values(deep, {"A": "1"})
        self.assertEqual(blanc_settings.read_env_file(deep), {"A": "1"})

    def test_provider_settings_order_and_masked(self):
        env = {"BLANC_PROVIDERS": "groq,gemini",
               "GEMINI_API_KEY": "gemini-secret-1234",
               "CUSTOM2_NAME": "Mera API",
               "CUSTOM2_BASE_URL": "https://example.com/v1",
               "CUSTOM2_API_KEY": "custom-secret-9876",
               "CUSTOM2_MODEL": "mera-model"}
        providers = blanc_settings.provider_settings(env)
        ids = [p["id"] for p in providers]
        self.assertEqual(ids[:2], ["groq", "gemini"])
        self.assertEqual(set(ids), {"gemini", "groq", "openrouter", "openai",
                                    "nvidia", "custom", "custom2", "custom3"})
        blob = json.dumps(providers)
        self.assertNotIn("gemini-secret-1234", blob)
        self.assertNotIn("custom-secret-9876", blob)
        gemini = next(p for p in providers if p["id"] == "gemini")
        self.assertEqual(gemini["key_masked"], "****1234")
        self.assertTrue(gemini["configured"])
        self.assertFalse(gemini["custom"])
        custom2 = next(p for p in providers if p["id"] == "custom2")
        self.assertEqual(custom2["name"], "Mera API")
        self.assertTrue(custom2["configured"])
        self.assertTrue(custom2["custom"])
        groq = next(p for p in providers if p["id"] == "groq")
        self.assertFalse(groq["configured"])  # key nahi hai

    def test_save_provider_settings_roundtrip(self):
        result = blanc_settings.save_provider_settings(self.env_path, {
            "order": ["custom", "gemini"],
            "providers": {
                "custom": {"name": "Mera Provider",
                           "base_url": "https://api.example.com/v1",
                           "model": "cool-model",
                           "api_key": "custom-key-5555"},
                "gemini": {"model": "gemini-2.5-flash",
                           "api_key": "gemini-key-6666"},
            },
        })
        self.assertEqual([p["id"] for p in result[:2]], ["custom", "gemini"])
        self.assertNotIn("custom-key-5555", json.dumps(result))
        values = blanc_settings.read_env_file(self.env_path)
        self.assertEqual(values["BLANC_PROVIDERS"], "custom,gemini")
        self.assertEqual(values["CUSTOM_API_KEY"], "custom-key-5555")
        self.assertEqual(values["CUSTOM_NAME"], "Mera Provider")
        self.assertEqual(values["GEMINI_API_KEY"], "gemini-key-6666")

        # khaali api_key = purani key rakho
        blanc_settings.save_provider_settings(self.env_path, {
            "providers": {"gemini": {"api_key": "", "model": "naya-model"}}})
        values = blanc_settings.read_env_file(self.env_path)
        self.assertEqual(values["GEMINI_API_KEY"], "gemini-key-6666")
        self.assertEqual(values["GEMINI_MODEL"], "naya-model")

        # __CLEAR__ = key saaf
        result = blanc_settings.save_provider_settings(self.env_path, {
            "providers": {"gemini": {"api_key": "__CLEAR__"}}})
        values = blanc_settings.read_env_file(self.env_path)
        self.assertEqual(values["GEMINI_API_KEY"], "")
        gemini = next(p for p in result if p["id"] == "gemini")
        self.assertFalse(gemini["configured"])

    def test_save_validation(self):
        with self.assertRaises(ValueError):
            blanc_settings.save_provider_settings(
                self.env_path, {"order": ["galat-provider"]})
        with self.assertRaises(ValueError):
            blanc_settings.save_provider_settings(
                self.env_path, {"providers": {"nope": {"api_key": "x"}}})
        with self.assertRaises(ValueError):
            blanc_settings.save_provider_settings(self.env_path, {
                "providers": {"custom": {"base_url": "ftp://example.com",
                                         "model": "m", "api_key": "k"}}})
        with self.assertRaises(ValueError):
            # custom key bina model ke nahi chalegi
            blanc_settings.save_provider_settings(self.env_path, {
                "providers": {"custom": {"base_url": "https://example.com/v1",
                                         "api_key": "some-key-1234"}}})
        # validation fail = kuch save nahi hua
        self.assertFalse(self.env_path.exists())

    def test_test_connection_with_transport(self):
        seen = {}

        def ok_transport(url, headers, data):
            seen["url"] = url
            seen["headers"] = headers
            seen["payload"] = json.loads(data.decode("utf-8"))
            return {"choices": [{"message": {"content": "pong"}}]}

        result = blanc_settings.test_connection(
            {"base_url": "https://example.com/v1/", "model": "m1",
             "api_key": "secret-key-7777"}, transport=ok_transport)
        self.assertTrue(result["ok"])
        self.assertEqual(seen["url"], "https://example.com/v1/chat/completions")
        self.assertEqual(seen["headers"]["Authorization"], "Bearer secret-key-7777")
        self.assertEqual(seen["payload"]["model"], "m1")
        self.assertNotIn("secret-key-7777", result["message"])

        def fail_transport(url, headers, data):
            raise RuntimeError("network gaya, key secret-key-7777 thi")

        result = blanc_settings.test_connection(
            {"base_url": "https://example.com/v1", "model": "m1",
             "api_key": "secret-key-7777"}, transport=fail_transport)
        self.assertFalse(result["ok"])
        self.assertNotIn("secret-key-7777", result["message"])

        result = blanc_settings.test_connection(
            {"base_url": "", "model": "", "api_key": ""},
            transport=ok_transport)
        self.assertFalse(result["ok"])

    def test_connector_status(self):
        status = blanc_settings.connector_status({
            "GMAIL_ADDRESS": "a@b.com", "GMAIL_APP_PASSWORD": "x",
            "GOOGLE_CALENDAR_ICS_URL": "https://example.com/cal.ics",
            "TELEGRAM_BOT_TOKEN": "t",  # allowed id missing -> not ready
        })
        by_id = {c["id"]: c for c in status}
        self.assertEqual(set(by_id), {"gmail", "github", "calendar", "drive",
                                      "docs", "x", "telegram", "whatsapp"})
        self.assertTrue(by_id["gmail"]["configured"])
        self.assertTrue(by_id["calendar"]["configured"])
        self.assertFalse(by_id["github"]["configured"])
        self.assertFalse(by_id["telegram"]["configured"])
        self.assertFalse(by_id["whatsapp"]["configured"])
        for c in status:
            self.assertTrue(c["label"])
            self.assertTrue(c["hint"])


# ------------------------------------------------------------------ webapp
class TestWebApp(ServerCase):
    def test_health_and_page_panels(self):
        character = Path(self.tmp.name) / "char.html"
        character.write_text("<html><body>Mera Character</body></html>",
                             encoding="utf-8")
        self.start(agent_runner=lambda text, mode: "ok",
                   character_path=character)
        status, data, _ = self.get_json("/health")
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ok")

        status, _, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        for needle in ("Chat", "Settings", "Custom API", "Tools", "Memory",
                       "Goals", "Reminders", "Scheduler", "Paper Trading",
                       "Documents", "Connectors", "Doctor", "Backup",
                       "Bug Bounty", 'value="cyber"',
                       'class="character-frame"', "srcdoc=",
                       "Mera Character", "Allow karo", "Mat karo",
                       "@media"):
            self.assertIn(needle, page)

    def test_chat_with_mode(self):
        seen = {}

        def runner(text, mode):
            seen["text"] = text
            seen["mode"] = mode
            return f"jawab: {text} ({mode})"

        self.start(agent_runner=runner)
        status, _, data, _ = self.post_json(
            "/api/chat", {"message": "bug dhundho", "mode": "cyber"})
        self.assertEqual(status, 200)
        self.assertEqual(data["reply"], "jawab: bug dhundho (cyber)")
        self.assertEqual(seen["mode"], "cyber")

    def test_legacy_routes(self):
        memory = FakeMemory()
        self.start(agent_runner=lambda text: "purana jawab", memory=memory)
        status, _, data, _ = self.post_json("/chat", {"message": "hi"})
        self.assertEqual(status, 200)
        self.assertEqual(data["reply"], "purana jawab")

        status, data, _ = self.get_json("/history")
        self.assertEqual(status, 200)
        self.assertEqual(data["history"][0]["content"], "hello bro")

        status, data, _ = self.get_json("/panel")
        self.assertEqual(status, 200)
        self.assertIn("goals", data)
        self.assertIn("reminders", data)

        status, data, _ = self.get_json("/approval")
        self.assertEqual(status, 200)
        self.assertIsNone(data["pending"])

        status, data, _ = self.get_json("/api/history")
        self.assertEqual(len(data["history"]), 2)

    def test_settings_get_masked_and_post_save(self):
        saved = []
        self.start(env={"GEMINI_API_KEY": "gemini-poori-key-1234"},
                   on_settings_saved=lambda providers: saved.append(providers))
        status, data, text = self.get_json("/api/settings")
        self.assertEqual(status, 200)
        self.assertNotIn("gemini-poori-key-1234", text)
        gemini = next(p for p in data["providers"] if p["id"] == "gemini")
        self.assertEqual(gemini["key_masked"], "****1234")

        status, _, data, text = self.post_json("/api/settings", {
            "order": ["custom3", "gemini"],
            "providers": {"custom3": {
                "name": "Teesra", "base_url": "https://example.com/v1",
                "model": "model-x", "api_key": "custom3-key-9999"}},
        })
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertNotIn("custom3-key-9999", text)
        self.assertEqual(len(saved), 1)
        # file me key hai, GET me sirf masked
        self.assertIn("custom3-key-9999",
                      self.env_path.read_text(encoding="utf-8"))
        status, data, text = self.get_json("/api/settings")
        self.assertNotIn("custom3-key-9999", text)
        self.assertEqual(data["order"][:2], ["custom3", "gemini"])
        custom3 = next(p for p in data["providers"] if p["id"] == "custom3")
        self.assertEqual(custom3["key_masked"], "****9999")
        self.assertTrue(custom3["configured"])

    def test_settings_test_with_injected_tester(self):
        self.env_path.write_text("GROQ_API_KEY=saved-groq-key-4321\n",
                                 encoding="utf-8")
        seen = {}

        def tester(provider):
            seen.update(provider)
            return {"ok": True, "message": "chal gaya bro"}

        self.start(settings_tester=tester)
        # api_key khaali -> saved key tester ko jayegi, jawab me nahi ayegi
        status, _, data, text = self.post_json(
            "/api/settings/test", {"id": "groq", "api_key": ""})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(seen["api_key"], "saved-groq-key-4321")
        self.assertNotIn("saved-groq-key-4321", text)

    def test_memory_goals_reminders(self):
        memory = FakeMemory()
        self.start(memory=memory)

        status, data, _ = self.get_json("/api/memory?q=hinglish")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["results"]), 1)

        status, _, data, _ = self.post_json(
            "/api/memory/correct", {"id": 1, "text": "Lavish ko Hinglish bahut pasand hai"})
        self.assertTrue(data["ok"])
        status, data, _ = self.get_json("/api/memory?q=bahut")
        self.assertEqual(len(data["results"]), 1)

        status, _, data, _ = self.post_json("/api/memory/forget", {"id": 1})
        self.assertTrue(data["ok"])
        status, data, _ = self.get_json("/api/memory?q=hinglish")
        self.assertEqual(len(data["results"]), 0)

        status, _, data, _ = self.post_json(
            "/api/goals", {"title": "5000 dollar", "note": "bug bounty se"})
        self.assertTrue(data["ok"])
        goal_id = data["id"]
        status, _, data, _ = self.post_json(
            "/api/goals/progress",
            {"goal_id": goal_id, "note": "pehla bug mila", "count": 1})
        self.assertTrue(data["ok"])
        status, data, _ = self.get_json("/api/goals")
        self.assertEqual(data["goals"][0]["title"], "5000 dollar")
        self.assertEqual(memory.progress[0][1], "pehla bug mila")

        status, _, data, _ = self.post_json(
            "/api/reminders", {"text": "report bhejna hai", "due": "kal 10 baje"})
        self.assertTrue(data["ok"])
        status, data, _ = self.get_json("/api/reminders")
        self.assertEqual(data["reminders"][0]["text"], "report bhejna hai")

    def test_tools_connectors_doctor_trade_scheduler(self):
        tools = FakeTools()
        self.start(tools=tools,
                   env={"GITHUB_TOKEN": "gh-secret"},
                   doctor_fn=lambda: "Doctor: sab ready hai bro")
        status, data, _ = self.get_json("/api/tools")
        self.assertEqual(data["tools"], ["read_file", "web_search", "paper_report"])

        status, data, text = self.get_json("/api/connectors")
        self.assertEqual(status, 200)
        self.assertNotIn("gh-secret", text)
        by_id = {c["id"]: c for c in data["connectors"]}
        self.assertTrue(by_id["github"]["configured"])
        self.assertFalse(by_id["gmail"]["configured"])

        status, data, _ = self.get_json("/api/doctor")
        self.assertIn("sab ready", data["text"])

        status, data, _ = self.get_json("/api/trade")
        self.assertIn("Paper report", data["report"])

        status, data, _ = self.get_json("/api/scheduler")
        self.assertEqual(data["items"][0]["text"], "subah report")

        status, _, data, _ = self.post_json("/api/scheduler", {
            "text": "daily report", "due": "kal 9", "recurrence": "daily",
            "kind": "reminder"})
        self.assertTrue(data["ok"])
        status, _, data, _ = self.post_json(
            "/api/watch", {"url": "https://example.com", "keyword": "price"})
        self.assertTrue(data["ok"])
        self.assertIn(("schedule_task", "daily report", "kal 9", "daily",
                       "reminder"), tools.calls)
        self.assertIn(("add_watch", "https://example.com", "price"),
                      tools.calls)

    def test_documents_and_backup(self):
        tools = FakeTools()
        self.start(tools=tools)
        for kind, extra in (
                ("report", {"content": "# Report"}),
                ("pdf", {"content": "pdf text"}),
                ("csv", {"rows": [["a", "b"], ["1", "2"]]}),
                ("slides", {"slides": [["Title", "body"]]}),
                ("dashboard", {"cards": [["Balance", "100"]]})):
            body = {"kind": kind, "filename": f"file-{kind}",
                    "title": "Mera Doc"}
            body.update(extra)
            status, _, data, _ = self.post_json("/api/documents", body)
            self.assertEqual(status, 200, kind)
            self.assertTrue(data["ok"], kind)
        called = [c[0] for c in tools.calls]
        self.assertEqual(called, ["create_report", "create_pdf", "create_csv",
                                  "create_slides", "create_dashboard"])

        status, _, data, _ = self.post_json(
            "/api/documents", {"kind": "galat"})
        self.assertEqual(status, 400)

        status, _, data, _ = self.post_json(
            "/api/backup/export", {"filename": "mera-backup.json"})
        self.assertTrue(data["ok"])
        self.assertIn(("export_backup", "mera-backup.json"), tools.calls)
        status, _, data, _ = self.post_json(
            "/api/backup/import", {"filename": "mera-backup.json"})
        self.assertTrue(data["ok"])
        self.assertIn(("import_backup", "mera-backup.json"), tools.calls)

    def test_approval_flow(self):
        broker = blanc_webapp.ApprovalBroker()
        self.start(approval_broker=broker)
        result = {}
        worker = threading.Thread(
            target=lambda: result.update(
                approved=broker.request("mail bhejna hai", timeout=10)),
            daemon=True)
        worker.start()
        pending = None
        for _ in range(100):
            status, data, _ = self.get_json("/api/approval")
            if data["pending"]:
                pending = data["pending"]
                break
            threading.Event().wait(0.02)
        self.assertIsNotNone(pending)
        self.assertEqual(pending["description"], "mail bhejna hai")
        status, _, data, _ = self.post_json("/api/approval",
                                            {"approved": True})
        self.assertTrue(data["ok"])
        worker.join(timeout=5)
        self.assertTrue(result["approved"])

    def test_whatsapp_webhook(self):
        bot = FakeWhatsAppBot()
        self.start(whatsapp_bot=bot)
        status, headers, text = self.request(
            "GET", "/webhook/whatsapp?hub.mode=subscribe"
                   "&hub.verify_token=sahi-token&hub.challenge=CHALLENGE123")
        self.assertEqual(status, 200)
        self.assertEqual(text, "CHALLENGE123")
        self.assertIn("text/plain", headers.get("Content-Type", ""))

        status, _, _ = self.request(
            "GET", "/webhook/whatsapp?hub.mode=subscribe"
                   "&hub.verify_token=galat&hub.challenge=CHALLENGE123")
        self.assertEqual(status, 403)

        status, _, text = self.request(
            "POST", "/webhook/whatsapp",
            raw=b'{"entry": []}',
            headers={"Content-Type": "application/json",
                     "X-Hub-Signature-256": "sha256=abc"})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(text)["ok"])
        self.assertEqual(bot.payloads[0][0], b'{"entry": []}')
        self.assertEqual(bot.payloads[0][1], "sha256=abc")

    def test_whatsapp_no_bot_503(self):
        self.start()
        status, _, text = self.request(
            "POST", "/webhook/whatsapp", raw=b"{}",
            headers={"Content-Type": "application/json"})
        self.assertEqual(status, 503)
        self.assertIn("WHATSAPP_TOKEN", text)


class TestPinSecurity(ServerCase):
    def test_non_localhost_without_pin_raises(self):
        with self.assertRaises(ValueError) as ctx:
            blanc_webapp.make_server(host="0.0.0.0", port=0, env={},
                                     env_path=self.env_path)
        self.assertIn("PIN", str(ctx.exception))

    def test_pin_header_login_cookie_and_exemptions(self):
        bot = FakeWhatsAppBot()
        self.start(env={"BLANC_WEB_PIN": "4321"}, whatsapp_bot=bot,
                   agent_runner=lambda text, mode: "secret jawab")

        # bina PIN: page aur API dono 401
        status, _, _ = self.request("GET", "/")
        self.assertEqual(status, 401)
        status, data, _ = self.get_json("/api/settings")
        self.assertEqual(status, 401)
        status, _, data, _ = self.post_json("/api/chat", {"message": "hi"})
        self.assertEqual(status, 401)
        # galat PIN header
        status, _, _ = self.request("GET", "/",
                                    headers={"X-Blanc-Pin": "0000"})
        self.assertEqual(status, 401)
        # sahi PIN header
        status, _, page = self.request("GET", "/",
                                       headers={"X-Blanc-Pin": "4321"})
        self.assertEqual(status, 200)
        self.assertIn("Blanc", page)
        # health aur webhook PIN se bahar
        status, data, _ = self.get_json("/health")
        self.assertEqual(status, 200)
        status, _, text = self.request(
            "GET", "/webhook/whatsapp?hub.mode=subscribe"
                   "&hub.verify_token=sahi-token&hub.challenge=XYZ")
        self.assertEqual(status, 200)
        self.assertEqual(text, "XYZ")
        status, _, text = self.request(
            "POST", "/webhook/whatsapp", raw=b"{}",
            headers={"Content-Type": "application/json"})
        self.assertEqual(status, 200)
        # login: galat PIN 401, sahi PIN cookie deta hai
        status, _, data, _ = self.post_json("/api/login", {"pin": "0000"})
        self.assertEqual(status, 401)
        status, headers, data, _ = self.post_json("/api/login",
                                                  {"pin": "4321"})
        self.assertEqual(status, 200)
        cookie = headers.get("Set-Cookie", "")
        self.assertIn("blanc_pin=4321", cookie)
        status, _, page = self.request(
            "GET", "/", headers={"Cookie": cookie.split(";")[0]})
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
