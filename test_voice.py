"""Blanc voice call + voice note ke tests.

Web Speech API (browser mic/awaaz) yahan live test nahi ho sakta —
page/JS wiring, backend endpoints aur Telegram/WhatsApp voice-note
handling mock transport se verify hota hai.
Chalao: python -m unittest test_voice -v
"""
import base64
import json
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import blanc_settings
import blanc_telegram
import blanc_voice
import blanc_webapp
import blanc_whatsapp


# ------------------------------------------------------------------ saaf text
class TestCleanForSpeech(unittest.TestCase):
    def test_code_block_summarized(self):
        text = "Ye lo bro:\n```python\nprint('secret code')\n```\nHo gaya."
        out = blanc_voice.clean_for_speech(text)
        self.assertIn("Code chat me bhej diya hai", out)
        self.assertNotIn("print", out)
        self.assertNotIn("```", out)

    def test_links_and_urls(self):
        out = blanc_voice.clean_for_speech(
            "Dekho [meri site](https://example.com/x) aur "
            "https://example.com/lamba-link bhi hai.")
        self.assertIn("meri site", out)
        self.assertIn("link chat me hai", out)
        self.assertNotIn("example.com", out)

    def test_markdown_table_heading_bold(self):
        text = ("# Report\n**Bug mila** bro\n"
                "| Site | Severity |\n|---|---|\n| example.com | High |")
        out = blanc_voice.clean_for_speech(text)
        self.assertIn("Report", out)
        self.assertIn("Bug mila bro", out)
        self.assertIn("example.com, High", out)
        self.assertNotIn("|", out)
        self.assertNotIn("**", out)
        self.assertNotIn("#", out)

    def test_emoji_and_bullets_removed(self):
        out = blanc_voice.clean_for_speech("- Pehla kaam 🔥\n- Doosra kaam 🙏")
        self.assertNotIn("🔥", out)
        self.assertIn("Pehla kaam", out)
        self.assertIn("Doosra kaam", out)

    def test_empty(self):
        self.assertEqual(blanc_voice.clean_for_speech(""), "")
        self.assertEqual(blanc_voice.clean_for_speech(None), "")


# ------------------------------------------------------------------ settings
class TestVoiceSettings(unittest.TestCase):
    def test_defaults(self):
        st = blanc_voice.voice_settings({})
        self.assertEqual(st["language"], "hi-IN")
        self.assertEqual(st["rate"], 1.0)
        self.assertTrue(st["speaker"])

    def test_clamp_and_invalid_language(self):
        st = blanc_voice.voice_settings({
            "BLANC_VOICE_LANG": "fr-FR", "BLANC_VOICE_RATE": "9",
            "BLANC_VOICE_PITCH": "0.1", "BLANC_VOICE_SPEAKER": "0"})
        self.assertEqual(st["language"], "hi-IN")
        self.assertEqual(st["rate"], 2.0)
        self.assertEqual(st["pitch"], 0.5)
        self.assertFalse(st["speaker"])

    def test_save_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            saved = blanc_voice.save_voice_settings(env_path, {
                "language": "en-IN", "voice": "Microsoft Heera",
                "rate": 1.3, "pitch": 0.9, "speaker": False})
            self.assertEqual(saved["language"], "en-IN")
            env = blanc_settings.read_env_file(env_path)
            again = blanc_voice.voice_settings(env)
            self.assertEqual(again["voice"], "Microsoft Heera")
            self.assertEqual(again["rate"], 1.3)
            self.assertFalse(again["speaker"])

    def test_save_invalid_language(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                blanc_voice.save_voice_settings(
                    Path(tmp) / ".env", {"language": "xx-XX"})


# ------------------------------------------------------------------ backend
class TestBackendVoice(unittest.TestCase):
    def test_tts_missing_edge_message(self):
        with mock.patch.object(blanc_voice, "edge_tts_available",
                               return_value=False):
            audio, message = blanc_voice.synthesize_tts("Radhe Radhe bro")
        self.assertIsNone(audio)
        self.assertIn("pip install edge-tts", message)

    def test_tts_runner_gets_clean_text(self):
        seen = {}

        def runner(text, voice):
            seen["text"] = text
            seen["voice"] = voice
            return b"FAKE-MP3"

        audio, _ = blanc_voice.synthesize_tts(
            "**Hello** bro ```code```", runner=runner)
        self.assertEqual(audio, b"FAKE-MP3")
        self.assertIn("Hello bro", seen["text"])
        self.assertNotIn("code", seen["text"].replace(
            "Code chat me bhej diya hai", ""))

    def test_transcribe_no_key_message(self):
        text, message = blanc_voice.transcribe_audio(b"audio", env={})
        self.assertIsNone(text)
        self.assertIn("WHISPER_API_KEY", message)
        self.assertIn("text me likh", message)

    def test_transcribe_mocked_transport(self):
        calls = {}

        def transport(url, headers, body):
            calls["url"] = url
            calls["headers"] = headers
            calls["body"] = body
            return {"text": "bug bounty check karo bro"}

        text, _ = blanc_voice.transcribe_audio(
            b"OGGDATA", filename="voice.ogg",
            env={"WHISPER_API_KEY": "whisper-secret-9999"},
            transport=transport, language="hi-IN")
        self.assertEqual(text, "bug bounty check karo bro")
        self.assertTrue(calls["url"].endswith("/audio/transcriptions"))
        self.assertIn(b"OGGDATA", calls["body"])
        self.assertIn(b"whisper-1", calls["body"])
        self.assertIn(b'name="language"', calls["body"])
        self.assertNotIn("whisper-secret-9999", text)

    def test_transcribe_openai_key_fallback_and_empty(self):
        text, message = blanc_voice.transcribe_audio(
            b"", env={"OPENAI_API_KEY": "x"})
        self.assertIsNone(text)
        self.assertIn("khaali", message)
        self.assertTrue(blanc_voice.whisper_configured(
            {"OPENAI_API_KEY": "x"}))
        self.assertFalse(blanc_voice.whisper_configured({}))

    def test_voice_status_no_secret(self):
        status = blanc_voice.voice_status(
            {"WHISPER_API_KEY": "whisper-secret-9999"})
        self.assertTrue(status["whisper"])
        self.assertNotIn("whisper-secret-9999", json.dumps(status))


# ------------------------------------------------------------------ web app
class VoiceWebCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env_path = Path(self.tmp.name) / ".env"
        self.server = None
        self.thread = None

    def tearDown(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        self.tmp.cleanup()

    def start(self, **kwargs):
        kwargs.setdefault("env", {})
        kwargs.setdefault("env_path", self.env_path)
        self.server = blanc_webapp.make_server(
            host="127.0.0.1", port=0, **kwargs)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self.server

    def request(self, method, path, body=None):
        url = "http://127.0.0.1:%d%s" % (self.port, path)
        data = None
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers,
                                     method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()

    def test_voice_panel_present(self):
        page = blanc_webapp.render_page("")
        for needle in ('id="panel-voice"', 'data-panel="voice"',
                       'id="voice-start"', 'id="voice-end"',
                       'id="voice-mute"', 'id="voice-speaker"',
                       'id="voice-ptt"', 'id="voice-stop-speak"',
                       'id="voice-transcript"', 'id="voice-timer"',
                       'id="voice-mode"', 'id="voice-lang"',
                       'id="voice-voice"', 'id="voice-rate"',
                       'id="voice-pitch"', 'id="voice-approval"',
                       "SpeechRecognition", "speechSynthesis",
                       "Sun raha hu", "Soch raha hu", "Bol raha hu",
                       "Chrome ya Edge", "HTTPS"):
            self.assertIn(needle, page, needle)

    def test_page_js_syntax(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node nahi hai, JS syntax check skip")
        page = blanc_webapp.render_page("")
        scripts = re.findall(r"<script>(.*?)</script>", page, re.DOTALL)
        self.assertTrue(scripts)
        for script in scripts:
            with tempfile.NamedTemporaryFile(
                    "w", suffix=".js", delete=False,
                    encoding="utf-8") as fh:
                fh.write(script)
                name = fh.name
            result = subprocess.run([node, "--check", name],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_voice_settings_endpoints(self):
        self.start()
        status, _, raw = self.request("GET", "/api/voice/settings")
        self.assertEqual(status, 200)
        data = json.loads(raw)
        self.assertTrue(data["ok"])
        self.assertEqual(data["settings"]["language"], "hi-IN")
        status, _, raw = self.request("POST", "/api/voice/settings", {
            "language": "en-IN", "voice": "Test Voice", "rate": 1.4,
            "pitch": 0.8, "speaker": False})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw)["ok"])
        status, _, raw = self.request("GET", "/api/voice/settings")
        settings = json.loads(raw)["settings"]
        self.assertEqual(settings["language"], "en-IN")
        self.assertEqual(settings["voice"], "Test Voice")
        self.assertEqual(settings["rate"], 1.4)
        self.assertFalse(settings["speaker"])
        status, _, raw = self.request(
            "POST", "/api/voice/settings", {"language": "xx"})
        self.assertEqual(status, 400)

    def test_voice_tts_endpoint_runner_and_fallback(self):
        self.start(voice_tts_runner=lambda text, voice: b"MP3BYTES")
        status, headers, raw = self.request(
            "POST", "/api/voice/tts", {"text": "Radhe Radhe bro"})
        self.assertEqual(status, 200)
        self.assertIn("audio/mpeg", headers.get("Content-Type", ""))
        self.assertEqual(raw, b"MP3BYTES")

    def test_voice_tts_missing_dep_message(self):
        with mock.patch.object(blanc_voice, "edge_tts_available",
                               return_value=False):
            self.start()
            status, _, raw = self.request(
                "POST", "/api/voice/tts", {"text": "hello bro"})
        self.assertEqual(status, 503)
        data = json.loads(raw)
        self.assertEqual(data["fallback"], "browser")
        self.assertIn("edge-tts", data["error"])

    def test_voice_transcribe_endpoint(self):
        def transport(url, headers, body):
            return {"text": "aaj ka kaam batao"}

        self.start(env={"WHISPER_API_KEY": "whisper-secret-9999"},
                   voice_transcribe_transport=transport)
        status, _, raw = self.request("POST", "/api/voice/transcribe", {
            "audio_base64": base64.b64encode(b"OGG").decode(),
            "filename": "voice.ogg", "language": "hi-IN"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["text"], "aaj ka kaam batao")
        self.assertNotIn(b"whisper-secret-9999", raw)

    def test_voice_transcribe_no_key(self):
        self.start()
        status, _, raw = self.request("POST", "/api/voice/transcribe", {
            "audio_base64": base64.b64encode(b"OGG").decode()})
        self.assertEqual(status, 503)
        self.assertIn("WHISPER_API_KEY", json.loads(raw)["error"])

    def test_approval_wiring_in_call(self):
        server = self.start()
        broker = server.approval_broker
        result = {}

        def ask():
            result["approved"] = broker.request("mail bhejna hai", timeout=10)

        thread = threading.Thread(target=ask, daemon=True)
        thread.start()
        for _ in range(100):
            status, _, raw = self.request("GET", "/api/approval")
            pending = json.loads(raw)["pending"]
            if pending:
                break
            threading.Event().wait(0.05)
        self.assertIsNotNone(pending)
        self.assertIn("mail bhejna hai", pending["description"])
        status, _, raw = self.request(
            "POST", "/api/approval", {"approved": True})
        self.assertTrue(json.loads(raw)["ok"])
        thread.join(timeout=10)
        self.assertTrue(result["approved"])


# ------------------------------------------------------------------ telegram
TG_ENV = {"TELEGRAM_BOT_TOKEN": "tg-secret-token",
          "TELEGRAM_ALLOWED_USER_ID": "12345"}


def tg_voice_update(user_id=12345):
    return {"update_id": 7, "message": {
        "from": {"id": user_id}, "chat": {"id": 999},
        "voice": {"file_id": "voice-file-1", "duration": 3}}}


class TestTelegramVoice(unittest.TestCase):
    def make_client(self, sent):
        def transport(method, params):
            sent.append((method, params))
            if method == "getFile":
                return {"ok": True,
                        "result": {"file_path": "voice/file_1.ogg"}}
            return {"ok": True, "result": {}}

        return blanc_telegram.TelegramClient(
            TG_ENV, transport=transport,
            download_transport=lambda path: b"OGGDATA",
            upload_transport=lambda m, p, f, name, data:
                sent.append((m, p, name, data)) or {"ok": True})

    def test_voice_note_transcribed_and_voice_reply(self):
        sent = []
        client = self.make_client(sent)
        blanc_telegram._handle_update(
            client, lambda text: "ho gaya bro: " + text, tg_voice_update(),
            voice_transcriber=lambda audio, name: ("bug check karo", "ok"),
            voice_synthesizer=lambda text: (b"MP3REPLY", "ok"))
        methods = [item[0] for item in sent]
        self.assertIn("getFile", methods)
        self.assertIn("sendMessage", methods)
        self.assertIn("sendVoice", methods)
        message = [item[1] for item in sent if item[0] == "sendMessage"][0]
        self.assertIn("bug check karo", message["text"])

    def test_voice_note_no_whisper_polite_reply(self):
        sent = []
        client = self.make_client(sent)
        blanc_telegram._handle_update(
            client, lambda text: "x", tg_voice_update(),
            voice_transcriber=lambda audio, name: (
                None, "Bro, WHISPER_API_KEY setup nahi hai, text me likh do."),
            voice_synthesizer=None)
        texts = [p["text"] for m, p in sent if m == "sendMessage"]
        self.assertTrue(any("text me likh" in t for t in texts))

    def test_voice_note_outsider_ignored(self):
        sent = []
        client = self.make_client(sent)
        blanc_telegram._handle_update(
            client, lambda text: "x", tg_voice_update(user_id=555),
            voice_transcriber=lambda audio, name: ("hello", "ok"))
        self.assertEqual(sent, [])


# ------------------------------------------------------------------ whatsapp
WA_ENV = {"WHATSAPP_TOKEN": "wa-secret-token",
          "WHATSAPP_PHONE_NUMBER_ID": "111",
          "WHATSAPP_VERIFY_TOKEN": "verify-me",
          "WHATSAPP_ALLOWED_NUMBERS": "919876543210"}


def wa_audio_payload(number="919876543210"):
    return {"entry": [{"changes": [{"value": {
        "contacts": [{"wa_id": number, "profile": {"name": "Lavish"}}],
        "messages": [{"from": number, "id": "wamid.1", "type": "audio",
                      "audio": {"id": "media-1",
                                "mime_type": "audio/ogg; codecs=opus"}}],
    }}]}]}


class TestWhatsAppVoice(unittest.TestCase):
    def make_client(self, sent):
        def transport(url, headers, data):
            sent.append((url, json.loads(data.decode("utf-8"))))
            return {"messages": [{"id": "out-1"}]}

        def get_transport(url, headers):
            if "lookaside" in url:
                return b"OGGDATA"
            if url.endswith("/media-1"):
                return {"url": "https://lookaside.example/media-1",
                        "mime_type": "audio/ogg"}
            return b"OGGDATA"

        def upload_transport(url, headers, data, filename, mime):
            sent.append(("upload", filename, data))
            return {"id": "media-out-1"}

        return blanc_whatsapp.WhatsAppClient(
            WA_ENV, transport=transport, get_transport=get_transport,
            upload_transport=upload_transport)

    def test_parse_audio_messages(self):
        items = blanc_whatsapp.parse_audio_messages(wa_audio_payload())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["media_id"], "media-1")
        self.assertEqual(items[0]["from"], "919876543210")
        self.assertEqual(blanc_whatsapp.parse_audio_messages(None), [])

    def test_voice_note_transcribed_and_voice_reply(self):
        sent = []
        bot = blanc_whatsapp.WhatsAppBot(
            lambda text, mode: "ho gaya bro: " + text, WA_ENV,
            client=self.make_client(sent),
            voice_transcriber=lambda audio, name: ("bug check karo", "ok"),
            voice_synthesizer=lambda text: (b"MP3REPLY", "ok"))
        result = bot.handle_payload(wa_audio_payload())
        self.assertTrue(result["ok"])
        self.assertEqual(result["handled"], 1)
        self.assertTrue(any("bug check karo" in r
                            for r in result["replies"]))
        payloads = [item[1] for item in sent if isinstance(item[1], dict)]
        self.assertTrue(any(p.get("type") == "audio" for p in payloads))

    def test_voice_note_no_whisper_polite_reply(self):
        sent = []
        bot = blanc_whatsapp.WhatsAppBot(
            lambda text, mode: "x", WA_ENV,
            client=self.make_client(sent),
            voice_transcriber=lambda audio, name: (
                None, "Bro, WHISPER_API_KEY setup nahi hai, text me likh do."),
            voice_synthesizer=lambda text: (None, "nahi"))
        result = bot.handle_payload(wa_audio_payload())
        self.assertEqual(result["handled"], 1)
        self.assertTrue(any("text me likh" in r
                            for r in result["replies"]))

    def test_voice_note_outsider_blocked(self):
        sent = []
        bot = blanc_whatsapp.WhatsAppBot(
            lambda text, mode: "x", WA_ENV,
            client=self.make_client(sent),
            voice_transcriber=lambda audio, name: ("hello", "ok"),
            voice_synthesizer=lambda text: (None, "nahi"))
        result = bot.handle_payload(wa_audio_payload(number="911111111111"))
        self.assertEqual(result["handled"], 0)
        self.assertEqual(result["blocked"], 1)
        self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
