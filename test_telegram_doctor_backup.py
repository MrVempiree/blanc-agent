#!/usr/bin/env python3
"""blanc_telegram + blanc_doctor + blanc_backup ke tests.

Chalao: python -m unittest test_telegram_doctor_backup -v
Koi network nahi lagta - Telegram ke liye fake transport hai.
"""
import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import blanc_backup
import blanc_doctor
import blanc_telegram

ALLOWED_ID = 111222333
ENV = {"TELEGRAM_BOT_TOKEN": "fake-token-123",
       "TELEGRAM_ALLOWED_USER_ID": str(ALLOWED_ID)}


class FakeTransport:
    """Scripted Telegram API. getUpdates par queue wale batches deta hai."""

    def __init__(self, batches=None):
        self.batches = list(batches or [])
        self.calls = []  # (method, params)

    def __call__(self, method, params):
        self.calls.append((method, params))
        if method == "getUpdates":
            if self.batches:
                return {"ok": True, "result": self.batches.pop(0)}
            return {"ok": True, "result": []}
        if method == "sendMessage":
            return {"ok": True, "result": {"message_id": len(self.calls)}}
        return {"ok": True, "result": True}

    def sent_texts(self):
        return [p["text"] for m, p in self.calls if m == "sendMessage"]

    def methods(self):
        return [m for m, _ in self.calls]


def message_update(update_id, user_id, text):
    return {"update_id": update_id,
            "message": {"message_id": update_id, "text": text,
                        "from": {"id": user_id},
                        "chat": {"id": user_id}}}


def callback_update(update_id, user_id, data):
    return {"update_id": update_id,
            "callback_query": {"id": f"cb{update_id}", "data": data,
                               "from": {"id": user_id}}}


def approval_nonce(transport):
    """Bheje gaye approval message ke button se nonce nikalo."""
    for method, params in transport.calls:
        if method == "sendMessage" and params.get("reply_markup"):
            button = params["reply_markup"]["inline_keyboard"][0][0]
            return button["callback_data"].split(":", 1)[1]
    raise AssertionError("approval message bheja hi nahi gaya")


class TelegramBotTests(unittest.TestCase):
    def test_missing_token_setup_message_no_crash(self):
        transport = FakeTransport()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = blanc_telegram.run_bot(lambda t: "x", {}, transport=transport)
        self.assertEqual(code, 1)
        self.assertIn("TELEGRAM_BOT_TOKEN", out.getvalue())
        self.assertIn("BotFather", out.getvalue())
        self.assertEqual(transport.calls, [])  # API ko haath hi nahi laga

    def test_missing_user_id_setup_message(self):
        msg = blanc_telegram.setup_message({"TELEGRAM_BOT_TOKEN": "abc"})
        self.assertIn("TELEGRAM_ALLOWED_USER_ID", msg)
        self.assertIsNone(blanc_telegram.setup_message(ENV))

    def test_unauthorized_user_ignored(self):
        transport = FakeTransport([[message_update(1, 999999, "hello bro")]])
        seen = []
        with contextlib.redirect_stdout(io.StringIO()):
            code = blanc_telegram.run_bot(
                lambda t: seen.append(t) or "jawab", ENV,
                transport=transport, max_polls=1)
        self.assertEqual(code, 0)
        self.assertEqual(seen, [])              # agent ko bulaya hi nahi
        self.assertEqual(transport.sent_texts(), [])  # koi reply leak nahi

    def test_authorized_message_gets_reply(self):
        transport = FakeTransport([[message_update(1, ALLOWED_ID, "kaam karo")]])
        with contextlib.redirect_stdout(io.StringIO()):
            blanc_telegram.run_bot(lambda t: f"ho gaya: {t}", ENV,
                                   transport=transport, max_polls=1)
        self.assertEqual(transport.sent_texts(), ["ho gaya: kaam karo"])

    def test_start_and_help_hinglish(self):
        transport = FakeTransport([[
            message_update(1, ALLOWED_ID, "/start"),
            message_update(2, ALLOWED_ID, "/help"),
        ]])
        with contextlib.redirect_stdout(io.StringIO()):
            blanc_telegram.run_bot(lambda t: "agent jawab", ENV,
                                   transport=transport, max_polls=1)
        texts = transport.sent_texts()
        self.assertEqual(len(texts), 2)
        self.assertIn("Blanc", texts[0])
        self.assertIn("/help", texts[1])

    def test_long_reply_chunked(self):
        long_reply = "bro " * 3000  # 12000 akshar, limit 4096 hai
        transport = FakeTransport([[message_update(1, ALLOWED_ID, "lamba jawab do")]])
        with contextlib.redirect_stdout(io.StringIO()):
            blanc_telegram.run_bot(lambda t: long_reply, ENV,
                                   transport=transport, max_polls=1)
        texts = transport.sent_texts()
        self.assertGreater(len(texts), 1)
        self.assertTrue(all(len(t) <= 4096 for t in texts))

    def test_offset_advances(self):
        transport = FakeTransport([[message_update(41, ALLOWED_ID, "/help")], []])
        with contextlib.redirect_stdout(io.StringIO()):
            blanc_telegram.run_bot(lambda t: "x", ENV,
                                   transport=transport, max_polls=2)
        get_updates = [p for m, p in transport.calls if m == "getUpdates"]
        self.assertEqual(get_updates[1]["offset"], 42)


class TelegramApprovalTests(unittest.TestCase):
    def _approver(self, transport, **kw):
        client = blanc_telegram.TelegramClient(ENV, transport=transport)
        return blanc_telegram.TelegramApprover(
            client, timeout_seconds=kw.get("timeout", 5), poll_interval=0.01)

    def test_approve_path(self):
        # Pehle khaali batch (nonce pata chal jaye), phir sahi callback.
        # Nonce random hai, isliye transport ko beech me script karna padta hai:
        # pehle poll par hum khud callback batch ghusa dete hain.
        transport = FakeTransport([[]])
        approver = self._approver(transport)
        real_call = transport.__call__
        state = {"injected": False}

        def scripting(method, params):
            result = real_call(method, params)
            if method == "getUpdates" and not state["injected"]:
                state["injected"] = True
                nonce = approval_nonce(transport)
                transport.batches.append(
                    [callback_update(7, ALLOWED_ID, f"blanc_approve:{nonce}")])
            return result

        approver.client.transport = scripting
        self.assertTrue(approver.request("mail bhejna hai bro"))
        # Buttons sahi gaye the?
        sent = [p for m, p in transport.calls
                if m == "sendMessage" and p.get("reply_markup")]
        self.assertEqual(len(sent), 1)
        buttons = sent[0]["reply_markup"]["inline_keyboard"][0]
        self.assertEqual(len(buttons), 2)
        self.assertIn("answerCallbackQuery", transport.methods())

    def test_deny_path_and_callable(self):
        transport = FakeTransport([[]])
        approver = self._approver(transport)
        real_call = transport.__call__
        state = {"injected": False}

        def scripting(method, params):
            result = real_call(method, params)
            if method == "getUpdates" and not state["injected"]:
                state["injected"] = True
                nonce = approval_nonce(transport)
                transport.batches.append(
                    [callback_update(7, ALLOWED_ID, f"blanc_deny:{nonce}")])
            return result

        approver.client.transport = scripting
        # ApprovalGate approver ko callable ki tarah bulata hai - wahi test hai.
        self.assertFalse(approver("file delete karna hai"))

    def test_unauthorized_callback_ignored_then_timeout_denies(self):
        transport = FakeTransport([[]])
        approver = self._approver(transport, timeout=0.3)
        real_call = transport.__call__
        state = {"injected": False}

        def scripting(method, params):
            result = real_call(method, params)
            if method == "getUpdates" and not state["injected"]:
                state["injected"] = True
                nonce = approval_nonce(transport)
                # Bahar wala approve dabaye to bhi nahi chalega.
                transport.batches.append(
                    [callback_update(7, 999999, f"blanc_approve:{nonce}")])
            return result

        approver.client.transport = scripting
        self.assertFalse(approver.request("paisa bhejna hai"))

    def test_timeout_denies(self):
        transport = FakeTransport()  # kabhi koi update nahi
        approver = self._approver(transport, timeout=0.2)
        self.assertFalse(approver.request("post publish karna hai"))

    def test_message_during_approval_not_lost(self):
        transport = FakeTransport([[]])
        client = blanc_telegram.TelegramClient(ENV, transport=transport)
        approver = blanc_telegram.TelegramApprover(
            client, timeout_seconds=5, poll_interval=0.01)
        real_call = transport.__call__
        state = {"injected": False}

        def scripting(method, params):
            result = real_call(method, params)
            if method == "getUpdates" and not state["injected"]:
                state["injected"] = True
                nonce = approval_nonce(transport)
                transport.batches.append([
                    message_update(8, ALLOWED_ID, "approval ke beech wala kaam"),
                    callback_update(9, ALLOWED_ID, f"blanc_approve:{nonce}"),
                ])
            return result

        client.transport = scripting
        self.assertTrue(approver.request("mail bhejna hai"))
        # Beech wala message pending me bacha rehna chahiye.
        self.assertEqual(len(client.pending), 1)
        self.assertEqual(client.pending[0]["update_id"], 8)


class DoctorTests(unittest.TestCase):
    def test_never_prints_secret_values(self):
        secrets = {
            "GEMINI_API_KEY": "SECRET-GEMINI-VALUE-xyz",
            "GROQ_API_KEY": "SECRET-GROQ-VALUE-xyz",
            "GMAIL_ADDRESS": "lavish@example.com",
            "GMAIL_APP_PASSWORD": "SECRET-APP-PASS-xyz",
            "GITHUB_TOKEN": "SECRET-GITHUB-TOKEN-xyz",
            "TELEGRAM_BOT_TOKEN": "SECRET-BOT-TOKEN-xyz",
            "TELEGRAM_ALLOWED_USER_ID": "111222333",
            "CUSTOM_BASE_URL": "https://secret-host.example.com/v1",
            "CUSTOM_API_KEY": "SECRET-CUSTOM-KEY-xyz",
            "CUSTOM_MODEL": "secret-model-name",
        }
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".env").write_text("GEMINI_API_KEY=x\n", encoding="utf-8")
            checks = blanc_doctor.doctor(secrets, tmp)
        report = blanc_doctor.format_report(checks)
        for value in secrets.values():
            self.assertNotIn(value, report)
        for _name, _ok, detail in checks:
            for value in secrets.values():
                self.assertNotIn(value, detail)

    def test_detects_configured_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            checks = blanc_doctor.doctor({"GEMINI_API_KEY": "kuch-bhi"}, tmp)
        by_name = {name: ok for name, ok, _ in checks}
        self.assertTrue(by_name["Provider: Gemini"])
        self.assertTrue(by_name["Kam se kam ek AI provider"])
        self.assertFalse(by_name["Provider: Groq"])
        self.assertFalse(by_name[".env file"])  # tmp me .env nahi banayi

    def test_no_provider_and_workspace_db_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, ".env").write_text("", encoding="utf-8")
            checks = blanc_doctor.doctor({}, tmp)
            # workspace folder ban gaya hoga, temp file mit gayi hogi
            self.assertTrue(Path(tmp, "workspace").is_dir())
            self.assertEqual(list(Path(tmp, "workspace").iterdir()), [])
        by_name = {name: ok for name, ok, _ in checks}
        self.assertFalse(by_name["Kam se kam ek AI provider"])
        self.assertTrue(by_name["Python version"])
        self.assertTrue(by_name[".env file"])
        self.assertTrue(by_name["Workspace folder"])
        self.assertTrue(by_name["Memory database (SQLite)"])

    def test_custom_provider_needs_all_three(self):
        with tempfile.TemporaryDirectory() as tmp:
            checks = blanc_doctor.doctor({"CUSTOM_API_KEY": "x"}, tmp)
        by_name = {name: (ok, detail) for name, ok, detail in checks}
        ok, detail = by_name["Provider: Custom provider"]
        self.assertFalse(ok)
        self.assertIn("CUSTOM_BASE_URL", detail)  # naam batana theek hai
        self.assertIn("CUSTOM_MODEL", detail)


def make_db(path):
    conn = sqlite3.connect(str(path))
    conn.executescript("""
        CREATE TABLE memories(id INTEGER PRIMARY KEY, ts TEXT, category TEXT, text TEXT);
        CREATE TABLE goals(id INTEGER PRIMARY KEY, ts TEXT, title TEXT,
                           status TEXT DEFAULT 'active', note TEXT DEFAULT '');
        CREATE TABLE reminders(id INTEGER PRIMARY KEY, ts TEXT, text TEXT,
                               due TEXT DEFAULT '', done INTEGER DEFAULT 0);
        CREATE TABLE goal_progress(id INTEGER PRIMARY KEY, ts TEXT, goal_id INTEGER,
                                   note TEXT, count INTEGER DEFAULT 0);
    """)
    conn.execute("INSERT INTO memories(ts,category,text) VALUES(?,?,?)",
                 ("2026-12-19", "preference", "Lavish ko Hinglish pasand hai"))
    conn.execute("INSERT INTO memories(ts,category,text) VALUES(?,?,?)",
                 ("2026-12-19", "general", "Container wala goal yaad rakho"))
    cur = conn.execute("INSERT INTO goals(ts,title,note) VALUES(?,?,?)",
                       ("2026-12-19", "Bug bounty se kamai", "chhote target pehle"))
    goal_id = cur.lastrowid
    conn.execute("INSERT INTO goal_progress(ts,goal_id,note,count) VALUES(?,?,?,?)",
                 ("2026-12-19", goal_id, "pehla kadam", 3))
    conn.execute("INSERT INTO reminders(ts,text,due,done) VALUES(?,?,?,?)",
                 ("2026-12-19", "Fiverr ID verification", "kal", 0))
    conn.commit()
    conn.close()
    return goal_id


class BackupTests(unittest.TestCase):
    def test_round_trip_counts_and_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp, "blanc_memory.db")
            make_db(db)
            out = Path(tmp, "backup.json")
            counts = blanc_backup.export_backup(db, out)
            self.assertEqual(counts, {"memories": 2, "goals": 1,
                                      "goal_progress": 1, "reminders": 1})

            fresh = Path(tmp, "fresh.db")  # bilkul nayi db
            restored = blanc_backup.import_backup(fresh, out)
            self.assertEqual(restored, counts)

            conn = sqlite3.connect(str(fresh))
            texts = [r[0] for r in conn.execute(
                "SELECT text FROM memories ORDER BY id")]
            self.assertEqual(texts, ["Lavish ko Hinglish pasand hai",
                                     "Container wala goal yaad rakho"])
            goal = conn.execute("SELECT id,title,status FROM goals").fetchone()
            self.assertEqual(goal[1], "Bug bounty se kamai")
            progress = conn.execute(
                "SELECT goal_id,note,count FROM goal_progress").fetchone()
            self.assertEqual(progress, (goal[0], "pehla kadam", 3))
            reminder = conn.execute(
                "SELECT text,due,done FROM reminders").fetchone()
            self.assertEqual(reminder, ("Fiverr ID verification", "kal", 0))
            conn.close()

    def test_import_merges_and_remaps_goal_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp, "blanc_memory.db")
            make_db(db)
            out = Path(tmp, "backup.json")
            blanc_backup.export_backup(db, out)
            # Usi db me wapas import = merge, purana data bhi rahega,
            # progress naye goal se judegi (purane se nahi).
            counts = blanc_backup.import_backup(db, out)
            self.assertEqual(counts["goals"], 1)
            conn = sqlite3.connect(str(db))
            goals = conn.execute("SELECT id FROM goals ORDER BY id").fetchall()
            self.assertEqual(len(goals), 2)
            progress_goals = [r[0] for r in conn.execute(
                "SELECT goal_id FROM goal_progress ORDER BY id")]
            self.assertEqual(progress_goals, [goals[0][0], goals[1][0]])
            memories = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
            self.assertEqual(memories, 4)  # merge hai, replace nahi
            conn.close()

    def test_missing_tables_tolerated(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp, "partial.db")
            conn = sqlite3.connect(str(db))
            conn.execute("CREATE TABLE memories(id INTEGER PRIMARY KEY, ts TEXT,"
                         " category TEXT, text TEXT)")
            conn.execute("INSERT INTO memories(ts,category,text) VALUES('t','g','ek yaad')")
            conn.commit()
            conn.close()
            out = Path(tmp, "backup.json")
            counts = blanc_backup.export_backup(db, out)
            self.assertEqual(counts, {"memories": 1, "goals": 0,
                                      "goal_progress": 0, "reminders": 0})
            fresh = Path(tmp, "fresh.db")
            self.assertEqual(blanc_backup.import_backup(fresh, out)["memories"], 1)

    def test_bad_backup_file_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp, "bad.json")
            bad.write_text("{ye json nahi hai", encoding="utf-8")
            with self.assertRaises(ValueError):
                blanc_backup.import_backup(Path(tmp, "x.db"), bad)
            with self.assertRaises(FileNotFoundError):
                blanc_backup.export_backup(Path(tmp, "nahi-hai.db"),
                                           Path(tmp, "out.json"))

    def test_export_json_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp, "blanc_memory.db")
            make_db(db)
            out = Path(tmp, "backup.json")
            blanc_backup.export_backup(db, out)
            payload = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(payload["app"], "blanc")
            self.assertEqual(set(payload["tables"]),
                             {"memories", "goals", "goal_progress", "reminders"})


if __name__ == "__main__":
    unittest.main()
