#!/usr/bin/env python3
"""Blanc voice — bolne layak text, optional edge-tts, optional Whisper.

Voice call ka asal kaam web app me browser karta hai (Web Speech API:
SpeechRecognition + speechSynthesis) — uske liye koi key nahi chahiye.
Ye module backend wale optional hisse sambhalta hai:

- clean_for_speech(text): markdown/code/link hata kar bolne layak text.
  Code block ki jagah "Code chat me bhej diya hai." bolta hai.
- synthesize_tts(text, env): edge-tts install ho to achhi quality wali
  awaaz ke mp3 bytes, warna saaf Hinglish message (browser TTS fallback).
- transcribe_audio(bytes, filename, env): OpenAI-compatible Whisper API
  (WHISPER_API_KEY ya OPENAI_API_KEY) se audio ko text. Key na ho to
  saaf Hinglish message — jhootha transcript kabhi nahi.
- voice_settings(env) / save_voice_settings(env_path, payload):
  bhasha, awaaz, speed, pitch, speaker — .env me BLANC_VOICE_* naam se.

Secrets: key sirf env se aati hai, kabhi return/log/error me nahi jati.
Sirf standard library. Transport injectable hai (tests ke liye).
"""
import importlib.util
import json
import re
import shutil
import urllib.error
import urllib.request
import uuid

LANGUAGES = ("hi-IN", "en-IN", "en-US", "auto")
DEFAULT_LANGUAGE = "hi-IN"
DEFAULT_EDGE_VOICE = "hi-IN-SwaraNeural"
MAX_TTS_CHARS = 3000
MAX_AUDIO_BYTES = 25 * 1024 * 1024  # Whisper ki aam limit

_NO_WHISPER = (
    "Bro, voice note samajhne ke liye Whisper key setup nahi hai. "
    ".env me WHISPER_API_KEY daalo (ya OPENAI_API_KEY chalegi), "
    "tab tak apna kaam text me likh kar bhejo."
)
_NO_EDGE_TTS = (
    "Bro, achhi quality wali awaaz ke liye edge-tts install nahi hai. "
    "Command chalao: pip install edge-tts — tab tak browser ki apni "
    "awaaz chalegi, wo bhi theek hai."
)


# --------------------------------------------------------------- saaf text
def clean_for_speech(text):
    """Markdown/code/link hata kar bolne layak saaf text banao.

    - Code block (```...```) -> "Code chat me bhej diya hai."
    - [text](url) -> sirf text; nanga URL -> "link chat me hai"
    - Heading/bold/italic/inline-code ke nishan hat-te hain
    - Table ki | wali lines seedhi line ban jati hain, separator gayab
    - Emoji aur bullet nishan hat-te hain, zyada khaali jagah simat jati hai
    """
    text = "" if text is None else str(text)
    # Code blocks pehle — andar ka kuch bhi bolna nahi hai.
    text = re.sub(r"```.*?```", " Code chat me bhej diya hai. ",
                  text, flags=re.DOTALL)
    text = re.sub(r"~~~.*?~~~", " Code chat me bhej diya hai. ",
                  text, flags=re.DOTALL)
    # Tasveer aur link: sirf dikhne wala text rakho.
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    # Nange URL bolne me ajeeb lagte hain.
    text = re.sub(r"https?://\S+", "link chat me hai", text)
    text = re.sub(r"\bwww\.\S+", "link chat me hai", text)
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        # Table separator line (|---|---|) poori hata do.
        if re.fullmatch(r"[|\s:\-]+", stripped) and "-" in stripped:
            continue
        # Table row: kinare wale | hatao, beech wale comma banao.
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            stripped = ", ".join(c for c in cells if c)
        # Heading, quote, bullet, number wale nishan.
        stripped = re.sub(r"^#{1,6}\s*", "", stripped)
        stripped = re.sub(r"^>\s?", "", stripped)
        stripped = re.sub(r"^[-*+]\s+", "", stripped)
        stripped = re.sub(r"^\d+[.)]\s+", "", stripped)
        lines.append(stripped)
    text = ". ".join(lines)
    # Bold/italic/inline-code/strikethrough ke nishan.
    text = re.sub(r"(\*\*|__)(.*?)\1", r"\2", text)
    text = re.sub(r"(\*|_)(.*?)\1", r"\2", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"~~(.*?)~~", r"\1", text)
    # Emoji aur doosre sajawati nishan awaaz me nahi chahiye.
    text = re.sub(
        r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"(\.\s*){2,}", ". ", text)
    text = text.replace(" .", ".").strip()
    return text


# --------------------------------------------------------------- settings
def _clamp_float(value, low, high, default):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def voice_settings(env):
    """Env se voice settings padho (hamesha sahi range me)."""
    env = env or {}
    language = str(env.get("BLANC_VOICE_LANG", "") or "").strip()
    if language not in LANGUAGES:
        language = DEFAULT_LANGUAGE
    speaker_raw = str(env.get("BLANC_VOICE_SPEAKER", "") or "").strip().lower()
    return {
        "language": language,
        "voice": str(env.get("BLANC_VOICE_NAME", "") or "").strip(),
        "rate": _clamp_float(env.get("BLANC_VOICE_RATE"), 0.5, 2.0, 1.0),
        "pitch": _clamp_float(env.get("BLANC_VOICE_PITCH"), 0.5, 2.0, 1.0),
        "speaker": speaker_raw not in ("0", "false", "no", "off", "band"),
        "edge_voice": (str(env.get("BLANC_EDGE_VOICE", "") or "").strip()
                       or DEFAULT_EDGE_VOICE),
    }


def save_voice_settings(env_path, payload):
    """Voice settings .env me save karo, saaf ki hui settings wapas do."""
    import blanc_settings
    payload = payload or {}
    current = voice_settings(blanc_settings.read_env_file(env_path))
    merged = dict(current)
    if "language" in payload:
        language = str(payload.get("language") or "").strip()
        if language not in LANGUAGES:
            raise ValueError(
                "Bhasha galat hai bro — hi-IN, en-IN, en-US ya auto chuno.")
        merged["language"] = language
    if "voice" in payload:
        merged["voice"] = str(payload.get("voice") or "").strip()[:120]
    if "rate" in payload:
        merged["rate"] = _clamp_float(payload.get("rate"), 0.5, 2.0, 1.0)
    if "pitch" in payload:
        merged["pitch"] = _clamp_float(payload.get("pitch"), 0.5, 2.0, 1.0)
    if "speaker" in payload:
        merged["speaker"] = bool(payload.get("speaker"))
    if "edge_voice" in payload:
        edge = str(payload.get("edge_voice") or "").strip()[:80]
        merged["edge_voice"] = edge or DEFAULT_EDGE_VOICE
    blanc_settings.write_env_values(env_path, {
        "BLANC_VOICE_LANG": merged["language"],
        "BLANC_VOICE_NAME": merged["voice"],
        "BLANC_VOICE_RATE": str(merged["rate"]),
        "BLANC_VOICE_PITCH": str(merged["pitch"]),
        "BLANC_VOICE_SPEAKER": "1" if merged["speaker"] else "0",
        "BLANC_EDGE_VOICE": merged["edge_voice"],
    })
    return merged


# --------------------------------------------------------------- status
def edge_tts_available():
    """edge-tts package ya command hai ya nahi (import kiye bina check)."""
    try:
        if importlib.util.find_spec("edge_tts") is not None:
            return True
    except (ImportError, ValueError):
        pass
    return shutil.which("edge-tts") is not None


def whisper_configured(env):
    env = env or {}
    return bool(str(env.get("WHISPER_API_KEY", "") or "").strip()
                or str(env.get("OPENAI_API_KEY", "") or "").strip())


def voice_status(env):
    """Web app ke liye voice ki haalat — koi secret isme kabhi nahi."""
    return {
        "settings": voice_settings(env),
        "browser_stt": True,   # browser ka SpeechRecognition, key nahi chahiye
        "browser_tts": True,   # browser ka speechSynthesis, key nahi chahiye
        "edge_tts": edge_tts_available(),
        "whisper": whisper_configured(env),
        "note": ("Voice call browser ki awaaz se bina key ke chalegi bro. "
                 "edge-tts ho to awaaz aur achhi hogi, Whisper key ho to "
                 "voice note bhi samajh aayega."),
    }


# --------------------------------------------------------------- TTS
def synthesize_tts(text, env=None, runner=None):
    """edge-tts se mp3 bytes banao. Return (bytes ya None, message).

    runner(text, voice) -> bytes inject kar sakte ho (tests ke liye).
    edge-tts na ho to (None, Hinglish message) — browser TTS fallback hai.
    """
    spoken = clean_for_speech(text)[:MAX_TTS_CHARS]
    if not spoken:
        return None, "Bolne ke liye kuch hai hi nahi bro."
    voice = voice_settings(env)["edge_voice"]
    if runner is not None:
        try:
            audio = runner(spoken, voice)
        except Exception as exc:
            return None, f"Awaaz nahi bani bro: {exc}"
        if audio:
            return bytes(audio), "Ho gaya bro."
        return None, "Awaaz khaali aayi bro, dobara try karo."
    if not edge_tts_available():
        return None, _NO_EDGE_TTS
    try:
        import asyncio
        import edge_tts  # type: ignore

        async def _make():
            chunks = []
            communicate = edge_tts.Communicate(spoken, voice)
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    chunks.append(chunk["data"])
            return b"".join(chunks)

        audio = asyncio.run(_make())
    except ImportError:
        return None, _NO_EDGE_TTS
    except Exception as exc:
        return None, f"Awaaz nahi bani bro: {exc}. Browser wali awaaz chalegi."
    if not audio:
        return None, "Awaaz khaali aayi bro, dobara try karo."
    return audio, "Ho gaya bro."


# --------------------------------------------------------------- Whisper
def _whisper_config(env):
    env = env or {}
    key = (str(env.get("WHISPER_API_KEY", "") or "").strip()
           or str(env.get("OPENAI_API_KEY", "") or "").strip())
    base = (str(env.get("WHISPER_BASE_URL", "") or "").strip()
            or str(env.get("OPENAI_BASE_URL", "") or "").strip()
            or "https://api.openai.com/v1").rstrip("/")
    model = (str(env.get("WHISPER_MODEL", "") or "").strip()
             or "whisper-1")
    return key, base, model


def _multipart_body(fields, file_field, filename, file_bytes,
                    content_type="application/octet-stream"):
    boundary = "blanc-" + uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(
            ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n"
             "%s\r\n" % (boundary, name, value)).encode("utf-8"))
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", filename or "audio.ogg")
    parts.append(
        ("--%s\r\nContent-Disposition: form-data; name=\"%s\"; "
         "filename=\"%s\"\r\nContent-Type: %s\r\n\r\n"
         % (boundary, file_field, safe_name, content_type)).encode("utf-8"))
    parts.append(bytes(file_bytes))
    parts.append(("\r\n--%s--\r\n" % boundary).encode("utf-8"))
    return b"".join(parts), "multipart/form-data; boundary=" + boundary


def _default_transport(url, headers, body):
    request = urllib.request.Request(url, data=body, headers=headers,
                                     method="POST")
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            parsed = json.loads(raw.decode("utf-8", "replace"))
        except (ValueError, UnicodeDecodeError):
            parsed = {}
        message = ""
        if isinstance(parsed, dict):
            error = parsed.get("error") or {}
            if isinstance(error, dict):
                message = str(error.get("message", "") or "")
        # Key error message me kabhi nahi jati.
        raise RuntimeError(
            "Whisper API ne mana kiya (HTTP %s)%s"
            % (exc.code, (": " + message) if message else ""))
    if not raw:
        return {}
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return {"text": raw.decode("utf-8", "replace")}
    return parsed if isinstance(parsed, dict) else {}


def transcribe_audio(audio_bytes, filename="audio.ogg", env=None,
                     transport=None, language=None):
    """Audio ko text banao (Whisper). Return (text ya None, message).

    Key na ho to (None, Hinglish message) — caller text mang lega.
    transport(url, headers, body_bytes) -> dict inject ho sakta hai.
    """
    if not audio_bytes:
        return None, "Audio khaali hai bro, dobara bhejo."
    if len(audio_bytes) > MAX_AUDIO_BYTES:
        return None, "Audio bahut bada hai bro, chhota voice note bhejo."
    key, base, model = _whisper_config(env)
    if not key:
        return None, _NO_WHISPER
    fields = {"model": model}
    lang = str(language or "").strip()
    if lang and lang != "auto":
        fields["language"] = lang.split("-")[0]
    body, content_type = _multipart_body(
        fields, "file", filename, audio_bytes)
    headers = {
        "Authorization": "Bearer " + key,
        "Content-Type": content_type,
    }
    url = base + "/audio/transcriptions"
    try:
        result = (transport or _default_transport)(url, headers, body)
    except Exception as exc:
        return None, f"Voice note samajh nahi aaya bro: {exc}"
    text = ""
    if isinstance(result, dict):
        text = str(result.get("text", "") or "").strip()
    if not text:
        return None, ("Voice note me kuch saaf sunai nahi diya bro, "
                      "dobara bolo ya text me likh do.")
    return text, "Ho gaya bro."
