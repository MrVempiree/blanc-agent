"""Terminal build tests: slash commands, sessions, diff preview, gate,
brake, mail cap, specialists, self-healing, wizard env write, no web/logo.
Run: python -m unittest test_terminal -v"""
import io
import tempfile
import unittest
from pathlib import Path

import blanc_gate
import blanc_selfheal
import blanc_specialists
import blanc_terminal
from blanc import ApprovalGate, MemoryStore, Tools

BASE = Path(__file__).resolve().parent


class TestNoWebNoLogo(unittest.TestCase):
    def test_no_web_or_character_files(self):
        for name in ("blanc_webapp.py", "blanc_ui.py", "blanc_telegram.py",
                     "blanc_whatsapp.py", "blanc_voice.py", "assets"):
            self.assertFalse((BASE / name).exists(), name)

    def test_no_web_flags_in_cli(self):
        src = (BASE / "blanc.py").read_text(encoding="utf-8")
        self.assertNotIn('"--ui"', src)
        self.assertNotIn("run_ui", src)
        self.assertNotIn("blanc-character", src.lower())


class TestGateBrakeCap(unittest.TestCase):
    def test_scope_lock_out_wins(self):
        lock = blanc_gate.ScopeLock(["*.example.com", "example.com"],
                                    ["admin.example.com"])
        self.assertTrue(lock.allowed("api.example.com"))
        self.assertTrue(lock.allowed("example.com"))
        self.assertFalse(lock.allowed("admin.example.com"))
        self.assertFalse(lock.allowed("other.com"))

    def test_seven_question_gate(self):
        full = {q: True for q in blanc_gate.GATE_QUESTIONS}
        self.assertTrue(blanc_gate.seven_question_gate(full)["passed"])
        full["impact_proven"] = False
        result = blanc_gate.seven_question_gate(full)
        self.assertTrue(result["killed"])
        self.assertFalse(blanc_gate.seven_question_gate({"a": True})["passed"])

    def test_dedupe_minimum_three(self):
        self.assertFalse(blanc_gate.dedupe_ok(["a", "b"])["ok"])
        self.assertTrue(blanc_gate.dedupe_ok(["a", "b", "c"])["ok"])

    def test_validity_brake(self):
        brake = blanc_gate.ValidityBrake()
        for outcome in ("valid", "valid", "duplicate", "na", "duplicate"):
            status = brake.record(outcome)
        self.assertTrue(status["tripped"])
        self.assertFalse(brake.operator_review()["tripped"])

    def test_mail_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            cap = blanc_gate.MailCap(Path(tmp) / "cap.json")
            cap.record_sent(150)
            self.assertTrue(cap.status()["blocked"])
            self.assertEqual(cap.status()["remaining"], 0)


class TestSpecialists(unittest.TestCase):
    def test_ten_specialists(self):
        self.assertEqual(len(blanc_specialists.SPECIALISTS), 10)

    def test_big_task_auto_helpers(self):
        helpers = blanc_specialists.plan_helpers(
            "Deep research and compare all options, then write a full report")
        self.assertEqual(helpers[0], "planner")
        self.assertEqual(helpers[-1], "reviewer")

    def test_small_task_direct(self):
        self.assertEqual(blanc_specialists.plan_helpers("hi"), [])


class TestSession(unittest.TestCase):
    def test_save_resume_compact(self):
        with tempfile.TemporaryDirectory() as tmp:
            sess = blanc_terminal.Session(folder=tmp, session_id="s1")
            for i in range(10):
                sess.add("user", f"message {i}")
            loaded = blanc_terminal.Session.load(Path(tmp) / "s1.json")
            self.assertEqual(len(loaded.messages), 10)
            self.assertIn("Compacted", loaded.compact(keep=4))
            self.assertEqual(len(loaded.messages), 5)


class TestDiffPreview(unittest.TestCase):
    def test_diff_preview_and_overwrite_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            memory = MemoryStore(root / "t.db")
            previews = []
            gate = ApprovalGate(approver=lambda desc: False)
            tools = Tools(root / "ws", memory, gate)
            tools.preview_hook = lambda path, diff: previews.append(diff)
            self.assertIn("File written", tools.write_file("a.txt", "one\n"))
            result = tools.write_file("a.txt", "two\n")
            self.assertIn("not overwritten", result)  # approval denied
            self.assertTrue(any("+two" in d for d in previews))
            memory.close()


class TestSelfHeal(unittest.TestCase):
    def test_health_and_guarded_patch(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "workspace").mkdir()
            target = base / "mod.py"
            target.write_text("X = 1  # approval gate\n", encoding="utf-8")
            bad = blanc_selfheal.guarded_patch("mod.py", "X = 2\n", base_dir=base)
            self.assertFalse(bad["ok"])  # protected text removal rejected
            good = blanc_selfheal.guarded_patch(
                "mod.py", "X = 2  # approval gate\n", base_dir=base)
            self.assertTrue(good["ok"])
            broken = blanc_selfheal.guarded_patch(
                "mod.py", "def broken(:  # approval gate\n", base_dir=base)
            self.assertFalse(broken["ok"])  # tests fail -> rollback
            self.assertIn("X = 2", target.read_text(encoding="utf-8"))
            outside = blanc_selfheal.guarded_patch("../evil.py", "X=1", base_dir=base)
            self.assertFalse(outside["ok"])


class TestWizardEnv(unittest.TestCase):
    def test_write_env_key_preserves_and_masks(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text("OTHER=keep\nGEMINI_API_KEY=old\n", encoding="utf-8")
            blanc_terminal.write_env_key(env, {"GEMINI_API_KEY": "newkey1234"})
            text = env.read_text(encoding="utf-8")
            self.assertIn("OTHER=keep", text)
            self.assertIn("GEMINI_API_KEY=newkey1234", text)
            self.assertNotIn("old", text)


class TestTerminalCommands(unittest.TestCase):
    def test_slash_commands_demo(self):
        out = io.StringIO()
        term = blanc_terminal.Terminal(demo=True, out=out,
                                       input_fn=lambda prompt="": "1")
        for cmd in ("/help", "/agents", "/tools", "/bugbounty", "/context",
                    "/mode dev", "/mode wrong", "/permission", "/voice",
                    "/trade", "/goals", "/unknown"):
            self.assertTrue(term.handle_command(cmd), cmd)
        self.assertFalse(term.handle_command("plain task"))
        text = out.getvalue()
        self.assertIn("10 specialist", text.lower().replace("the 10", "10"))
        self.assertIn("Mail cap today", text)
        term.memory.close()


if __name__ == "__main__":
    unittest.main()
