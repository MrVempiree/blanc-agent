"""Final integration tests - naye tools blanc.py me sahi jude hain ya nahi."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import blanc
from blanc import ApprovalGate, MemoryStore, Tools, TOOL_SCHEMAS


class FinalIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.memory = MemoryStore(base / "test.db")
        self.workspace = base / "workspace"
        self.tools = Tools(self.workspace, self.memory,
                           ApprovalGate(approver=lambda d: False), env={})

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()

    def test_every_schema_has_tool_method(self):
        for schema in TOOL_SCHEMAS:
            name = schema["function"]["name"]
            self.assertTrue(callable(getattr(self.tools, name, None)), name)

    def test_real_trade_hard_blocked(self):
        out = self.tools.real_trade("BTC", "1000")
        self.assertIn("paper", out.lower())

    def test_paper_report_offline(self):
        # Report bina price fetch ke bhi banna chahiye (koi holding nahi hai).
        out = self.tools.paper_report()
        self.assertIn("1,00,000", out.replace(",", ",").replace("100000", "1,00,000")
                      if "100000" in out else out)

    def test_backup_export_import_approval(self):
        self.memory.save_memory("Lavish ko Hinglish pasand hai")
        out = self.tools.export_backup()
        self.assertIn("Backup ban gaya", out)
        # Approval gate mana karta hai - import nahi hona chahiye.
        out2 = self.tools.import_backup()
        self.assertIn("Approval nahi mila", out2)

    def test_google_login_missing_setup_message(self):
        out = self.tools.google_login()
        self.assertIn("GOOGLE_CLIENT_ID", out)

    def test_calendar_create_event_without_setup_no_crash(self):
        out = self.tools.calendar_create_event(
            "Test", "2026-12-20T14:00:00+05:30", "2026-12-20T15:00:00+05:30")
        self.assertIsInstance(out, str)
        self.assertTrue(out)

    def test_telegram_missing_config_returns_1(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch.object(blanc, "load_env", return_value={}):
                self.assertEqual(blanc.run_telegram(), 1)

    def test_doctor_cli_no_secret_leak(self):
        secret = "super-secret-value-12345"
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": secret}, clear=False):
            with mock.patch.object(blanc, "load_env", return_value={}):
                import io
                from contextlib import redirect_stdout
                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(blanc.run_doctor(), 0)
                self.assertNotIn(secret, buf.getvalue())


if __name__ == "__main__":
    unittest.main()
