"""Blanc documents + UI upgrade ke tests.

Chalao: python -m unittest test_documents_ui_upgrade -v
"""

import json
import re
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from blanc_documents import create_pdf, markdown_to_html
from blanc_ui import ApprovalBroker, make_server, render_page


class MarkdownTableTests(unittest.TestCase):
    def test_table_rendering(self):
        doc = markdown_to_html(
            "# Report\n\n"
            "| Naam | Score |\n"
            "| --- | ---: |\n"
            "| **Lavish** | 101 |\n"
            "| Blanc | 97 |\n\n"
            "Khatam."
        )
        self.assertIn("<table>", doc)
        self.assertIn("<thead>", doc)
        self.assertIn("<th>Naam</th>", doc)
        self.assertIn('<th style="text-align:right">Score</th>', doc)
        self.assertIn("<tbody>", doc)
        self.assertIn("<td><strong>Lavish</strong></td>", doc)
        self.assertIn('<td style="text-align:right">101</td>', doc)
        self.assertIn("<td>Blanc</td>", doc)
        self.assertIn("</tbody></table>", doc)
        self.assertIn("<p>Khatam.</p>", doc)

    def test_table_without_outer_pipes_and_short_row(self):
        doc = markdown_to_html("A | B\n--- | ---\nsirf-ek |\n")
        self.assertIn("<th>A</th>", doc)
        self.assertIn("<td>sirf-ek</td><td></td>", doc)

    def test_pipe_line_without_separator_is_paragraph(self):
        doc = markdown_to_html("ye | pipe wala text hai\n")
        self.assertNotIn("<table>", doc)
        self.assertIn("<p>ye | pipe wala text hai</p>", doc)


class MarkdownLinkTests(unittest.TestCase):
    def test_https_and_mailto_links(self):
        doc = markdown_to_html(
            "[GitHub](https://github.com/MrVempiree) aur "
            "[mail karo](mailto:mrvempiree@gmail.com)"
        )
        self.assertIn('<a href="https://github.com/MrVempiree">GitHub</a>', doc)
        self.assertIn('<a href="mailto:mrvempiree@gmail.com">mail karo</a>', doc)

    def test_javascript_and_other_schemes_blocked(self):
        doc = markdown_to_html(
            "[click](javascript:alert(1)) [x](JaVaScRiPt:alert(1)) "
            "[y](data:text/html;base64,AAAA) [z](/relative/path)"
        )
        self.assertNotIn("javascript:", doc.lower())
        self.assertNotIn("data:text", doc)
        self.assertNotIn("<a ", doc)
        self.assertIn("click", doc)

    def test_xss_escaped(self):
        doc = markdown_to_html(
            '<script>alert("x")</script>\n'
            '[a](https://example.com/" onclick="alert(1))'
        )
        self.assertNotIn("<script>", doc)
        self.assertIn("&lt;script&gt;", doc)
        self.assertNotIn('onclick="alert', doc)


class PdfUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_multi_page_pdf_with_wrapping(self):
        long_line = "ye ek bahut lambi line hai jo wrap honi chahiye " * 12
        text = "\n".join([long_line] + [f"Line number {i} yahan hai."
                                        for i in range(200)])
        out = create_pdf(self.ws, "lamba.pdf", "Lambi Report", text)
        self.assertEqual(out, str(self.ws / "lamba.pdf"))  # plain path, purana style
        data = Path(out).read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertIn(b"%%EOF", data)
        page_count = len(re.findall(rb"/Type /Page[^s]", data))
        self.assertGreater(page_count, 1)
        self.assertIn(f"/Count {page_count}".encode(), data)
        # xref sahi jagah point kare
        startxref = int(re.search(rb"startxref\n(\d+)", data).group(1))
        self.assertTrue(data[startxref:].startswith(b"xref"))

    def test_short_pdf_single_page(self):
        out = create_pdf(self.ws, "chhota.pdf", "Title", "ek line")
        data = Path(out).read_bytes()
        self.assertEqual(len(re.findall(rb"/Type /Page[^s]", data)), 1)
        self.assertIn(b"(Title) Tj", data)

    def test_hindi_without_reportlab_honest_note(self):
        # reportlab na ho aisa mahaul banao, chahe machine par install ho.
        with mock.patch.dict(sys.modules, {"reportlab": None}):
            out = create_pdf(self.ws, "hindi.pdf", "रिपोर्ट",
                             "नमस्ते लविश, ये हिंदी रिपोर्ट है।")
        self.assertIn("pip install reportlab", out)
        self.assertIn("Hindi", out)
        self.assertIn("HTML report", out)
        path = out.split(" (Note:")[0]
        data = Path(path).read_bytes()
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertIn(b"%%EOF", data)


class _ServerFixture:
    """Ephemeral port par server chalao aur saaf band karo."""

    def __init__(self, **kwargs):
        self.server = make_server(host="127.0.0.1", port=0, **kwargs)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        assert not self.thread.is_alive(), "server thread saaf band nahi hua"

    def get_json(self, path):
        with urllib.request.urlopen(
                f"http://127.0.0.1:{self.port}{path}", timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def post_json(self, path, payload):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))


class HistoryPanelEndpointTests(unittest.TestCase):
    def test_history_endpoint_returns_provider_data(self):
        history = [{"role": "user", "content": "namaste"},
                   {"role": "assistant", "content": "Namaste Lavish!"}]
        with _ServerFixture(history_provider=lambda: history) as fx:
            status, data = fx.get_json("/history")
        self.assertEqual(status, 200)
        self.assertEqual(data, {"history": history})

    def test_panel_endpoint_returns_goals_and_reminders(self):
        panel = {"goals": ["$100 pehla target"],
                 "reminders": [{"title": "Paani piyo", "due": "2026-12-19 14:00"}]}
        with _ServerFixture(panel_provider=lambda: panel) as fx:
            status, data = fx.get_json("/panel")
        self.assertEqual(status, 200)
        self.assertEqual(data, panel)

    def test_history_and_panel_empty_without_providers(self):
        with _ServerFixture() as fx:
            self.assertEqual(fx.get_json("/history")[1], {"history": []})
            self.assertEqual(fx.get_json("/panel")[1],
                             {"goals": [], "reminders": []})
            self.assertEqual(fx.get_json("/approval")[1], {"pending": None})


class ChatModeTests(unittest.TestCase):
    def test_chat_with_mode_passes_mode_to_runner(self):
        seen = {}

        def runner(text, mode):
            seen.update(text=text, mode=mode)
            return f"{mode} mode me jawab"

        with _ServerFixture(agent_runner=runner) as fx:
            status, data = fx.post_json(
                "/chat", {"message": "bug dhundho", "mode": "cyber"})
        self.assertEqual(status, 200)
        self.assertEqual(data, {"reply": "cyber mode me jawab"})
        self.assertEqual(seen, {"text": "bug dhundho", "mode": "cyber"})

    def test_old_style_runner_still_works_with_mode_payload(self):
        with _ServerFixture(agent_runner=lambda text: f"purana: {text}") as fx:
            status, data = fx.post_json(
                "/chat", {"message": "hello", "mode": "dev"})
        self.assertEqual(status, 200)
        self.assertEqual(data, {"reply": "purana: hello"})

    def test_unknown_mode_becomes_normal(self):
        seen = {}
        with _ServerFixture(
                agent_runner=lambda text, mode: seen.setdefault("mode", mode)) as fx:
            fx.post_json("/chat", {"message": "hi", "mode": "koi-mode-nahi"})
        self.assertEqual(seen["mode"], "normal")


class ApprovalFlowTests(unittest.TestCase):
    def _run_approval(self, approved):
        broker = ApprovalBroker()
        result = {}
        waiter = threading.Thread(
            target=lambda: result.setdefault(
                "allowed", broker.request("file delete karna hai", timeout=10)),
            daemon=True)
        with _ServerFixture(approval_broker=broker) as fx:
            waiter.start()
            deadline = time.time() + 5
            pending = None
            while time.time() < deadline:
                _, data = fx.get_json("/approval")
                if data["pending"]:
                    pending = data["pending"]
                    break
                time.sleep(0.02)
            self.assertIsNotNone(pending, "approval pending nahi dikha")
            self.assertEqual(pending["description"], "file delete karna hai")
            status, data = fx.post_json("/approval", {"approved": approved})
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            waiter.join(timeout=5)
            self.assertFalse(waiter.is_alive(), "broker.request atka reh gaya")
            self.assertEqual(fx.get_json("/approval")[1], {"pending": None})
        return result["allowed"]

    def test_approve_unblocks_with_true(self):
        self.assertTrue(self._run_approval(True))

    def test_deny_unblocks_with_false(self):
        self.assertFalse(self._run_approval(False))

    def test_broker_timeout_denies(self):
        broker = ApprovalBroker()
        start = time.time()
        self.assertFalse(broker.request("koi kaam", timeout=0.2))
        self.assertLess(time.time() - start, 2)
        self.assertIsNone(broker.pending())
        self.assertFalse(broker.resolve(True))  # kuch pending nahi hai


class PageMarkupTests(unittest.TestCase):
    def test_page_has_typing_mode_sidebar_approval(self):
        page = render_page()
        self.assertIn('id="typing"', page)
        self.assertIn("Blanc soch raha hai", page)
        self.assertIn('id="mode"', page)
        for mode in ("normal", "dev", "cyber", "research", "writing", "trade"):
            self.assertIn(f'value="{mode}"', page)
        self.assertIn('id="sidebar"', page)
        self.assertIn('id="goals"', page)
        self.assertIn('id="reminders"', page)
        self.assertIn('id="panel-refresh"', page)
        self.assertIn('id="approval"', page)
        self.assertIn('id="approval-approve"', page)
        self.assertIn('id="approval-deny"', page)
        self.assertIn("/history", page)
        self.assertIn("/panel", page)
        self.assertIn("/approval", page)


if __name__ == "__main__":
    unittest.main()
