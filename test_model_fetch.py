"""Model fetching tests — key ke baad model list + select.

Chalao: python -m unittest test_model_fetch -v
Sab mocked transport par hai, asli network/key kabhi nahi lagti.
"""

import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import blanc
import blanc_settings
import blanc_webapp

SECRET = "fake-key-for-test-4321"


def http_error(code, body=b""):
    return urllib.error.HTTPError(
        "https://example.com/v1/models", code, "err", {}, io.BytesIO(body))


class TestFetchModelsUnit(unittest.TestCase):
    def test_nvidia_preset(self):
        preset = blanc_settings.PROVIDER_PRESETS["nvidia"]
        self.assertEqual(preset["base_url"],
                         "https://integrate.api.nvidia.com/v1")
        self.assertEqual(preset["key_env"], "NVIDIA_API_KEY")
        providers = blanc.build_providers({
            "BLANC_PROVIDERS": "nvidia",
            "NVIDIA_API_KEY": SECRET,
            "NVIDIA_MODEL": "qwen/qwen4-35b-a3b",
        })
        self.assertEqual(len(providers), 1)
        self.assertEqual(providers[0].base_url,
                         "https://integrate.api.nvidia.com/v1")
        self.assertEqual(providers[0].model, "qwen/qwen4-35b-a3b")

    def test_fetch_models_ok_and_key_not_leaked(self):
        seen = {}

        def transport(url, headers):
            seen["url"] = url
            seen["headers"] = headers
            return {"data": [{"id": "qwen/qwen4-35b-a3b"},
                             {"id": "meta/llama-3.3-70b-instruct"},
                             {"id": "qwen/qwen4-35b-a3b"}]}  # duplicate

        result = blanc_settings.fetch_models(
            {"base_url": "https://integrate.api.nvidia.com/v1/",
             "api_key": SECRET}, transport=transport)
        self.assertTrue(result["ok"])
        self.assertEqual(result["models"],
                         ["qwen/qwen4-35b-a3b",
                          "meta/llama-3.3-70b-instruct"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(seen["url"],
                         "https://integrate.api.nvidia.com/v1/models")
        self.assertEqual(seen["headers"]["Authorization"],
                         "Bearer " + SECRET)
        self.assertNotIn(SECRET, json.dumps(result))

    def test_fetch_models_url_normalization_and_shapes(self):
        urls = []

        def transport(url, headers):
            urls.append(url)
            return {"models": [{"name": "models/gemini-2.5-flash"},
                               "plain-model"]}

        result = blanc_settings.fetch_models(
            {"base_url": "https://example.com/v1/chat/completions",
             "api_key": SECRET}, transport=transport)
        self.assertTrue(result["ok"])
        self.assertEqual(urls[0], "https://example.com/v1/models")
        self.assertEqual(result["models"], ["gemini-2.5-flash", "plain-model"])

    def test_fetch_models_errors_hinglish_no_leak(self):
        # key/base khaali
        for provider in ({"base_url": "", "api_key": SECRET},
                         {"base_url": "https://example.com/v1", "api_key": ""},
                         {"base_url": "ftp://example.com", "api_key": SECRET}):
            result = blanc_settings.fetch_models(
                provider, transport=lambda u, h: {"data": [{"id": "x"}]})
            self.assertFalse(result["ok"])
            self.assertIn("bro", result["message"])
            self.assertNotIn(SECRET, json.dumps(result))

        def wrong_key(url, headers):
            raise http_error(401, b"bad key " + SECRET.encode())

        result = blanc_settings.fetch_models(
            {"base_url": "https://integrate.api.nvidia.com/v1",
             "api_key": SECRET}, transport=wrong_key)
        self.assertFalse(result["ok"])
        self.assertIn("Key galat", result["message"])
        self.assertNotIn(SECRET, json.dumps(result))

        def not_found(url, headers):
            raise http_error(404)

        result = blanc_settings.fetch_models(
            {"base_url": "https://example.com/v1", "api_key": SECRET},
            transport=not_found)
        self.assertFalse(result["ok"])
        self.assertIn("haath se", result["message"])

        def network(url, headers):
            raise RuntimeError("net gaya, key " + SECRET)

        result = blanc_settings.fetch_models(
            {"base_url": "https://example.com/v1", "api_key": SECRET},
            transport=network)
        self.assertFalse(result["ok"])
        self.assertNotIn(SECRET, json.dumps(result))

        result = blanc_settings.fetch_models(
            {"base_url": "https://example.com/v1", "api_key": SECRET},
            transport=lambda u, h: {"data": []})
        self.assertFalse(result["ok"])
        self.assertIn("khaali", result["message"])


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env_path = Path(self.tmp.name) / ".env"
        self.server = None

    def tearDown(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        self.tmp.cleanup()

    def start(self, **kwargs):
        kwargs.setdefault("env", {})
        kwargs.setdefault("env_path", self.env_path)
        self.server = blanc_webapp.make_server(host="127.0.0.1", port=0,
                                               **kwargs)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()

    def post(self, path, body, headers=None):
        hdrs = {"Content-Type": "application/json"}
        hdrs.update(headers or {})
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(body).encode("utf-8"), headers=hdrs,
            method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                text = resp.read().decode("utf-8")
                return resp.status, json.loads(text), text
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8")
            return exc.code, json.loads(text), text

    def get_text(self, path, headers=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            headers=headers or {}, method="GET")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8")


class TestModelsEndpoint(ServerCase):
    def test_fetch_with_entered_key(self):
        seen = {}

        def fetcher(provider):
            seen.update(provider)
            return blanc_settings.fetch_models(
                provider,
                transport=lambda url, headers: {
                    "data": [{"id": "qwen/qwen4-35b-a3b"},
                             {"id": "nvidia/llama-3.1-nemotron"}]})

        self.start(settings_models_fetcher=fetcher)
        status, data, text = self.post("/api/settings/models", {
            "id": "nvidia",
            "base_url": "https://integrate.api.nvidia.com/v1",
            "api_key": SECRET,
        })
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["count"], 2)
        self.assertIn("qwen/qwen4-35b-a3b", data["models"])
        self.assertEqual(seen["api_key"], SECRET)  # server-side gaya
        self.assertNotIn(SECRET, text)             # jawab me nahi aaya

    def test_fetch_with_saved_masked_key(self):
        seen = {}

        def fetcher(provider):
            seen.update(provider)
            return {"ok": True, "models": ["saved-model"], "count": 1,
                    "message": "1 model mil gaya bro."}

        self.start(env={"NVIDIA_API_KEY": SECRET},
                   settings_models_fetcher=fetcher)
        # Browser ke paas sirf masked key hoti hai — khaali/masked bhejne
        # par saved key server-side use honi chahiye.
        for sent_key in ("", "****4321"):
            status, data, text = self.post("/api/settings/models", {
                "id": "nvidia", "api_key": sent_key})
            self.assertEqual(status, 200)
            self.assertTrue(data["ok"])
            self.assertEqual(seen["api_key"], SECRET)
            self.assertEqual(seen["base_url"],
                             "https://integrate.api.nvidia.com/v1")
            self.assertNotIn(SECRET, text)

    def test_fetch_error_and_unknown_provider(self):
        self.start(settings_models_fetcher=lambda provider: {
            "ok": False, "models": [], "count": 0,
            "message": "Key galat lagti hai bro (HTTP 401)."})
        status, data, _ = self.post("/api/settings/models", {
            "id": "custom", "base_url": "https://example.com/v1",
            "api_key": SECRET})
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertIn("Key galat", data["message"])

        status, data, _ = self.post("/api/settings/models",
                                    {"id": "galat-provider"})
        self.assertEqual(status, 400)

    def test_models_endpoint_pin_protected(self):
        self.start(env={"BLANC_WEB_PIN": "123456"},
                   settings_models_fetcher=lambda provider: {
                       "ok": True, "models": ["m1"], "count": 1,
                       "message": "ok"})
        status, data, _ = self.post("/api/settings/models",
                                    {"id": "nvidia", "api_key": SECRET})
        self.assertEqual(status, 401)
        status, data, text = self.post(
            "/api/settings/models", {"id": "nvidia", "api_key": SECRET},
            headers={"X-Blanc-Pin": "123456"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertNotIn(SECRET, text)

    def test_ui_fetch_button_and_dropdown(self):
        self.start()
        status, page = self.get_text("/")
        self.assertEqual(status, 200)
        for needle in ("Models fetch karo", "/api/settings/models",
                       "model-picker", "model-search", "model-select",
                       "Model dhundho aur select karo",
                       "fetchModels", "filterModels",
                       "Model select ho gaya bro"):
            self.assertIn(needle, page)


if __name__ == "__main__":
    unittest.main()
