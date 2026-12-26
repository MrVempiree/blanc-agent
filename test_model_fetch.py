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

SECRET = "nvapi-test-secret-4321"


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

    def test_fetch_models_errors_english_no_leak(self):
        # key/base khaali
        for provider in ({"base_url": "", "api_key": SECRET},
                         {"base_url": "https://example.com/v1", "api_key": ""},
                         {"base_url": "ftp://example.com", "api_key": SECRET}):
            result = blanc_settings.fetch_models(
                provider, transport=lambda u, h: {"data": [{"id": "x"}]})
            self.assertFalse(result["ok"])
            self.assertIn("enter", result["message"])
            self.assertNotIn(SECRET, json.dumps(result))

        def wrong_key(url, headers):
            raise http_error(401, b"bad key " + SECRET.encode())

        result = blanc_settings.fetch_models(
            {"base_url": "https://integrate.api.nvidia.com/v1",
             "api_key": SECRET}, transport=wrong_key)
        self.assertFalse(result["ok"])
        self.assertIn("key looks invalid", result["message"])
        self.assertNotIn(SECRET, json.dumps(result))

        def not_found(url, headers):
            raise http_error(404)

        result = blanc_settings.fetch_models(
            {"base_url": "https://example.com/v1", "api_key": SECRET},
            transport=not_found)
        self.assertFalse(result["ok"])
        self.assertIn("manually", result["message"])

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
        self.assertIn("empty", result["message"])


