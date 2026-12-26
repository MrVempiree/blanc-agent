"""Blanc settings — custom API providers and connectors, local .env only.

Rules (never break these):
- The API key lives only in the local .env file. The UI always gets
  a masked key (****last4); the full key never leaves, is never
  printed, and never appears in error messages.
- Python standard library only, so it runs on modest Windows machines.
- Provider presets mirror the PRESETS in blanc.py (gemini/groq/
  openrouter/openai), plus three custom slots: custom, custom2,
  custom3 (env prefixes CUSTOM/CUSTOM2/CUSTOM3, each with _NAME,
  _BASE_URL, _API_KEY, _MODEL).

Public API:
    mask_key(key) -> str
    read_env_file(path) -> dict
    write_env_values(path, values) -> None
    PROVIDER_PRESETS -> dict
    provider_settings(env) -> list[dict]   (masked, never the full key)
    save_provider_settings(env_path, payload) -> list[dict] (masked)
    test_connection(provider, transport=None) -> {"ok": bool, "message": str}
    fetch_models(provider, transport=None) -> {"ok", "models", "count", "message"}
    connector_status(env) -> list[dict]
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# ------------------------------------------------------------------ presets
# Mirrors the PRESETS in blanc.py. base_env/name_env are extra so the
# preset base_url/name can be changed from the UI and saved to .env;
# blanc.py does not read them yet (it uses the preset base_url), so
# changing a preset base_url only takes effect once blanc.py reads it.
# Custom slots always take their base_url from .env.
PROVIDER_PRESETS = {
    "gemini": {
        "name": "Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-flash",
        "key_env": "GEMINI_API_KEY",
        "model_env": "GEMINI_MODEL",
        "base_env": "GEMINI_BASE_URL",
        "name_env": "GEMINI_NAME",
        "custom": False,
    },
    "groq": {
        "name": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
        "key_env": "GROQ_API_KEY",
        "model_env": "GROQ_MODEL",
        "base_env": "GROQ_BASE_URL",
        "name_env": "GROQ_NAME",
        "custom": False,
    },
    "openrouter": {
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "meta-llama/llama-3.3-70b-instruct:free",
        "key_env": "OPENROUTER_API_KEY",
        "model_env": "OPENROUTER_MODEL",
        "base_env": "OPENROUTER_BASE_URL",
        "name_env": "OPENROUTER_NAME",
        "custom": False,
    },
    "openai": {
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "key_env": "OPENAI_API_KEY",
        "model_env": "OPENAI_MODEL",
        "base_env": "OPENAI_BASE_URL",
        "name_env": "OPENAI_NAME",
        "custom": False,
    },
    "nvidia": {
        "name": "NVIDIA",
        "base_url": "https://integrate.api.nvidia.com/v1",
        "model": "qwen/qwen4-35b-a3b",
        "key_env": "NVIDIA_API_KEY",
        "model_env": "NVIDIA_MODEL",
        "base_env": "NVIDIA_BASE_URL",
        "name_env": "NVIDIA_NAME",
        "custom": False,
    },
    "custom": {
        "name": "Custom",
        "base_url": "",
        "model": "",
        "key_env": "CUSTOM_API_KEY",
        "model_env": "CUSTOM_MODEL",
        "base_env": "CUSTOM_BASE_URL",
        "name_env": "CUSTOM_NAME",
        "custom": True,
    },
    "custom2": {
        "name": "Custom 2",
        "base_url": "",
        "model": "",
        "key_env": "CUSTOM2_API_KEY",
        "model_env": "CUSTOM2_MODEL",
        "base_env": "CUSTOM2_BASE_URL",
        "name_env": "CUSTOM2_NAME",
        "custom": True,
    },
    "custom3": {
        "name": "Custom 3",
        "base_url": "",
        "model": "",
        "key_env": "CUSTOM3_API_KEY",
        "model_env": "CUSTOM3_MODEL",
        "base_env": "CUSTOM3_BASE_URL",
        "name_env": "CUSTOM3_NAME",
        "custom": True,
    },
}

# Canonical order — providers not listed in BLANC_PROVIDERS are
# appended in this order.
KNOWN_PROVIDER_IDS = tuple(PROVIDER_PRESETS.keys())
DEFAULT_ORDER = ("gemini", "groq", "openrouter", "openai", "nvidia", "custom")

CLEAR_KEY = "__CLEAR__"


# ------------------------------------------------------------------ masking
def mask_key(key):
    """Mask a key for the UI: '' when empty, otherwise **** + last 4.

    A very short key (4 characters or fewer) is masked entirely, so
    no part of it is visible.
    """
    key = str(key or "").strip()
    if not key:
        return ""
    if len(key) <= 4:
        return "****"
    return "****" + key[-4:]


def _scrub(text, secret):
    """Remove the secret from a message (so errors never leak the key)."""
    text = str(text or "")
    secret = str(secret or "").strip()
    if secret:
        text = text.replace(secret, "****")
    return text


# ------------------------------------------------------------------ .env IO
def read_env_file(path):
    """Simple .env parser -> dict. Empty dict if the file is missing.

    Comments (#...) and blank lines are ignored. Quotes around the
    value are stripped. 'export KEY=value' also works.
    """
    values = {}
    if not path:
        return values
    env_path = Path(path)
    try:
        lines = env_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return values
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export "):].lstrip()
        key, _, val = stripped.partition("=")
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            values[key] = val
    return values


def _format_env_value(value):
    value = "" if value is None else str(value)
    if value == "":
        return ""
    # Double-quote when there is a space, #, or quote; otherwise plain.
    if re.search(r'[\s#"\'\\]', value):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return value


def write_env_values(path, values):
    """Write KEY=value pairs to .env, keeping the rest of the file as-is.

    - Other lines and comments are preserved.
    - An existing key is updated in place (with duplicates, the first
      is updated and the rest are removed so an old value cannot win
      later).
    - A new key is appended at the end. The file is created if missing.
    """
    env_path = Path(path)
    values = {str(k): ("" if v is None else str(v)) for k, v in dict(values).items()}
    try:
        lines = env_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        lines = []

    remaining = dict(values)
    out = []
    for line in lines:
        stripped = line.strip()
        key = None
        if stripped and not stripped.startswith("#") and "=" in stripped:
            candidate = stripped
            if candidate.startswith("export "):
                candidate = candidate[len("export "):].lstrip()
            key = candidate.partition("=")[0].strip()
        if key and key in values:
            if key in remaining:
                out.append(f"{key}={_format_env_value(remaining.pop(key))}")
            # drop the duplicate old line
            continue
        out.append(line)

    for key, val in remaining.items():
        out.append(f"{key}={_format_env_value(val)}")

    if env_path.parent and str(env_path.parent) not in ("", "."):
        env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(out) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ providers
def _parse_order(env):
    """Read the order from BLANC_PROVIDERS; default order if unset."""
    raw = str((env or {}).get("BLANC_PROVIDERS", "") or "").strip()
    if not raw:
        return list(DEFAULT_ORDER)
    order = []
    for part in raw.split(","):
        pid = part.strip().lower()
        if pid in PROVIDER_PRESETS and pid not in order:
            order.append(pid)
    return order or list(DEFAULT_ORDER)


def _provider_values(env, pid):
    """A provider's real (unmasked) values — internal use only."""
    preset = PROVIDER_PRESETS[pid]
    env = env or {}
    name = str(env.get(preset["name_env"], "") or "").strip() or preset["name"]
    base_url = str(env.get(preset["base_env"], "") or "").strip() or preset["base_url"]
    model = str(env.get(preset["model_env"], "") or "").strip() or preset["model"]
    api_key = str(env.get(preset["key_env"], "") or "").strip()
    return {"name": name, "base_url": base_url, "model": model, "api_key": api_key}


def provider_settings(env):
    """Masked settings list for all providers.

    First in BLANC_PROVIDERS order, then the remaining known providers.
    Each item: {id, name, base_url, model, key_masked, configured, custom}.
    The full API key is NEVER in here.
    """
    env = dict(env or {})
    order = _parse_order(env)
    ordered_ids = order + [pid for pid in KNOWN_PROVIDER_IDS if pid not in order]
    result = []
    for pid in ordered_ids:
        values = _provider_values(env, pid)
        result.append({
            "id": pid,
            "name": values["name"],
            "base_url": values["base_url"],
            "model": values["model"],
            "key_masked": mask_key(values["api_key"]),
            "configured": bool(values["api_key"] and values["base_url"] and values["model"]),
            "custom": bool(PROVIDER_PRESETS[pid]["custom"]),
        })
    return result


def _validate_base_url(pid, base_url):
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(
            f"The base_url for {pid} is invalid — enter a full URL "
            "starting with http:// or https://."
        )


def save_provider_settings(env_path, payload):
    """Save a settings payload to .env and return the masked settings.

    payload: {"order": [ids...],
              "providers": {id: {"name"?, "base_url"?, "model"?, "api_key"?}}}
    - api_key empty/missing = keep the existing key as-is.
    - api_key == "__CLEAR__" = clear the key.
    - Invalid id / invalid base_url / empty model with a key ->
      ValueError, and nothing is saved (validate fully, then write).
    """
    if not isinstance(payload, dict):
        raise ValueError("Invalid settings payload — send a dict.")
    current = read_env_file(env_path)

    # ---- validate the order
    if payload.get("order") is None:
        order = _parse_order(current)
    else:
        raw_order = payload["order"]
        if isinstance(raw_order, str):
            raw_order = [p for p in raw_order.split(",")]
        if not isinstance(raw_order, (list, tuple)) or not raw_order:
            raise ValueError("The provider order is empty — keep at least one provider.")
        order = []
        for part in raw_order:
            pid = str(part).strip().lower()
            if pid not in PROVIDER_PRESETS:
                raise ValueError(f"Unknown provider id: {pid!r}.")
            if pid not in order:
                order.append(pid)

    providers = payload.get("providers") or {}
    if not isinstance(providers, dict):
        raise ValueError("Invalid providers section — send a dict.")

    # ---- validate everything and build values first; write the file after
    values = {"BLANC_PROVIDERS": ",".join(order)}
    for raw_pid, fields in providers.items():
        pid = str(raw_pid).strip().lower()
        if pid not in PROVIDER_PRESETS:
            raise ValueError(f"Unknown provider id: {raw_pid!r}.")
        if fields is None:
            continue
        if not isinstance(fields, dict):
            raise ValueError(f"Invalid settings for {pid} — send a dict.")
        preset = PROVIDER_PRESETS[pid]
        existing = _provider_values(current, pid)

        if "name" in fields and fields["name"] is not None:
            values[preset["name_env"]] = str(fields["name"]).strip()

        if "base_url" in fields and fields["base_url"] is not None:
            base_url = str(fields["base_url"]).strip().rstrip("/")
            if base_url:
                _validate_base_url(pid, base_url)
            # empty base_url: cleared for custom, back to default for presets
            values[preset["base_env"]] = base_url

        model_given = "model" in fields and fields["model"] is not None
        model = str(fields["model"]).strip() if model_given else existing["model"]
        if model_given:
            values[preset["model_env"]] = model

        if "api_key" in fields and fields["api_key"] is not None:
            api_key = str(fields["api_key"]).strip()
            if api_key == CLEAR_KEY:
                values[preset["key_env"]] = ""
            elif api_key:
                effective_model = model or preset["model"]
                if not effective_model:
                    raise ValueError(
                        f"The model for {pid} is empty — enter a model "
                        "name along with the key."
                    )
                effective_base = (
                    str(fields.get("base_url") or "").strip()
                    or existing["base_url"]
                )
                if not effective_base:
                    raise ValueError(
                        f"The base_url for {pid} is empty — enter a "
                        "base_url along with the key."
                    )
                values[preset["key_env"]] = api_key
            # empty api_key = keep the existing key, write nothing

    write_env_values(env_path, values)
    return provider_settings(read_env_file(env_path))


# ------------------------------------------------------------------ test ping
def _default_transport(url, headers, data_bytes):
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore") or "{}")


def test_connection(provider, transport=None):
    """Send the provider a small ping: {ok, message}.

    provider: {"base_url": ..., "model": ..., "api_key": ...}
    transport(url, headers, data_bytes) -> dict can be injected
    (for tests). By default a tiny ping goes to
    {base_url}/chat/completions via urllib. The key never appears
    in the message.
    """
    provider = dict(provider or {})
    base_url = str(provider.get("base_url", "") or "").strip().rstrip("/")
    model = str(provider.get("model", "") or "").strip()
    api_key = str(provider.get("api_key", "") or provider.get("key", "") or "").strip()

    if not base_url:
        return {"ok": False, "message": "The base URL is empty — enter a base_url first."}
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"ok": False, "message": "The base URL is invalid — enter a full URL with http:// or https://."}
    if not model:
        return {"ok": False, "message": "The model is empty — enter a model name."}
    if not api_key:
        return {"ok": False, "message": "The API key is empty — enter a key first, then test."}

    url = base_url if base_url.endswith("/chat/completions") else base_url + "/chat/completions"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 5,
        "temperature": 0,
    }
    headers = {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + api_key,
    }
    send = transport or _default_transport
    try:
        data = send(url, headers, json.dumps(payload).encode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="ignore")[:200]
        except Exception:
            detail = ""
        message = f"The provider declined the request (HTTP {exc.code})."
        if detail:
            message += " " + _scrub(detail, api_key).strip()
        return {"ok": False, "message": message[:300]}
    except Exception as exc:  # network, timeout, invalid JSON — all land here
        return {"ok": False, "message": ("Connection failed: "
                                         + _scrub(str(exc), api_key))[:300]}

    if isinstance(data, dict) and data.get("error"):
        err = data["error"]
        detail = err.get("message") if isinstance(err, dict) else str(err)
        return {"ok": False,
                "message": ("Provider error: " + _scrub(detail or "unknown", api_key))[:300]}
    if isinstance(data, dict) and data.get("choices"):
        return {"ok": True, "message": f"Connection works — {model} is responding."}
    # Some providers do not send choices on a ping; a reply means the
    # server is alive, but it is not certain — say so clearly.
    return {"ok": False,
            "message": "The provider replied, but the response was not understood — check the model/base_url."}


# ------------------------------------------------------------------ models fetch
def _models_url(base_url):
    """Build the /models URL from a base URL.

    If the user mistakenly entered a URL ending in
    .../chat/completions or .../models, clean it up and land in the
    right place.
    """
    base = str(base_url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/models"):
        if base.endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
            break
    return base + "/models"


def _default_models_transport(url, headers):
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore") or "{}")


def _parse_model_ids(data):
    """Extract a clean list of model ids from the provider response.

    Usual shape: {"data": [{"id": "..."}]}. Some providers send
    {"models": [...]} or a plain list, and some items are just
    strings. Remove duplicates, keep the provider's order.
    """
    items = []
    if isinstance(data, dict):
        for key in ("data", "models", "items"):
            if isinstance(data.get(key), list):
                items = data[key]
                break
    elif isinstance(data, list):
        items = data
    ids = []
    for item in items or []:
        if isinstance(item, dict):
            mid = str(item.get("id") or item.get("name") or "").strip()
        else:
            mid = str(item or "").strip()
        # Strip a Gemini-style "models/gemini-..." prefix; chat
        # completions use the name without the prefix.
        if mid.startswith("models/"):
            mid = mid[len("models/"):]
        if mid and mid not in ids:
            ids.append(mid)
    return ids


def fetch_models(provider, transport=None):
    """Fetch the model list from the provider: {ok, models, count, message}.

    provider: {"base_url": ..., "api_key": ...} — the key only goes
    in the Authorization header server-side and never appears in the
    response/message. transport(url, headers) -> dict can be injected
    (for tests). Uses GET {base_url}/models (OpenAI-compatible).
    """
    provider = dict(provider or {})
    base_url = str(provider.get("base_url", "") or "").strip().rstrip("/")
    api_key = str(provider.get("api_key", "") or provider.get("key", "") or "").strip()

    def fail(message):
        return {"ok": False, "models": [], "count": 0,
                "message": _scrub(message, api_key)[:300]}

    if not base_url:
        return fail("The base URL is empty — enter a base_url first, "
                    "then fetch models.")
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return fail("The base URL is invalid — enter a full URL with "
                    "http:// or https://, e.g. https://integrate.api.nvidia.com/v1")
    if not api_key:
        return fail("The API key is empty — enter a key first (or save "
                    "one), then fetch models.")

    url = _models_url(base_url)
    headers = {"Accept": "application/json",
               "Authorization": "Bearer " + api_key}
    send = transport or _default_models_transport
    try:
        data = send(url, headers)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="ignore")[:200]
        except Exception:
            detail = ""
        if exc.code in (401, 403):
            message = ("The key looks invalid (HTTP "
                       f"{exc.code}) — enter a valid API key, then fetch again.")
        elif exc.code == 404:
            message = ("No /models endpoint was found on this provider "
                       "(HTTP 404) — check the base_url, or type the "
                       "model name manually.")
        elif exc.code == 429:
            message = ("The provider rate-limited the request (HTTP 429) "
                       "— fetch again in a little while, or type the "
                       "model manually.")
        else:
            message = f"The provider declined the request (HTTP {exc.code})."
        if detail and exc.code not in (401, 403):
            message += " " + detail.strip()
        return fail(message)
    except Exception as exc:  # network, timeout, invalid JSON — all land here
        return fail("Could not fetch models — check the network or "
                    f"base_url: {exc}")

    if isinstance(data, dict) and data.get("error"):
        err = data["error"]
        detail = err.get("message") if isinstance(err, dict) else str(err)
        return fail("Provider error: " + str(detail or "unknown"))

    models = _parse_model_ids(data)
    if not models:
        return fail("The provider replied, but the model list is empty — "
                    "check the base_url/key, or type the model name manually.")
    return {
        "ok": True,
        "models": models,
        "count": len(models),
        "message": f"Found {len(models)} models — select one below, "
                   "then press Save.",
    }


# ------------------------------------------------------------------ connectors
def _has(env, *names):
    return all(str((env or {}).get(name, "") or "").strip() for name in names)


def connector_status(env):
    """Connector status: [{id, label, configured, hint}].

    Only reports whether the required values are present in .env —
    no secret value ever leaves.
    """
    env = dict(env or {})
    return [
        {
            "id": "gmail",
            "label": "Gmail",
            "configured": _has(env, "GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"),
            "hint": "Add GMAIL_ADDRESS and GMAIL_APP_PASSWORD (Google App Password) to .env.",
        },
        {
            "id": "github",
            "label": "GitHub",
            "configured": _has(env, "GITHUB_TOKEN"),
            "hint": "Add GITHUB_TOKEN to .env (created under GitHub Settings > Developer settings).",
        },
        {
            "id": "calendar",
            "label": "Google Calendar",
            "configured": _has(env, "GOOGLE_CALENDAR_ICS_URL") or _has(env, "GOOGLE_CLIENT_ID"),
            "hint": "Add GOOGLE_CALENDAR_ICS_URL (secret iCal link) or GOOGLE_CLIENT_ID to .env.",
        },
        {
            "id": "drive",
            "label": "Google Drive",
            "configured": _has(env, "GOOGLE_CLIENT_ID"),
            "hint": "Add GOOGLE_CLIENT_ID (and its secret) to .env and sign in with Google.",
        },
        {
            "id": "docs",
            "label": "Google Docs",
            "configured": _has(env, "GOOGLE_CLIENT_ID"),
            "hint": "The same Google sign-in as Drive also works for Docs — add GOOGLE_CLIENT_ID.",
        },
        {
            "id": "x",
            "label": "X (Twitter)",
            "configured": _has(env, "X_API_KEY", "X_API_SECRET",
                               "X_ACCESS_TOKEN", "X_ACCESS_SECRET"),
            "hint": "Add all four X keys to .env: X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET.",
        },
        {
            "id": "telegram",
            "label": "Telegram",
            "configured": _has(env, "TELEGRAM_BOT_TOKEN", "TELEGRAM_ALLOWED_USER_ID"),
            "hint": "Add TELEGRAM_BOT_TOKEN (from @BotFather) and TELEGRAM_ALLOWED_USER_ID (your id) to .env.",
        },
        {
            "id": "whatsapp",
            "label": "WhatsApp",
            "configured": _has(env, "WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID",
                               "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_ALLOWED_NUMBERS"),
            "hint": "Add WHATSAPP_TOKEN, WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_VERIFY_TOKEN, and WHATSAPP_ALLOWED_NUMBERS to .env (from a Meta developer app).",
        },
    ]


def saved_provider_key(env, pid):
    """Saved key for internal use (test ping). Never give it to the UI."""
    pid = str(pid or "").strip().lower()
    if pid not in PROVIDER_PRESETS:
        return ""
    return _provider_values(env or {}, pid)["api_key"]


def saved_provider(env, pid):
    """Saved provider's real values for internal use (test ping)."""
    pid = str(pid or "").strip().lower()
    if pid not in PROVIDER_PRESETS:
        return None
    values = _provider_values(env or {}, pid)
    values["id"] = pid
    return values
