"""Blanc settings — custom API providers aur connectors, sirf local .env me.

Rules (kabhi mat todo):
- API key sirf local .env file me rehti hai. UI ko hamesha masked key
  milti hai (****last4), poori key kabhi bahar nahi jati, kabhi print
  nahi hoti, error message me bhi nahi.
- Sirf Python standard library. Windows ki halki machine par bhi chale.
- Provider presets blanc.py ke PRESETS jaise hi hain (gemini/groq/
  openrouter/openai), uske upar teen custom slots: custom, custom2,
  custom3 (env prefix CUSTOM/CUSTOM2/CUSTOM3, har ek ke _NAME,
  _BASE_URL, _API_KEY, _MODEL).

Public API:
    mask_key(key) -> str
    read_env_file(path) -> dict
    write_env_values(path, values) -> None
    PROVIDER_PRESETS -> dict
    provider_settings(env) -> list[dict]   (masked, kabhi poori key nahi)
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
# blanc.py ke PRESETS se mirror. base_env/name_env extra hain taaki UI se
# preset ka base_url/naam badla ja sake aur .env me save ho; blanc.py inhe
# abhi nahi padhta (wo preset base_url hi use karta hai), isliye preset
# base_url badalna tabhi asar karega jab blanc.py use padhega. Custom
# slots ka base_url hamesha .env se aata hai.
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

# Canonical order — BLANC_PROVIDERS me na aaye hue providers is order me
# peeche judte hain.
KNOWN_PROVIDER_IDS = tuple(PROVIDER_PRESETS.keys())
DEFAULT_ORDER = ("gemini", "groq", "openrouter", "openai", "nvidia", "custom")

CLEAR_KEY = "__CLEAR__"


# ------------------------------------------------------------------ masking
def mask_key(key):
    """Key ko UI ke liye mask karo: '' khaali par, warna **** + last 4.

    Bahut chhoti key (4 ya usse kam) poori mask hoti hai, taaki uska
    koi hissa bhi na dikhe.
    """
    key = str(key or "").strip()
    if not key:
        return ""
    if len(key) <= 4:
        return "****"
    return "****" + key[-4:]


def _scrub(text, secret):
    """Message me se secret hata do (error me key leak na ho)."""
    text = str(text or "")
    secret = str(secret or "").strip()
    if secret:
        text = text.replace(secret, "****")
    return text


# ------------------------------------------------------------------ .env IO
def read_env_file(path):
    """Simple .env parser -> dict. File na ho to khaali dict.

    Comments (#...) aur khaali lines ignore hoti hain. Value ke aas-paas
    ke quotes hat jate hain. 'export KEY=value' bhi chalega.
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
    # Space, # ya quote ho to double-quote me band karo, warna plain.
    if re.search(r'[\s#"\'\\]', value):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return value


def write_env_values(path, values):
    """KEY=value jodiyon ko .env me likho, baaki file jaisi hai waisi rakho.

    - Dusri lines aur comments preserve rehte hain.
    - Jo key pehle se hai wo wahin update hoti hai (duplicate ho to
      pehli update, baaki duplicate lines hat jati hain taaki purani
      value baad me jeet na jaye).
    - Nayi key file ke end me judti hai. File na ho to ban jati hai.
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
            # duplicate purani line chhod do
            continue
        out.append(line)

    for key, val in remaining.items():
        out.append(f"{key}={_format_env_value(val)}")

    if env_path.parent and str(env_path.parent) not in ("", "."):
        env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(out) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ providers
def _parse_order(env):
    """BLANC_PROVIDERS se order nikalo; na ho to default order."""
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
    """Ek provider ke asal (unmasked) values — sirf andar ke use ke liye."""
    preset = PROVIDER_PRESETS[pid]
    env = env or {}
    name = str(env.get(preset["name_env"], "") or "").strip() or preset["name"]
    base_url = str(env.get(preset["base_env"], "") or "").strip() or preset["base_url"]
    model = str(env.get(preset["model_env"], "") or "").strip() or preset["model"]
    api_key = str(env.get(preset["key_env"], "") or "").strip()
    return {"name": name, "base_url": base_url, "model": model, "api_key": api_key}


def provider_settings(env):
    """Saare providers ki masked settings list.

    Pehle BLANC_PROVIDERS wale order me, phir bache hue known providers.
    Har item: {id, name, base_url, model, key_masked, configured, custom}.
    Poori API key isme KABHI nahi hoti.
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
            f"{pid} ka base_url galat hai bro — http:// ya https:// se shuru "
            "hone wala poora URL daalo."
        )


def save_provider_settings(env_path, payload):
    """Settings payload ko .env me save karo, masked settings wapas do.

    payload: {"order": [ids...],
              "providers": {id: {"name"?, "base_url"?, "model"?, "api_key"?}}}
    - api_key khaali/missing = purani key waisi hi rakho.
    - api_key == "__CLEAR__" = key saaf kar do.
    - Galat id / galat base_url / key ke saath khaali model -> ValueError,
      aur kuch bhi save nahi hota (pehle poora validate, phir likho).
    """
    if not isinstance(payload, dict):
        raise ValueError("Settings payload galat hai bro — dict bhejo.")
    current = read_env_file(env_path)

    # ---- order validate
    if payload.get("order") is None:
        order = _parse_order(current)
    else:
        raw_order = payload["order"]
        if isinstance(raw_order, str):
            raw_order = [p for p in raw_order.split(",")]
        if not isinstance(raw_order, (list, tuple)) or not raw_order:
            raise ValueError("Provider order khaali hai bro — kam se kam ek provider rakho.")
        order = []
        for part in raw_order:
            pid = str(part).strip().lower()
            if pid not in PROVIDER_PRESETS:
                raise ValueError(f"Unknown provider id: {pid!r} — ye nahi chalega bro.")
            if pid not in order:
                order.append(pid)

    providers = payload.get("providers") or {}
    if not isinstance(providers, dict):
        raise ValueError("providers wala hissa galat hai bro — dict bhejo.")

    # ---- pehle sab validate karo, values banao; file baad me likho
    values = {"BLANC_PROVIDERS": ",".join(order)}
    for raw_pid, fields in providers.items():
        pid = str(raw_pid).strip().lower()
        if pid not in PROVIDER_PRESETS:
            raise ValueError(f"Unknown provider id: {raw_pid!r} — ye nahi chalega bro.")
        if fields is None:
            continue
        if not isinstance(fields, dict):
            raise ValueError(f"{pid} ki settings galat hain bro — dict bhejo.")
        preset = PROVIDER_PRESETS[pid]
        existing = _provider_values(current, pid)

        if "name" in fields and fields["name"] is not None:
            values[preset["name_env"]] = str(fields["name"]).strip()

        if "base_url" in fields and fields["base_url"] is not None:
            base_url = str(fields["base_url"]).strip().rstrip("/")
            if base_url:
                _validate_base_url(pid, base_url)
            # khaali base_url: custom ke liye saaf, preset ke liye default par wapas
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
                        f"{pid} ke liye model khaali hai bro — key ke saath "
                        "model ka naam bhi daalo."
                    )
                effective_base = (
                    str(fields.get("base_url") or "").strip()
                    or existing["base_url"]
                )
                if not effective_base:
                    raise ValueError(
                        f"{pid} ke liye base_url khaali hai bro — key ke saath "
                        "base_url bhi daalo."
                    )
                values[preset["key_env"]] = api_key
            # khaali api_key = purani key rakho, kuch mat likho

    write_env_values(env_path, values)
    return provider_settings(read_env_file(env_path))


# ------------------------------------------------------------------ test ping
def _default_transport(url, headers, data_bytes):
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore") or "{}")


def test_connection(provider, transport=None):
    """Provider ko chhota sa ping bhejo: {ok, message}.

    provider: {"base_url": ..., "model": ..., "api_key": ...}
    transport(url, headers, data_bytes) -> dict inject kar sakte ho
    (tests ke liye). Default urllib se {base_url}/chat/completions par
    tiny ping jata hai. Message me key kabhi nahi aati.
    """
    provider = dict(provider or {})
    base_url = str(provider.get("base_url", "") or "").strip().rstrip("/")
    model = str(provider.get("model", "") or "").strip()
    api_key = str(provider.get("api_key", "") or provider.get("key", "") or "").strip()

    if not base_url:
        return {"ok": False, "message": "Base URL khaali hai bro — pehle base_url daalo."}
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"ok": False, "message": "Base URL galat hai bro — http:// ya https:// wala poora URL daalo."}
    if not model:
        return {"ok": False, "message": "Model khaali hai bro — model ka naam daalo."}
    if not api_key:
        return {"ok": False, "message": "API key khaali hai bro — pehle key daalo, phir test karo."}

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
        message = f"Provider ne mana kiya (HTTP {exc.code})."
        if detail:
            message += " " + _scrub(detail, api_key).strip()
        return {"ok": False, "message": message[:300]}
    except Exception as exc:  # network, timeout, galat JSON — sab yahan
        return {"ok": False, "message": ("Connection fail ho gaya bro: "
                                         + _scrub(str(exc), api_key))[:300]}

    if isinstance(data, dict) and data.get("error"):
        err = data["error"]
        detail = err.get("message") if isinstance(err, dict) else str(err)
        return {"ok": False,
                "message": ("Provider error: " + _scrub(detail or "unknown", api_key))[:300]}
    if isinstance(data, dict) and data.get("choices"):
        return {"ok": True, "message": f"Connection chal gaya bro — {model} jawab de raha hai."}
    # Kuch providers ping par choices nahi bhi bhejte; jawab aaya matlab
    # server zinda hai, par pakka nahi — saaf bolo.
    return {"ok": False,
            "message": "Provider se jawab aaya par samajh nahi aaya bro — model/base_url check karo."}


# ------------------------------------------------------------------ models fetch
def _models_url(base_url):
    """Base URL se /models wala URL banao.

    User ne galti se .../chat/completions ya .../models tak ka URL
    daal diya ho to use saaf karke sahi jagah pahuncho.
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
    """Provider ke jawab se model id ki saaf list nikalo.

    Aam shape: {"data": [{"id": "..."}]}. Kuch providers {"models": [...]}
    ya seedhi list bhejte hain, kuch item sirf string hota hai. Duplicate
    hatao, order waisa hi rakho jaisa provider ne diya.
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
        # Gemini style "models/gemini-..." aaye to prefix hatao, chat
        # completions me bina prefix wala naam chalta hai.
        if mid.startswith("models/"):
            mid = mid[len("models/"):]
        if mid and mid not in ids:
            ids.append(mid)
    return ids


def fetch_models(provider, transport=None):
    """Provider se model list fetch karo: {ok, models, count, message}.

    provider: {"base_url": ..., "api_key": ...} — key sirf Authorization
    header me server-side jati hai, jawab/message me kabhi nahi aati.
    transport(url, headers) -> dict inject kar sakte ho (tests ke liye).
    GET {base_url}/models chalta hai (OpenAI-compatible tareeka).
    """
    provider = dict(provider or {})
    base_url = str(provider.get("base_url", "") or "").strip().rstrip("/")
    api_key = str(provider.get("api_key", "") or provider.get("key", "") or "").strip()

    def fail(message):
        return {"ok": False, "models": [], "count": 0,
                "message": _scrub(message, api_key)[:300]}

    if not base_url:
        return fail("Base URL khaali hai bro — pehle base_url daalo, "
                    "phir Models fetch karo.")
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return fail("Base URL galat hai bro — http:// ya https:// wala "
                    "poora URL daalo, jaise https://integrate.api.nvidia.com/v1")
    if not api_key:
        return fail("API key khaali hai bro — pehle key daalo (ya Save karke "
                    "rakho), phir Models fetch karo.")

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
            message = ("Key galat lagti hai bro (HTTP "
                       f"{exc.code}) — sahi API key daalo, phir fetch karo.")
        elif exc.code == 404:
            message = ("Is provider par /models wala rasta nahi mila bro "
                       "(HTTP 404) — base_url check karo, ya model ka naam "
                       "haath se likh do.")
        elif exc.code == 429:
            message = ("Provider ne limit laga di bro (HTTP 429) — thodi "
                       "der baad dobara fetch karo, ya model haath se likho.")
        else:
            message = f"Provider ne mana kiya (HTTP {exc.code})."
        if detail and exc.code not in (401, 403):
            message += " " + detail.strip()
        return fail(message)
    except Exception as exc:  # network, timeout, galat JSON — sab yahan
        return fail("Model fetch nahi ho paya bro — net ya base_url "
                    f"check karo: {exc}")

    if isinstance(data, dict) and data.get("error"):
        err = data["error"]
        detail = err.get("message") if isinstance(err, dict) else str(err)
        return fail("Provider error: " + str(detail or "unknown"))

    models = _parse_model_ids(data)
    if not models:
        return fail("Provider se jawab aaya par model list khaali hai bro — "
                    "base_url/key check karo, ya model ka naam haath se likho.")
    return {
        "ok": True,
        "models": models,
        "count": len(models),
        "message": f"{len(models)} model mil gaye bro — neeche se select karo, "
                   "phir Save dabao.",
    }


# ------------------------------------------------------------------ connectors
def _has(env, *names):
    return all(str((env or {}).get(name, "") or "").strip() for name in names)


def connector_status(env):
    """Connectors ki haalat: [{id, label, configured, hint}].

    Sirf ye batata hai ki .env me zaroori cheezein hain ya nahi —
    koi secret value kabhi bahar nahi jati.
    """
    env = dict(env or {})
    return [
        {
            "id": "gmail",
            "label": "Gmail",
            "configured": _has(env, "GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"),
            "hint": ".env me GMAIL_ADDRESS aur GMAIL_APP_PASSWORD (Google App Password) daalo bro.",
        },
        {
            "id": "github",
            "label": "GitHub",
            "configured": _has(env, "GITHUB_TOKEN"),
            "hint": ".env me GITHUB_TOKEN daalo bro (GitHub Settings > Developer settings se banta hai).",
        },
        {
            "id": "calendar",
            "label": "Google Calendar",
            "configured": _has(env, "GOOGLE_CALENDAR_ICS_URL") or _has(env, "GOOGLE_CLIENT_ID"),
            "hint": ".env me GOOGLE_CALENDAR_ICS_URL (secret iCal link) ya GOOGLE_CLIENT_ID daalo bro.",
        },
        {
            "id": "drive",
            "label": "Google Drive",
            "configured": _has(env, "GOOGLE_CLIENT_ID"),
            "hint": ".env me GOOGLE_CLIENT_ID (aur secret) daal ke Google login karo bro.",
        },
        {
            "id": "docs",
            "label": "Google Docs",
            "configured": _has(env, "GOOGLE_CLIENT_ID"),
            "hint": "Drive wala hi Google login Docs ke liye bhi chalega bro — GOOGLE_CLIENT_ID daalo.",
        },
        {
            "id": "x",
            "label": "X (Twitter)",
            "configured": _has(env, "X_API_KEY", "X_API_SECRET",
                               "X_ACCESS_TOKEN", "X_ACCESS_SECRET"),
            "hint": ".env me X ki chaaro keys daalo bro: X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET.",
        },
        {
            "id": "telegram",
            "label": "Telegram",
            "configured": _has(env, "TELEGRAM_BOT_TOKEN", "TELEGRAM_ALLOWED_USER_ID"),
            "hint": ".env me TELEGRAM_BOT_TOKEN (@BotFather se) aur TELEGRAM_ALLOWED_USER_ID (tumhari id) daalo bro.",
        },
        {
            "id": "whatsapp",
            "label": "WhatsApp",
            "configured": _has(env, "WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID",
                               "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_ALLOWED_NUMBERS"),
            "hint": ".env me WHATSAPP_TOKEN, WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_VERIFY_TOKEN aur WHATSAPP_ALLOWED_NUMBERS daalo bro (Meta developer app se milta hai).",
        },
    ]


def saved_provider_key(env, pid):
    """Saved key andar ke use ke liye (test ping). UI ko kabhi mat do."""
    pid = str(pid or "").strip().lower()
    if pid not in PROVIDER_PRESETS:
        return ""
    return _provider_values(env or {}, pid)["api_key"]


def saved_provider(env, pid):
    """Saved provider ke asal values andar ke use ke liye (test ping)."""
    pid = str(pid or "").strip().lower()
    if pid not in PROVIDER_PRESETS:
        return None
    values = _provider_values(env or {}, pid)
    values["id"] = pid
    return values
