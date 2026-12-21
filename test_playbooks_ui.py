"""Blanc playbooks + local UI ke tests.

Chalao: python -m unittest test_playbooks_ui -v
"""

import json
import threading
import unittest
import urllib.request

from blanc_playbooks import available_modes, load_playbook
from blanc_ui import make_server, render_page

EXPECTED_MODES = ["cyber", "dev", "research", "trade", "writing"]


class PlaybookTests(unittest.TestCase):
    def test_all_five_playbooks_load_non_empty(self):
        for mode in EXPECTED_MODES:
            with self.subTest(mode=mode):
                text = load_playbook(mode)
                self.assertTrue(text.strip(), f"{mode} playbook khaali hai")

    def test_available_modes_lists_all_five(self):
        self.assertEqual(available_modes(), EXPECTED_MODES)

    def test_cyber_playbook_has_key_rules(self):
        text = load_playbook("cyber")
        self.assertIn("authorized", text)
        self.assertIn("profiler", text.lower())
        self.assertIn("PayPal", text)

    def test_unknown_mode_returns_empty_string(self):
        self.assertEqual(load_playbook("koi-aisa-mode-nahi"), "")
        self.assertEqual(load_playbook(""), "")
        self.assertEqual(load_playbook("../blanc"), "")

    def test_mode_name_case_insensitive(self):
        self.assertTrue(load_playbook("Cyber").strip())


class RenderPageTests(unittest.TestCase):
    def test_page_has_blanc_and_chat_input(self):
        page = render_page()
        self.assertIn("Blanc", page)
        self.assertIn('id="message"', page)
        self.assertIn('id="send"', page)
        self.assertIn("/chat", page)

    def test_page_without_character_uses_css_circle(self):
        page = render_page()
        self.assertIn("character-circle", page)
        self.assertNotIn("srcdoc", page)

    def test_page_embeds_character_html_via_srcdoc(self):
        page = render_page('<div class="mera-character">CHAR</div>')
        self.assertIn("srcdoc", page)
        self.assertIn("CHAR", page)
        # Embed escaped hona chahiye, raw tag page me nahi ghusna chahiye.
        self.assertNotIn('<div class="mera-character">', page)
        self.assertIn("&lt;div", page)


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.server = make_server(
            host="127.0.0.1",
            port=0,  # OS khaali port chunta hai
            agent_runner=lambda text: f"Blanc bola: {text}",
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.assertFalse(self.thread.is_alive(), "server thread saaf band nahi hua")

    def _get(self, path):
        with urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}{path}", timeout=5
        ) as resp:
            return resp.status, resp.read().decode("utf-8")

    def test_health_returns_ok_json(self):
        status, body = self._get("/health")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data, {"status": "ok", "agent": "Blanc"})

    def test_home_page_contains_blanc(self):
        status, body = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("Blanc", body)

    def test_chat_post_returns_runner_reply(self):
        payload = json.dumps({"message": "namaste"}).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/chat",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(data, {"reply": "Blanc bola: namaste"})

    def test_unknown_route_is_404(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._get("/yeh-route-nahi-hai")
        self.assertEqual(ctx.exception.code, 404)


class NoRunnerServerTests(unittest.TestCase):
    def test_chat_without_runner_explains_api_key_setup(self):
        server = make_server(host="127.0.0.1", port=0, agent_runner=None)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            payload = json.dumps({"message": "hello"}).encode("utf-8")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/chat",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            self.assertIn("API key", data["reply"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
