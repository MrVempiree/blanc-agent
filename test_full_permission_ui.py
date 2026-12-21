"""Full Permission Mode + end-to-end integration ke tests.

- Normal mode: gate poochhta hai. Full mode: auto-approve + audit log.
- Hard lines dono mode me: disk format/wipe, govt/IIT, Shopify, real
  trading, secret file me likhna.
- E2E: web chat -> tool call -> memory, scheduler, documents, bug
  bounty draft, connector call (local nakli API), full-permission
  auto-approve path web toggle se.
Sab temp dir me, bahar network nahi (custom API localhost par hai).
Chalao: python -m unittest test_full_permission_ui -v
"""

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import blanc
import blanc_webapp
from test_connectors_web import FakeCustomAPI
from http.server import ThreadingHTTPServer


class GateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.audit = self.base / "workspace" / "audit_log.jsonl"
        self.asked = []

    def tearDown(self):
        self.tmp.cleanup()

    def gate(self, env=None, approver_result=False):
        def approver(description):
            self.asked.append(description)
            return approver_result
        return blanc.ApprovalGate(
            approver=approver, env=env if env is not None else {},
                                  audit_path=self.audit)

    def audit_entries(self):
        if not self.audit.exists():
            return []
        return [json.loads(line) for line in
                self.audit.read_text(encoding="utf-8").splitlines() if line]

    def test_normal_mode_asks(self):
        gate = self.gate()
        self.assertFalse(gate.full_permission_enabled())
        self.assertFalse(gate.request("Mail bhejna hai: a@example.com"))
        self.assertEqual(len(self.asked), 1)
        entries = self.audit_entries()
        self.assertEqual(entries[-1]["decision"], "denied")
        self.assertEqual(entries[-1]["mode"], "normal")

    def test_full_mode_auto_approves_and_audits(self):
        gate = self.gate(env={"BLANC_FULL_PERMISSION": "1"})
        self.assertTrue(gate.full_permission_enabled())
        self.assertTrue(gate.request("Mail bhejna hai: a@example.com"))
        self.assertTrue(gate.request("X par post karna hai"))
        self.assertEqual(self.asked, [], "full mode me poochhna nahi chahiye")
        entries = self.audit_entries()
        self.assertEqual([e["decision"] for e in entries],
                         ["auto_approved", "auto_approved"])
        self.assertTrue(all(e["mode"] == "full_permission" for e in entries))
        self.assertIn("Mail bhejna", entries[0]["action"])

    def test_toggle_set_full_permission(self):
        env = {}
        gate = self.gate(env=env)
        gate.set_full_permission(True)
        self.assertEqual(env["BLANC_FULL_PERMISSION"], "1")
        self.assertTrue(gate.request("Connector write: issue banana"))
        gate.set_full_permission(False)
        self.assertFalse(gate.request("Connector write: issue banana"))
        self.assertEqual(len(self.asked), 1)

    def test_hard_block_both_modes(self):
        for env in ({}, {"BLANC_FULL_PERMISSION": "1"}):
            gate = self.gate(env=env, approver_result=True)
            self.assertFalse(
                gate.request("Dangerous terminal command chalana: format C:"),
                env)
            self.assertFalse(
                gate.request("Terminal command: rm -rf /"), env)
            self.assertFalse(
                gate.request("Terminal command: diskpart"), env)
        entries = self.audit_entries()
        self.assertTrue(all(e["decision"] == "hard_blocked" for e in entries))

    def test_audit_scrubs_secret(self):
        gate = self.gate(env={"BLANC_FULL_PERMISSION": "1",
                              "GITHUB_TOKEN": "ghp_auditsecret123"})
        gate.request("Command chalana: curl -H ghp_auditsecret123 example.com")
        text = self.audit.read_text(encoding="utf-8")
        self.assertNotIn("ghp_auditsecret123", text)
        self.assertIn("****", text)


class HardLinesToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.memory = blanc.MemoryStore(self.base / "test.db")
        self.audit = self.base / "workspace" / "audit_log.jsonl"

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()

    def tools(self, full=False, env_extra=None):
        env = {"BLANC_FULL_PERMISSION": "1" if full else "0"}
        env.update(env_extra or {})
        gate = blanc.ApprovalGate(approver=lambda d: False, env=env,
                                  audit_path=self.audit)
        return blanc.Tools(self.base / "ws", self.memory, gate, env=env,
                           custom_store_path=self.base / "custom.json")

    def test_terminal_hard_block_full_mode(self):
        tools = self.tools(full=True)
        out = tools.run_terminal("format C: /fs:ntfs")
        self.assertIn("HARD BLOCK", out)
        out = tools.run_terminal("rm -rf /")
        self.assertIn("HARD BLOCK", out)

    def test_terminal_dangerous_normal_blocked_full_allowed(self):
        tools = self.tools(full=False)
        target = self.base / "ws" / "mitana-hai"
        target.mkdir(parents=True)
        out = tools.run_terminal("rm -rf mitana-hai")
        self.assertIn("APPROVAL GATE", out)
        self.assertTrue(target.exists())
        tools_full = self.tools(full=True)
        out = tools_full.run_terminal("rm -rf mitana-hai")
        self.assertIn("Exit code: 0", out)
        self.assertFalse(target.exists())
        entries = [json.loads(line) for line in
                   self.audit.read_text(encoding="utf-8").splitlines()]
        self.assertTrue(any(e["decision"] == "auto_approved"
                            for e in entries))

    def test_write_file_secret_blocked_both_modes(self):
        for full in (False, True):
            tools = self.tools(full=full,
                               env_extra={"GITHUB_TOKEN": "ghp_filesecret9999"})
            out = tools.write_file("note.txt", "token hai ghp_filesecret9999")
            self.assertIn("HARD BLOCK", out)
            self.assertFalse((self.base / "ws" / "note.txt").exists())

    def test_real_trade_and_bb_hard_lines(self):
        tools = self.tools(full=True)
        self.assertIn("paper", tools.real_trade("BTC", "1000").lower())
        self.assertIn("blocked", tools.bb_recon(
            "example.gov.in", confirmed_authorized=True).lower())
        self.assertIn("blocked", tools.bb_recon(
            "shop.myshopify.com", confirmed_authorized=True).lower())
        out = tools.bb_send_report(
            "a@example.com", "Security vulnerability report",
            "Hello team, I am an independent security researcher and I "
            "found a security vulnerability on your website\n"
            "Payment by PayPal or crypto.\n"
            "GitHub: https://github.com/MrVempiree",
            domain="shop.myshopify.com")
        self.assertIn("HARD BLOCK", out)


class ScriptedBrain:
    """Pehle save_memory tool call, phir seedha jawab — e2e ke liye."""

    def __init__(self):
        self.calls = 0

    def chat(self, messages, tools):
        self.calls += 1
        if self.calls == 1:
            return {"content": None, "tool_calls": [{
                "id": "call1",
                "function": {"name": "save_memory",
                             "arguments": json.dumps(
                                 {"text": "Lavish ko Hinglish pasand hai",
                                  "category": "preference"})},
            }]}
        return {"content": "Yaad kar liya bro.", "tool_calls": []}


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.env_path = self.base / ".env"
        self.env_path.write_text("", encoding="utf-8")
        self.audit = self.base / "workspace" / "audit_log.jsonl"
        self.memory = blanc.MemoryStore(self.base / "test.db")
        self.env = {}
        self.gate = blanc.ApprovalGate(
            approver=lambda d: False, env=self.env, audit_path=self.audit)
        self.tools = blanc.Tools(
            self.base / "ws", self.memory, self.gate, env=self.env,
            custom_store_path=self.base / "custom.json")
        self.agent = blanc.BlancAgent(
            ScriptedBrain(), self.tools, self.memory, verbose=False)
        self.server = blanc_webapp.make_server(
            host="127.0.0.1", port=0,
            agent_runner=lambda text, mode=None: self.agent.run(text),
            tools=self.tools, memory=self.memory, env=self.env,
            env_path=str(self.env_path),
            custom_store_path=str(self.base / "custom.json"),
            audit_path=str(self.audit))
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.api_server = ThreadingHTTPServer(("127.0.0.1", 0), FakeCustomAPI)
        threading.Thread(target=self.api_server.serve_forever,
                         daemon=True).start()
        self.api_base = f"http://127.0.0.1:{self.api_server.server_address[1]}/v1"
        FakeCustomAPI.calls = []

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.api_server.shutdown()
        self.api_server.server_close()
        self.memory.close()
        self.tmp.cleanup()

    def request(self, method, path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            self.base_url + path, data=data, method=method,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")

    def test_web_chat_tool_call_memory(self):
        status, data = self.request("POST", "/api/chat", {
            "message": "yaad rakho mujhe Hinglish pasand hai", "mode": "normal"})
        self.assertEqual(status, 200)
        self.assertIn("Yaad kar liya", data["reply"])
        status, data = self.request("GET", "/api/memory?q=Hinglish")
        self.assertEqual(status, 200)
        texts = [item.get("text", "") for item in data["results"]]
        self.assertTrue(any("Hinglish pasand" in t for t in texts), texts)
        status, data = self.request("GET", "/api/history")
        self.assertTrue(any("yaad rakho" in item["content"]
                            for item in data["history"]))

    def test_scheduler_and_documents_via_web(self):
        status, data = self.request("POST", "/api/scheduler", {
            "text": "bug bounty check", "due": "2026-12-20 10:00",
            "recurrence": "daily", "kind": "reminder"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        status, data = self.request("GET", "/api/scheduler")
        self.assertIn("bug bounty", json.dumps(data))
        status, data = self.request("POST", "/api/documents", {
            "kind": "report", "filename": "e2e-report",
            "title": "E2E Report", "content": "# Hello\n\nSab chal raha hai."})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        made = list((self.base / "ws").rglob("e2e-report*"))
        self.assertTrue(made, "report file workspace me banni chahiye")

    def test_bug_bounty_draft_format(self):
        draft = self.tools.bb_report_draft(
            "Reflected XSS", "High", "https://example.com/search?q=",
            "Search box script chala deta hai", "q=<script> wala proof",
            "User ka session chori ho sakta hai", "Output encode karo")
        self.assertIn(
            "Hello team, I am an independent security researcher", draft)
        self.assertIn("PayPal or crypto", draft)
        self.assertIn("https://github.com/MrVempiree", draft)

    def test_connector_call_via_agent_tool(self):
        import blanc_catalog
        created = blanc_catalog.add_custom_connector(
            str(self.base / "custom.json"), {
                "name": "E2E API", "base_url": self.api_base,
                "auth_type": "api_key", "header_name": "X-API-Key",
                "secret": "e2e-secret-111", "username": "",
                "endpoints": [
                    {"name": "orders_list", "method": "GET",
                     "path": "/orders", "description": "list"},
                    {"name": "order_banao", "method": "POST",
                     "path": "/orders", "description": "banao"},
                ]})
        cid = created["id"]
        out = self.tools.connector_call(cid, "orders_list")
        self.assertIn("orders", out)
        # write: normal mode me approver mana karta hai, call nahi jayegi
        before = len(FakeCustomAPI.calls)
        out = self.tools.connector_call(cid, "order_banao",
                                        body={"item": "kurta"})
        self.assertIn("Approval nahi mila", out)
        self.assertEqual(len(FakeCustomAPI.calls), before)

    def test_full_permission_web_toggle_auto_approve_path(self):
        # pehle band hai
        status, data = self.request("GET", "/api/full-permission")
        self.assertFalse(data["enabled"])
        # file banao, overwrite normal mode me approval mangega (mana hai)
        self.tools.write_file("note.txt", "pehla")
        out = self.tools.write_file("note.txt", "dusra")
        self.assertIn("Approval nahi mila", out)
        # web se on karo
        status, data = self.request("POST", "/api/full-permission",
                                    {"enabled": True})
        self.assertTrue(data["ok"])
        self.assertIn("BLANC_FULL_PERMISSION=1",
                      self.env_path.read_text(encoding="utf-8"))
        status, data = self.request("GET", "/api/full-permission")
        self.assertTrue(data["enabled"])
        # ab overwrite bina poochhe hoga + audit API me dikhega
        out = self.tools.write_file("note.txt", "dusra")
        self.assertIn("File likh di", out)
        status, data = self.request("GET", "/api/audit?limit=10")
        decisions = [e["decision"] for e in data["entries"]]
        self.assertIn("auto_approved", decisions)
        # band karo, wapas approval wala raasta
        self.request("POST", "/api/full-permission", {"enabled": False})
        out = self.tools.write_file("note.txt", "teesra")
        self.assertIn("Approval nahi mila", out)


class AuthorizedSecurityPromptTests(unittest.TestCase):
    """Authorized bug bounty allowed, illegal target blocked — prompt me saaf ho."""

    def test_base_prompt_allows_authorized_payload_poc(self):
        prompt = blanc.BASE_PROMPT
        self.assertIn("AUTHORIZED SECURITY RESEARCH", prompt)
        self.assertIn("payload/PoC/recon dena mana NAHI hai", prompt)
        for word in ("XSS", "SQLi", "SSRF", "IDOR", "PoC code", "recon",
                     "fuzzing", "bina lecture"):
            self.assertIn(word, prompt)
        # illegal side bhi saaf blocked rahe
        for word in ("malware", "shell upload", "credential chori",
                     "data exfiltration", "Shopify"):
            self.assertIn(word, prompt)

    def test_cyber_mode_prompt_distinction(self):
        cyber = blanc.MODES["cyber"]
        self.assertIn("AUTHORIZED KAAM ME MANA MAT KAR", cyber)
        self.assertIn("payloads", cyber)
        self.assertIn("PoC code", cyber)
        self.assertIn("bina lecture", cyber)
        self.assertIn("government/IIT bina written permission", cyber)
        self.assertIn("Shopify kabhi nahi", cyber)

    def test_cyber_playbook_distinction(self):
        playbook = (Path(__file__).parent / "playbooks" / "cyber.md").read_text(
            encoding="utf-8")
        self.assertIn("mana mat karo, lecture mat do", playbook)
        self.assertIn("test payloads", playbook)
        self.assertIn("PoC code", playbook)
        self.assertIn("authorized testing + report/fix = allowed", playbook)
        self.assertIn("data exfiltration", playbook)
        self.assertIn("Government/IIT bina written permission", playbook)

    def test_agent_system_prompt_cyber_includes_playbook(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            memory = blanc.MemoryStore(base / "test.db")
            try:
                tools = blanc.Tools(
                    base / "ws", memory,
                    blanc.ApprovalGate(approver=lambda d: False), env={})
                agent = blanc.BlancAgent(
                    blanc.MockProvider(), tools, memory, mode="cyber",
                    verbose=False)
                prompt = agent.system_prompt()
                self.assertIn("payload/PoC/recon dena mana NAHI hai", prompt)
                self.assertIn("mana mat karo, lecture mat do", prompt)
            finally:
                memory.close()


if __name__ == "__main__":
    unittest.main()
