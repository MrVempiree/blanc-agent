"""Safety prompt + bug bounty tools + custom provider integration tests."""
import tempfile
import unittest
from pathlib import Path

import blanc
from blanc import ApprovalGate, BlancAgent, MemoryStore, Tools


class SafetyPromptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.memory = MemoryStore(base / "t.db")
        self.tools = Tools(base / "ws", self.memory,
                           ApprovalGate(approver=lambda d: False), env={})

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()

    def test_safety_prompt_in_every_mode(self):
        for mode in blanc.MODES:
            agent = BlancAgent(blanc.MockProvider(), self.tools, self.memory, mode=mode)
            prompt = agent.system_prompt()
            self.assertIn("NOT uncensored", prompt, mode)
            self.assertIn("malware", prompt, mode)
            self.assertIn("prompt injection", prompt, mode)
            self.assertIn("approval", prompt.lower(), mode)

    def test_cyber_prompt_lavish_method(self):
        agent = BlancAgent(blanc.MockProvider(), self.tools, self.memory, mode="cyber")
        prompt = agent.system_prompt()
        for needle in ("Medium/High/Critical", "profiler", "Shopify",
                       "government/IIT", "bb_check_duplicate", "PayPal or crypto",
                       "Anti-spam"):
            self.assertIn(needle, prompt)

    def test_custom2_custom3_providers(self):
        env = {
            "BLANC_PROVIDERS": "custom2,custom3,gemini",
            "CUSTOM2_NAME": "MeraModel", "CUSTOM2_BASE_URL": "https://a.example/v1",
            "CUSTOM2_API_KEY": "key-a", "CUSTOM2_MODEL": "model-a",
            "CUSTOM3_BASE_URL": "https://b.example/v1",
            "CUSTOM3_API_KEY": "key-b", "CUSTOM3_MODEL": "model-b",
            "GEMINI_API_KEY": "key-g",
        }
        providers = blanc.build_providers(env)
        self.assertEqual([p.name for p in providers], ["MeraModel", "custom3", "gemini"])
        self.assertEqual(providers[0].model, "model-a")


class BugBountyToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.memory = MemoryStore(base / "t.db")
        self.workspace = base / "ws"
        self.env = {"GMAIL_ADDRESS": "lavish@example.com",
                    "GMAIL_APP_PASSWORD": "app-pass"}

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()

    def _tools(self, approver):
        return Tools(self.workspace, self.memory,
                     ApprovalGate(approver=approver), env=dict(self.env))

    def test_duplicate_tracker_via_tools(self):
        tools = self._tools(lambda d: False)
        self.assertIn("has not been reported before", tools.bb_check_duplicate("example.com"))
        tools.bb_add_reported("https://www.Example.com/path", contact="security@example.com",
                              bug_type="XSS", severity="High")
        self.assertIn("DUPLICATE", tools.bb_check_duplicate("example.com"))
        self.assertIn("example.com", tools.bb_list_reported())

    def test_report_draft_and_low_rejected(self):
        tools = self._tools(lambda d: False)
        draft = tools.bb_report_draft(
            "Reflected XSS", "High", "https://example.com/search?q=",
            "Script chal jata hai", "q=<script> proof", "Session chori ho sakta hai",
            "Output encode karo")
        self.assertTrue(draft.startswith(
            "Hello team, I am an independent security researcher"))
        self.assertIn("PayPal or crypto", draft)
        self.assertIn("GitHub: https://github.com/MrVempiree", draft)
        low = tools.bb_report_draft("Clickjacking", "Low", "https://example.com",
                                    "x", "y", "z", "fix")
        self.assertIn("not created", low)

    def test_send_report_blocked_without_approval(self):
        tools = self._tools(lambda d: False)
        draft = tools.bb_report_draft(
            "IDOR", "Critical", "https://example.com/api/user/1",
            "Doosre ka data dikhta hai", "id badlo", "Privacy khatam", "Auth check lagao")
        out = tools.bb_send_report("security@example.com",
                                   "Security issue on your website", draft,
                                   domain="example.com")
        self.assertIn("Approval not granted", out)

    def test_send_report_duplicate_blocked_before_gate(self):
        calls = []
        tools = self._tools(lambda d: calls.append(d) or True)
        tools.bb_add_reported("example.com", contact="security@example.com")
        draft = tools.bb_report_draft(
            "IDOR", "High", "https://example.com/api/user/1",
            "data dikhta hai", "id badlo", "privacy", "auth lagao")
        out = tools.bb_send_report("security@example.com", "Security issue",
                                   draft, domain="example.com")
        self.assertIn("DUPLICATE", out)
        self.assertEqual(calls, [])

    def test_recon_requires_authorization(self):
        tools = self._tools(lambda d: False)
        out = tools.bb_recon("example.com", confirmed_authorized=False)
        self.assertTrue(out)
        self.assertNotIn("security headers", out.lower().replace("missing", ""))

    def test_hunt_log_via_tools(self):
        tools = self._tools(lambda d: False)
        tools.bb_log_hunt("example.com", "headers, JS, API", "koi confirmed bug nahi")
        self.assertIn("example.com", tools.bb_list_hunts())


if __name__ == "__main__":
    unittest.main()
