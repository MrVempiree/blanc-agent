"""Blanc ke tests. Chalao: python -m unittest test_blanc -v"""
import tempfile
import unittest
from pathlib import Path

from blanc import (
    ApprovalGate, BlancAgent, MemoryStore, MockProvider, Provider,
    ProviderChain, Tools, build_providers, is_dangerous_command,
)


class BlancTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.memory = MemoryStore(root / "test.db")
        self.gate = ApprovalGate(approver=lambda desc: False)
        self.tools = Tools(root / "workspace", self.memory, self.gate)

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()


class TestSandbox(BlancTestBase):
    def test_write_and_read_inside_workspace(self):
        result = self.tools.write_file("note.txt", "Radhe Radhe")
        self.assertIn("File written", result)
        self.assertEqual(self.tools.read_file("note.txt"), "Radhe Radhe")

    def test_path_traversal_blocked(self):
        with self.assertRaises(ValueError):
            self.tools.safe_path("../bahar.txt")
        with self.assertRaises(ValueError):
            self.tools.safe_path("../../etc/passwd")

    def test_absolute_path_outside_blocked(self):
        with self.assertRaises(ValueError):
            self.tools.safe_path("/etc/passwd")

    def test_overwrite_needs_approval(self):
        self.tools.write_file("a.txt", "pehla")
        result = self.tools.write_file("a.txt", "doosra")  # gate mana karta hai
        self.assertIn("not overwritten", result)
        self.assertEqual(self.tools.read_file("a.txt"), "pehla")


class TestMemory(BlancTestBase):
    def test_save_and_search_memory(self):
        self.tools.save_memory("Lavish prefers short replies", "preference")
        found = self.tools.search_memory("short replies")
        self.assertIn("prefers short replies", found)

    def test_search_no_match(self):
        self.assertIn("No memory found", self.tools.search_memory("xyz-not-here"))

    def test_goals_and_reminders(self):
        self.tools.add_goal("Bug bounty se container lena", "Feb tak")
        self.assertIn("container", self.tools.list_goals())
        self.tools.add_reminder("Patchstack reply check karna", "2026-12-19 14:00")
        self.assertIn("Patchstack", self.tools.list_reminders())

    def test_conversation_persists(self):
        self.memory.add_conversation("user", "hello bro")
        recent = self.memory.recent_conversation()
        self.assertEqual(recent[-1]["content"], "hello bro")


class TestApprovalGate(BlancTestBase):
    def test_dangerous_command_detection(self):
        self.assertTrue(is_dangerous_command("del file.txt"))
        self.assertTrue(is_dangerous_command("format C:"))
        self.assertTrue(is_dangerous_command("git push origin main"))
        self.assertTrue(is_dangerous_command("shutdown /s"))
        self.assertFalse(is_dangerous_command("python hello.py"))
        self.assertFalse(is_dangerous_command("dir"))

    def test_dangerous_command_blocked_without_approval(self):
        self.tools.write_file("keep.txt", "bachao")
        result = self.tools.run_terminal("del keep.txt")
        self.assertIn("APPROVAL GATE blocked it", result)
        self.assertEqual(self.tools.read_file("keep.txt"), "bachao")

    def test_safe_command_runs(self):
        result = self.tools.run_terminal("python3 -c \"print('blanc-ok')\"" if Path("/usr/bin/python3").exists() else "python -c \"print('blanc-ok')\"")
        self.assertIn("blanc-ok", result)


class FakeProvider(Provider):
    def __init__(self, name, fail=False):
        super().__init__(name, "https://example.invalid", "fake-model", "fake-key")
        self.fail = fail
        self.calls = 0

    def chat(self, messages, tools):
        self.calls += 1
        if self.fail:
            raise RuntimeError("rate limit (nakli)")
        return {"role": "assistant", "content": f"{self.name} se jawab"}


class TestProviderFallback(unittest.TestCase):
    def test_fallback_to_next_provider(self):
        first = FakeProvider("pehla", fail=True)
        second = FakeProvider("doosra")
        chain = ProviderChain([first, second])
        reply = chain.chat([{"role": "user", "content": "hi"}], [])
        self.assertEqual(reply["content"], "doosra se jawab")
        self.assertEqual(chain.last_used, "doosra")
        self.assertEqual(first.calls, 1)

    def test_all_fail_raises(self):
        chain = ProviderChain([FakeProvider("a", fail=True), FakeProvider("b", fail=True)])
        with self.assertRaises(RuntimeError):
            chain.chat([], [])

    def test_build_providers_order_and_keys(self):
        env = {
            "BLANC_PROVIDERS": "groq,gemini,custom",
            "GROQ_API_KEY": "groq-key",
            "GEMINI_API_KEY": "",
            "CUSTOM_BASE_URL": "https://example.com/api",
            "CUSTOM_API_KEY": "custom-key",
            "CUSTOM_MODEL": "my-model",
        }
        providers = build_providers(env)
        self.assertEqual([p.name for p in providers], ["groq", "custom"])
        self.assertEqual(providers[1].model, "my-model")


class TestDemoLoop(BlancTestBase):
    def test_demo_loop_end_to_end(self):
        agent = BlancAgent(MockProvider(), self.tools, self.memory, verbose=False)
        answer = agent.run("demo chalao")
        self.assertIn("Demo complete", answer)
        # file bani, delete gate se ruka isliye file abhi bhi hai
        self.assertIn("I am Blanc", self.tools.read_file("demo-note.txt"))
        # memory save hui
        self.assertIn("prefers short replies", self.tools.search_memory("short replies"))
        # gate log me delete wala action blocked record hai
        self.assertTrue(any(not entry["allowed"] for entry in self.gate.log))


if __name__ == "__main__":
    unittest.main()
