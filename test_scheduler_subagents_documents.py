import base64
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from blanc_scheduler import Scheduler, next_recurrence, parse_due, windows_toast, write_autostart_bat
from blanc_subagents import ParallelRunner, merge_results, run_parallel
from blanc_documents import (create_csv, create_dashboard, create_pdf, create_report,
                             create_slides, generate_image, markdown_to_html, voice_note)


class TestParseDue(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(parse_due("2026-12-19 14:00"), datetime(2026, 12, 19, 14, 0))
        self.assertEqual(parse_due("2026-12-19T14:00:00"), datetime(2026, 12, 19, 14, 0))
        self.assertEqual(parse_due("2026-12-19"), datetime(2026, 12, 19, 0, 0))
        self.assertIsNone(parse_due("kal subah"))
        self.assertIsNone(parse_due(""))

    def test_next_recurrence(self):
        now = datetime(2026, 12, 19, 15, 0)
        self.assertEqual(next_recurrence(datetime(2026, 12, 19, 14, 0), "daily", now),
                         datetime(2026, 12, 20, 14, 0))
        self.assertEqual(next_recurrence(datetime(2026, 12, 12, 14, 0), "weekly", now),
                         datetime(2026, 12, 26, 14, 0))
        self.assertEqual(next_recurrence(datetime(2026, 12, 19, 14, 0), "hourly", now),
                         datetime(2026, 12, 19, 16, 0))
        due = datetime(2026, 12, 19, 14, 0)
        self.assertEqual(next_recurrence(due, "", now), due)
        self.assertEqual(next_recurrence(due, None, now), due)


class TestScheduler(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "blanc.db")
        self.notes = []
        self.notify = lambda t, m: self.notes.append((t, m))

    def tearDown(self):
        self.tmp.cleanup()

    def test_one_time_fires_and_done(self):
        s = Scheduler(self.db, notify=self.notify, fetch=lambda u: "")
        s.add_task("Paani piyo", "2026-12-19 14:00")
        fired = s.check_once(now=datetime(2026, 12, 19, 14, 1))
        self.assertEqual(len(fired), 1)
        self.assertEqual(len(self.notes), 1)
        self.assertEqual(s.list_tasks(), [])
        self.assertEqual(len(s.list_tasks(include_done=True)), 1)
        self.assertEqual(s.check_once(now=datetime(2026, 12, 19, 15, 0)), [])

    def test_future_not_fired(self):
        s = Scheduler(self.db, notify=self.notify)
        s.add_task("Baad me", "2026-12-20 14:00")
        self.assertEqual(s.check_once(now=datetime(2026, 12, 19, 14, 0)), [])

    def test_recurring_reschedules_future(self):
        s = Scheduler(self.db, notify=self.notify)
        s.add_task("Roz report", "2026-12-19 14:00", recurrence="daily", kind="report")
        fired = s.check_once(now=datetime(2026, 12, 19, 14, 30))
        self.assertEqual(len(fired), 1)
        tasks = s.list_tasks()
        self.assertEqual(len(tasks), 1)
        self.assertGreater(parse_due(tasks[0]["due"]), datetime(2026, 12, 19, 14, 30))

    def test_watch_keyword_fires_once(self):
        state = {"content": "kuch nahi"}
        s = Scheduler(self.db, notify=self.notify, fetch=lambda u: state["content"])
        s.add_watch("https://example.com", keyword="offer")
        self.assertEqual(s.check_once(), [])
        state["content"] = "Bada OFFER aaya"
        self.assertEqual(len(s.check_once()), 1)
        self.assertEqual(s.check_once(), [])  # dobara nahi
        self.assertEqual(len(s.list_watches()), 1)

    def test_watch_fetch_failure_swallowed(self):
        def boom(u):
            raise OSError("net gaya")
        s = Scheduler(self.db, notify=self.notify, fetch=boom)
        s.add_watch("https://example.com", keyword="x")
        self.assertEqual(s.check_once(), [])

    def test_watch_no_keyword_hash_change(self):
        state = {"c": "pehla"}
        s = Scheduler(self.db, notify=self.notify, fetch=lambda u: state["c"])
        s.add_watch("https://example.com")
        self.assertEqual(s.check_once(), [])  # pehli baar baseline
        state["c"] = "doosra"
        self.assertEqual(len(s.check_once()), 1)
        self.assertEqual(s.check_once(), [])

    def test_start_stop(self):
        s = Scheduler(self.db, notify=self.notify)
        s.start(interval_seconds=0.05)
        time.sleep(0.12)
        s.stop()

    def test_autostart_bat(self):
        p = Path(self.tmp.name) / "blanc-autostart.bat"
        out = write_autostart_bat(p, r"C:\Python\python.exe", r"C:\blanc\blanc.py")
        self.assertEqual(out, str(p))
        text = p.read_text(encoding="utf-8")
        self.assertIn("Task Scheduler", text)
        self.assertIn("REM", text)
        self.assertIn(r'cd /d "C:\blanc"', text)
        self.assertIn("blanc.py", text)

    def test_windows_toast_never_raises(self):
        self.assertIsInstance(windows_toast("Blanc", "test"), bool)


class FakeAgent:
    def run(self, text):
        if "fail" in text:
            raise RuntimeError("toot gaya")
        return f"jawab: {text}"


class SlowAgent:
    def run(self, text):
        time.sleep(0.3)
        return text.upper()


class TestSubagents(unittest.TestCase):
    def test_order_and_error_capture(self):
        results = run_parallel(["ek", "fail wala", "teen"], FakeAgent)
        self.assertEqual([r["task"] for r in results], ["ek", "fail wala", "teen"])
        self.assertEqual(results[0]["result"], "jawab: ek")
        self.assertIsNone(results[0]["error"])
        self.assertIn("toot gaya", results[1]["error"])
        self.assertEqual(results[2]["result"], "jawab: teen")

    def test_actually_parallel(self):
        start = time.time()
        results = run_parallel(["a", "b", "c", "d"], SlowAgent, max_workers=4)
        elapsed = time.time() - start
        self.assertLess(elapsed, 0.9)
        self.assertEqual([r["result"] for r in results], ["A", "B", "C", "D"])

    def test_merge_and_runner(self):
        summary = merge_results(run_parallel(["ek", "fail"], FakeAgent))
        self.assertIn("jawab: ek", summary)
        self.assertIn("Error", summary)
        out = ParallelRunner(FakeAgent).run(["hello"])
        self.assertIn("jawab: hello", out)


class TestDocuments(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_markdown_to_html(self):
        html_doc = markdown_to_html("# Title\n## Chhota\n### Aur chhota\n**bold** aur `code`\n- ek\n- do\n<script>x</script>")
        self.assertIn("<h1>Title</h1>", html_doc)
        self.assertIn("<h2>Chhota</h2>", html_doc)
        self.assertIn("<h3>Aur chhota</h3>", html_doc)
        self.assertIn("<strong>bold</strong>", html_doc)
        self.assertIn("<code>code</code>", html_doc)
        self.assertIn("<li>ek</li>", html_doc)
        self.assertIn("&lt;script&gt;", html_doc)
        self.assertNotIn("<script>x", html_doc)

    def test_files_created(self):
        r = create_report(self.ws, "reports/r.html", "Report", "# Hi\n**bold**")
        self.assertTrue(Path(r).stat().st_size > 0)
        pdf = create_pdf(self.ws, "doc.pdf", "Title (test)", "line ek\nline do (bracket)")
        data = Path(pdf).read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertGreater(len(data), 200)
        c = create_csv(self.ws, "data.csv", [["naam", "umar"], ["Lavish", "20"]])
        self.assertIn("Lavish", Path(c).read_text(encoding="utf-8"))
        sl = create_slides(self.ws, "slides.html", "Deck", [("Pehla", "body1"), ("Doosra", "body2")])
        self.assertIn("Pehla", Path(sl).read_text(encoding="utf-8"))
        self.assertIn("move(1)", Path(sl).read_text(encoding="utf-8"))
        d = create_dashboard(self.ws, "dash.html", "Dash", [("Bugs", "101"), ("Paise", "0")])
        self.assertIn("101", Path(d).read_text(encoding="utf-8"))
        for f in (r, pdf, c, sl, d):
            self.assertGreater(Path(f).stat().st_size, 0)

    def test_workspace_escape_blocked(self):
        with self.assertRaises(ValueError):
            create_report(self.ws, "../bahar.html", "X", "# hi")
        with self.assertRaises(ValueError):
            create_csv(self.ws, "../../etc/x.csv", [["a"]])

    def test_voice_note(self):
        out = voice_note("Namaste dost", self.ws, "voice.mp3")
        self.assertIsInstance(out, str)
        if out.startswith("Voice note could not be created:"):
            self.assertIn("pip install edge-tts", out)
        else:
            self.assertTrue(Path(out).exists())

    def test_generate_image_no_key(self):
        out = generate_image("ek billi", self.ws, "img.png", env={})
        self.assertIn("OPENAI_API_KEY", out)

    def test_generate_image_fake_transport(self):
        png = b"\x89PNG-fake-bytes"
        seen = {}
        def transport(url, headers, data):
            seen.update(url=url, headers=headers, data=data)
            return {"data": [{"b64_json": base64.b64encode(png).decode()}]}
        out = generate_image("ek billi", self.ws, "img.png",
                             env={"OPENAI_API_KEY": "test-key",
                                  "OPENAI_BASE_URL": "https://example.test/v1"},
                             transport=transport)
        self.assertEqual(Path(out).read_bytes(), png)
        self.assertEqual(seen["url"], "https://example.test/v1/images/generations")
        self.assertEqual(seen["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(seen["data"]["prompt"], "ek billi")


if __name__ == "__main__":
    unittest.main()
