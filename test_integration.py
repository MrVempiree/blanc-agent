"""Blanc integration tests - naye tools core se jude hain ya nahi.
Chalao: python -m unittest test_integration -v
"""
import tempfile
import unittest
from pathlib import Path

import blanc
from blanc import ApprovalGate, BlancAgent, MemoryStore, Tools, TOOL_SCHEMAS


class IntegrationBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.memory = MemoryStore(root / "test.db")
        self.gate = ApprovalGate(approver=lambda desc: False)
        self.tools = Tools(root / "workspace", self.memory, self.gate, env={})

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()


class TestToolRegistry(IntegrationBase):
    def test_every_schema_has_method(self):
        for schema in TOOL_SCHEMAS:
            name = schema["function"]["name"]
            self.assertTrue(callable(getattr(self.tools, name, None)), f"tool missing: {name}")

    def test_tool_count_grew(self):
        self.assertGreaterEqual(len(TOOL_SCHEMAS), 40)


class TestMemoryCorrection(IntegrationBase):
    def test_forget_and_correct(self):
        self.tools.save_memory("Lavish ko chai pasand hai", "preference")
        found = self.memory.search_memory("chai")
        mid = found[0]["id"]
        self.assertIn("corrected", self.tools.correct_memory(mid, "Lavish ko coffee pasand hai"))
        self.assertIn("coffee", self.tools.search_memory("coffee"))
        self.assertIn("forgotten", self.tools.forget_memory(mid))
        self.assertIn("No memory found", self.tools.search_memory("coffee"))

    def test_forget_missing_id(self):
        self.assertIn("not found", self.tools.forget_memory(9999))


class TestGoalProgress(IntegrationBase):
    def test_progress_shows_in_goals(self):
        self.tools.add_goal("Bug bounty se container", "Feb tak")
        gid = self.memory.list_goals()[0]["id"]
        self.tools.add_goal_progress(gid, "10 report bheje", count=10)
        self.tools.add_goal_progress(gid, "5 aur bheje", count=5)
        listing = self.tools.list_goals()
        self.assertIn("progress entries: 2", listing)
        self.assertIn("total count: 15", listing)
        self.assertIn("5 aur bheje", listing)


class TestConnectorsGracefulWithoutKeys(IntegrationBase):
    """Bina key ke connector crash nahi kare, setup bataye."""

    def test_gmail_without_keys(self):
        result = self.tools.gmail_search("hello")
        self.assertIsInstance(result, str)
        self.assertTrue(len(result) > 10)

    def test_github_without_token(self):
        result = self.tools.github_profile()
        self.assertIsInstance(result, str)
        self.assertTrue(len(result) > 10)

    def test_x_post_without_keys_or_approval(self):
        result = self.tools.x_post("Radhe Radhe")
        self.assertIsInstance(result, str)

    def test_drive_status_honest(self):
        result = self.tools.drive_status()
        self.assertIsInstance(result, str)
        self.assertTrue(len(result) > 10)


class TestSchedulerTools(IntegrationBase):
    def test_schedule_and_list(self):
        result = self.tools.schedule_task("Subah report", "2026-12-19 08:00", recurrence="daily", kind="report")
        self.assertIn("Scheduled task saved", result)
        self.assertIn("Subah report", self.tools.list_scheduled())

    def test_add_watch(self):
        result = self.tools.add_watch("https://example.com", "price")
        self.assertIn("Watch set", result)


class TestDocumentTools(IntegrationBase):
    def test_create_report_and_pdf(self):
        result = self.tools.create_report("report.html", "Test Report", "# Heading\n\n**bold** baat")
        self.assertIn("created", result)
        self.assertTrue((self.tools.workspace / "report.html").exists())
        result = self.tools.create_pdf("report.pdf", "Test", "Radhe Radhe bro")
        self.assertIn("created", result)
        data = (self.tools.workspace / "report.pdf").read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))

    def test_create_csv_slides_dashboard(self):
        self.assertIn("CSV created", self.tools.create_csv("data.csv", [["naam", "count"], ["bug", "5"]]))
        self.assertIn("Slides created", self.tools.create_slides("deck.html", "Deck", [["Pehli", "baat"]]))
        self.assertIn("Dashboard created", self.tools.create_dashboard("dash.html", "Dash", [["Bugs", "5"]]))


class TestRestrictedSubagent(IntegrationBase):
    def test_disallowed_tool_blocked(self):
        class FakeBrain:
            def chat(self, messages, tools):
                return {"role": "assistant", "content": "ok"}

        agent = BlancAgent(FakeBrain(), self.tools, self.memory, verbose=False,
                           allowed_tools=["read_file"])
        self.assertIn("not allowed", agent.execute_tool("gmail_send", {"to": "a@b.c", "subject": "x", "body": "y"}))
        schemas = [t["function"]["name"] for t in agent.tool_schemas()]
        self.assertEqual(schemas, ["read_file"])


class TestPlaybookPrompt(IntegrationBase):
    def test_cyber_prompt_has_playbook(self):
        class FakeBrain:
            def chat(self, messages, tools):
                return {"role": "assistant", "content": "ok"}

        agent = BlancAgent(FakeBrain(), self.tools, self.memory, mode="cyber", verbose=False)
        prompt = agent.system_prompt()
        if blanc.blanc_playbooks is not None:
            self.assertIn("PLAYBOOK", prompt)


if __name__ == "__main__":
    unittest.main()
