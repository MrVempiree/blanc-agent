"""Blanc full web app — sirf standard library, mobile friendly, Hinglish UI.

Ek hi page par saare panels: Chat (+ character + mode), Settings (custom
API), Tools, Memory, Goals, Reminders/Scheduler, Paper Trading,
Documents, Connectors, Doctor, Backup aur Bug Bounty panel.

Connectors panel catalog-driven hai (blanc_catalog): category filter +
search, har connector ka card (status badge, chalu/band toggle, connect
form, test, disconnect) aur Custom Connector builder (apni API jodo,
endpoint yahi se chalao — write method par pehle confirm/approval).
Secret fields password box me aate hain, saved secret hamesha masked
dikhata hai, poora secret browser ko kabhi nahi jata. Catalog module
missing ho to purani status list par gir jata hai, page crash nahi hota.

Security:
- Default sirf localhost (127.0.0.1). LAN/VPS par chalana hai to .env me
  BLANC_WEB_PIN set karna hi padega — bina PIN ke non-localhost host par
  server start hi nahi hoga.
- PIN set ho to / aur saare /api/* (login chhod ke) bina sahi PIN ke
  401 dete hain. PIN header X-Blanc-Pin se ya /login page se cookie
  (blanc_pin) ban kar aata hai.
- /health aur /webhook/whatsapp PIN se bahar hain (WhatsApp ko webhook
  khula chahiye; uski apni verify/signature check bot karta hai).
- API keys Settings me hamesha masked dikhti hain, poori key browser ko
  kabhi nahi jati. Keys sirf local .env me rehti hain (blanc_settings).

Public API:
    ApprovalBroker (blanc_ui wala hi, wahan se import)
    make_server(host="127.0.0.1", port=8765, agent_runner=None,
                tools=None, memory=None, approval_broker=None, env=None,
                env_path=None, character_path=None, whatsapp_bot=None,
                doctor_fn=None, settings_tester=None,
                settings_models_fetcher=None,
                on_settings_saved=None, custom_store_path=None,
                on_connectors_changed=None) -> ThreadingHTTPServer

Full Permission Mode ka toggle Settings panel me hai (BLANC_FULL_PERMISSION,
default band); on karne par warning aati hai aur auto-approved kaam
workspace/audit_log.jsonl me likha jata hai, jo Settings me dikhta hai.
custom_store_path default .env ke paas wali custom_connectors.json hai
(project folder me wahi file). Usme custom connector ke secret rehte
hain — gitignore me hai, kisi ko bhejna mat.
    serve(host="127.0.0.1", port=8765, **kwargs)
    render_page(character_html="") -> str

tools/memory duck-typed hain: jo method hai wo chalega, jo nahi hai uska
panel saaf Hinglish me "setup nahi hai" bolega — page kabhi crash nahi
hoga. agent_runner runner(text) ya runner(text, mode) dono style chalega.
"""

import argparse
import base64
import hmac
import html
import inspect
import json
import os
import threading
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import blanc_settings

try:
    import blanc_voice
except Exception:  # voice module na ho to panel saaf bolega
    blanc_voice = None

try:
    import blanc_catalog
except Exception:  # catalog na ho to purani status list chalegi
    blanc_catalog = None

try:  # blanc_ui wala broker hi reuse karo, ek hi pattern rahe
    from blanc_ui import ApprovalBroker
except Exception:  # pragma: no cover - blanc_ui na ho to apni copy
    class ApprovalBroker:
        """UI approval ka pul: ek thread poochhta hai, browser jawab deta hai."""

        def __init__(self):
            self._lock = threading.Lock()
            self._turn = threading.Lock()
            self._pending = None
            self._event = None
            self._result = False
            self._counter = 0

        def request(self, description, timeout=120):
            with self._turn:
                event = threading.Event()
                with self._lock:
                    self._counter += 1
                    self._pending = {"id": self._counter,
                                     "description": str(description)}
                    self._event = event
                    self._result = False
                try:
                    if event.wait(timeout):
                        return self._result
                    return False
                finally:
                    with self._lock:
                        self._pending = None
                        self._event = None

        def pending(self):
            with self._lock:
                return dict(self._pending) if self._pending else None

        def resolve(self, approved):
            with self._lock:
                if self._pending is None or self._event is None:
                    return False
                self._result = bool(approved)
                self._event.set()
                return True


BASE_DIR = Path(__file__).resolve().parent
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
MODES = ("normal", "dev", "cyber", "research", "writing", "trade")
MAX_BODY = 5 * 1024 * 1024

_NO_RUNNER_REPLY = (
    "Abhi main jawab nahi de sakta bro, kyunki API key setup nahi hua hai. "
    "Settings panel me apni API key daalo (ya .env me), phir Blanc ko "
    "dobara start karo — phir main chat kar paunga."
)


# ------------------------------------------------------------------ helpers
def _call_runner(runner, message, mode):
    """runner(text) purana style aur runner(text, mode) naya, dono chalao."""
    try:
        params = list(inspect.signature(runner).parameters.values())
    except (TypeError, ValueError):
        params = None
    if params is not None:
        positional = [p for p in params
                      if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        variadic = any(p.kind == p.VAR_POSITIONAL for p in params)
        if variadic or len(positional) >= 2:
            return runner(message, mode)
        return runner(message)
    try:
        return runner(message, mode)
    except TypeError:
        return runner(message)


def _call_flexible(fn, *args):
    """Callable ko utne hi args do jitne wo leta hai (duck-typed hooks)."""
    try:
        params = list(inspect.signature(fn).parameters.values())
    except (TypeError, ValueError):
        return fn(*args)
    if any(p.kind == p.VAR_POSITIONAL for p in params):
        return fn(*args)
    positional = [p for p in params
                  if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
    return fn(*args[:len(positional)])


def _method(obj, name):
    fn = getattr(obj, name, None) if obj is not None else None
    return fn if callable(fn) else None


def _json_safe(value):
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        if isinstance(value, (list, tuple)):
            return [_json_safe(v) for v in value]
        if isinstance(value, dict):
            return {str(k): _json_safe(v) for k, v in value.items()}
        return str(value)


def _as_items(result):
    if result is None:
        return []
    if isinstance(result, (list, tuple)):
        return [_json_safe(item) for item in result]
    return [_json_safe(result)]


def _character_block(character_html):
    """Character embed: assets/blanc-character.html iframe srcdoc me.

    Design bilkul nahi chheda jata — file jaisi hai waisi escaped srcdoc
    me jati hai (blanc_ui wala hi tareeka). File na mile to CSS circle.
    """
    if character_html:
        escaped = html.escape(character_html, quote=True)
        return ('<iframe class="character-frame" title="Blanc character" '
                f'srcdoc="{escaped}"></iframe>')
    return ('<div class="character-circle" aria-label="Blanc character">'
            '<div class="eye eye-left"></div><div class="eye eye-right"></div>'
            '<div class="mouth"></div></div>')


def _read_character(character_path):
    if not character_path:
        return ""
    try:
        return Path(character_path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


# ---------------------------------------------------------- connectors helpers
def _catalog_module():
    """blanc_catalog module do, missing ho to None (page phir bhi chalega)."""
    global blanc_catalog
    if blanc_catalog is None:
        try:
            blanc_catalog = __import__("blanc_catalog")
        except Exception:
            blanc_catalog = None
    return blanc_catalog


_SECRET_KEYS = {
    "secret", "api_key", "apikey", "token", "password", "auth_secret",
    "access_token", "refresh_token", "client_secret", "credential",
    "credentials", "private_key", "app_password", "secret_value",
    "raw_value", "secret_key",
}


def _masked(value):
    text = str(value or "")
    if not text:
        return ""
    if text.startswith("****"):
        return text
    return "****" + text[-4:] if len(text) > 4 else "****"


def _scrub_secrets(value):
    """Response se secret value hatao — sirf masked roop ja sakta hai.

    Catalog/custom store jo bhi de, browser ko poora secret kabhi nahi
    jayega. 'value' key bhi tabhi rakho jab wo masked ho ya khaali ho.
    """
    if isinstance(value, dict):
        clean = {}
        for key, item in value.items():
            key_text = str(key)
            low = key_text.lower()
            if low in _SECRET_KEYS and isinstance(item, str) and item:
                clean[key_text] = _masked(item)
            elif low == "value" and isinstance(item, str) and item \
                    and not item.startswith("****"):
                # Field ki asal value hai ya nahi, ye aage normalize
                # karega (secret field ki value wahan gir jati hai).
                clean[key_text] = item
            else:
                clean[key_text] = _scrub_secrets(item)
        return clean
    if isinstance(value, (list, tuple)):
        return [_scrub_secrets(item) for item in value]
    return value


def _normalize_field(field):
    """Catalog field ko UI ke ek fix shape me lao, secret value gira do."""
    if not isinstance(field, dict):
        return None
    key = str(field.get("key") or field.get("name")
              or field.get("env") or field.get("env_name") or "").strip()
    if not key:
        return None
    secret = bool(field.get("secret") or field.get("is_secret")
                  or field.get("type") == "password")
    masked = str(field.get("masked") or field.get("value_masked")
                 or field.get("masked_value") or "")
    value = field.get("value", "")
    if secret:
        if not masked and value:
            masked = _masked(value)
        value = ""
    else:
        value = "" if value is None else str(value)
    return {
        "key": key,
        "name": key,
        "env": str(field.get("env") or field.get("env_name")
                   or field.get("env_key") or key),
        "label": str(field.get("label") or key),
        "secret": secret,
        "type": "password" if secret else str(field.get("type") or "text"),
        "required": bool(field.get("required")),
        "placeholder": str(field.get("placeholder") or ""),
        "help": str(field.get("help") or field.get("hint") or ""),
        "masked": masked,
        "value": value,
        "configured": bool(field.get("configured") or masked or value),
    }


def _normalize_connector(item):
    """Catalog connector ko UI/API ke ek fix shape me lao (masked only)."""
    if not isinstance(item, dict):
        return None
    cid = str(item.get("id") or item.get("connector_id") or "").strip()
    if not cid:
        return None
    fields = []
    for field in item.get("fields") or []:
        normalized = _normalize_field(field)
        if normalized:
            fields.append(normalized)
    status = str(item.get("status") or "").strip().lower()
    configured = bool(item.get("configured")) or status in (
        "configured", "ready", "connected")
    if status not in ("not_configured", "configured", "ready"):
        status = "configured" if configured else "not_configured"
        if status == "configured" and fields and all(
                f["configured"] for f in fields if f["required"]):
            status = "ready" if item.get("ready") else "configured"
    name = str(item.get("name") or item.get("label") or cid)
    # "test" config (auth header template wagera) browser ko nahi jati.
    clean = _scrub_secrets({
        key: val for key, val in item.items()
        if key not in ("fields", "value", "test")})
    clean.update({
        "id": cid,
        "name": name,
        "label": name,
        "category": str(item.get("category") or "Baaki"),
        "description": str(item.get("description") or item.get("hint")
                           or item.get("help") or ""),
        "hint": str(item.get("hint") or item.get("help")
                    or item.get("setup") or ""),
        "setup": str(item.get("setup") or item.get("hint") or ""),
        "status": status,
        "configured": configured,
        "enabled": item.get("enabled", True) is not False,
        "fields": fields,
    })
    return _json_safe(clean)


def _normalize_custom(item):
    """Custom connector ko UI shape me lao — secret sirf masked jayega."""
    if not isinstance(item, dict):
        return None
    cid = str(item.get("id") or item.get("custom_id") or "").strip()
    if not cid:
        return None
    auth = item.get("auth") if isinstance(item.get("auth"), dict) else {}
    secret = item.get("secret") or auth.get("secret") or ""
    endpoints = []
    for ep in item.get("endpoints") or []:
        if isinstance(ep, dict) and ep.get("name"):
            endpoints.append({
                "name": str(ep.get("name")),
                "method": str(ep.get("method") or "GET").upper(),
                "path": str(ep.get("path") or ""),
                "description": str(ep.get("description") or ""),
            })
    return _json_safe({
        "id": cid,
        "custom_id": cid,
        "name": str(item.get("name") or cid),
        "base_url": str(item.get("base_url") or ""),
        "auth_type": str(item.get("auth_type") or auth.get("type")
                         or auth.get("auth_type") or "none"),
        "header_name": str(item.get("header_name")
                           or item.get("auth_header_name")
                           or auth.get("header_name") or ""),
        "username": str(item.get("username") or auth.get("username") or ""),
        "secret_masked": _masked(secret) if secret else "",
        "has_secret": bool(secret),
        "endpoints": endpoints,
        "custom": True,
        "category": "Custom",
        "status": "configured",
        "configured": True,
        "enabled": item.get("enabled", True) is not False,
    })


# ------------------------------------------------------------------ page
_PAGE = r"""<!DOCTYPE html>
<html lang="hi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Blanc</title>
<style>
  :root {
    --bg:#f6f6f4; --surface:#ffffff; --ink:#1c1f23; --muted:#6a7078;
    --border:#e4e2dc; --accent:#14665a; --accent-ink:#ffffff;
    --accent-soft:#e7f0ed; --warn-bg:#fdf6e3; --warn-border:#e8d9a8;
    --danger:#b3261e; --radius:12px;
    --shadow:0 1px 2px rgba(28,31,35,.05), 0 4px 16px rgba(28,31,35,.04);
  }
  * { box-sizing:border-box; }
  body { margin:0; min-height:100vh; background:var(--bg); color:var(--ink);
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
    font-size:15px; line-height:1.55; -webkit-font-smoothing:antialiased; }
  .app { display:flex; min-height:100vh; }
  /* ---- sidebar ---- */
  .sidebar { width:232px; flex:0 0 232px; background:var(--surface);
    border-right:1px solid var(--border); padding:22px 16px;
    display:flex; flex-direction:column; gap:18px;
    position:sticky; top:0; height:100vh; }
  .brand { display:flex; align-items:center; gap:12px; padding:2px 6px; }
  .brand h1 { margin:0; font-size:21px; font-weight:650; letter-spacing:-.01em; }
  .brand p { margin:1px 0 0; color:var(--muted); font-size:12.5px; line-height:1.35; }
  .character-area { flex:0 0 auto; display:flex; }
  .character-frame { width:56px; height:56px; border:0; border-radius:14px; background:transparent; }
  .character-circle { position:relative; width:52px; height:52px; border-radius:50%;
    background:radial-gradient(circle at 35% 30%,#ffffff,#dfe5e1 72%);
    border:1px solid var(--border); animation:bob 3.2s ease-in-out infinite; }
  @keyframes bob { 0%,100%{transform:translateY(0)} 50%{transform:translateY(-3px)} }
  .eye { position:absolute; top:20px; width:5px; height:7px; border-radius:50%; background:#2b2f36; }
  .eye-left{left:16px} .eye-right{right:16px}
  .mouth { position:absolute; left:50%; top:32px; width:16px; height:8px; transform:translateX(-50%);
    border-bottom:2.5px solid #2b2f36; border-radius:0 0 16px 16px; }
  nav.tabs { display:flex; flex-direction:column; gap:2px; }
  nav.tabs button { text-align:left; padding:9px 12px; font-size:14px; font-weight:500;
    border:0; border-radius:9px; background:transparent; color:#3c4148; cursor:pointer;
    transition:background .15s ease, color .15s ease; font-family:inherit; }
  nav.tabs button:hover { background:background:#f0efeb; }
  nav.tabs button.active { background:var(--accent-soft); color:var(--accent); font-weight:600; }
  .sidebar-foot { margin-top:auto; color:var(--muted); font-size:12px; line-height:1.5;
    padding:10px 6px 0; border-top:1px solid var(--border); }
  /* ---- main ---- */
  .main { flex:1; min-width:0; }
  .wrap { width:min(920px,100%); margin:0 auto; padding:34px 28px 56px; }
  section.panel { display:none; }
  section.panel.active { display:block; animation:fadein .22s ease; }
  @keyframes fadein { from{opacity:0; transform:translateY(4px)} to{opacity:1; transform:none} }
  section.panel h2 { margin:0 0 6px; font-size:24px; font-weight:650; letter-spacing:-.015em; }
  section.panel h3 { margin:26px 0 8px; font-size:16px; font-weight:600; }
  .hint { color:var(--muted); margin:0 0 18px; line-height:1.6; max-width:68ch; }
  .card, .provider, .conn-card { background:var(--surface); border:1px solid var(--border);
    border-radius:var(--radius); box-shadow:var(--shadow); }
  /* ---- chat ---- */
  #chat { min-height:300px; max-height:56vh; overflow-y:auto; background:var(--surface);
    border:1px solid var(--border); border-radius:var(--radius); box-shadow:var(--shadow);
    padding:18px; display:flex; flex-direction:column; gap:10px; }
  .msg { max-width:82%; padding:10px 14px; border-radius:14px; line-height:1.55;
    white-space:pre-wrap; word-wrap:break-word; }
  .msg.user { align-self:flex-end; background:var(--accent); color:var(--accent-ink);
    border-bottom-right-radius:5px; }
  .msg.blanc { align-self:flex-start; background:#f1f1ee; border-bottom-left-radius:5px; }
  .msg.system { align-self:center; background:transparent; color:var(--muted); font-size:13px; }
  .typing { align-self:flex-start; color:var(--muted); padding:4px 10px; font-style:italic; }
  .typing-dots span { animation:blink 1.2s infinite; }
  .typing-dots span:nth-child(2){animation-delay:.2s} .typing-dots span:nth-child(3){animation-delay:.4s}
  @keyframes blink { 0%,80%,100%{opacity:.2} 40%{opacity:1} }
  /* ---- forms ---- */
  .row { display:flex; gap:10px; margin-top:14px; flex-wrap:wrap; align-items:center; }
  input[type=text], input[type=password], select, textarea {
    padding:10px 12px; font-size:14.5px; border-radius:9px; border:1px solid var(--border);
    background:var(--surface); color:var(--ink); outline:none; min-width:0;
    font-family:inherit; transition:border-color .15s ease, box-shadow .15s ease; }
  input:focus, select:focus, textarea:focus { border-color:var(--accent);
    box-shadow:0 0 0 3px var(--accent-soft); }
  input::placeholder, textarea::placeholder { color:#a3a8ae; }
  #message { flex:1; }
  textarea { width:100%; min-height:96px; }
  button.act { padding:10px 18px; font-size:14.5px; font-weight:600; border:0;
    border-radius:9px; cursor:pointer; background:var(--accent); color:var(--accent-ink);
    font-family:inherit; transition:filter .15s ease; }
  button.act:hover { filter:brightness(1.08); }
  button.act:disabled { opacity:.55; cursor:wait; }
  button.soft { padding:8px 14px; font-size:13.5px; font-weight:550; border:1px solid var(--border);
    border-radius:9px; cursor:pointer; background:var(--surface); color:var(--ink);
    font-family:inherit; transition:background .15s ease; }
  button.soft:hover { background:#f4f3f0; }
  ul.clean { margin:8px 0; padding:0; list-style:none; }
  ul.clean li { background:var(--surface); border:1px solid var(--border); border-radius:10px;
    padding:11px 14px; margin:8px 0; line-height:1.5; word-wrap:break-word; box-shadow:var(--shadow); }
  .khaali { color:var(--muted); }
  pre.out { background:#f4f4f1; border:1px solid var(--border); border-radius:var(--radius);
    padding:14px 16px; white-space:pre-wrap; word-wrap:break-word; line-height:1.6;
    font-family:ui-monospace,"SF Mono",Consolas,monospace; font-size:13px; }
  /* ---- approval ---- */
  #approval { margin-top:14px; padding:16px 18px; background:var(--warn-bg);
    border:1px solid var(--warn-border); border-radius:var(--radius); }
  #approval p { margin:0 0 12px; line-height:1.55; white-space:pre-wrap; }
  .approval-buttons { display:flex; gap:10px; }
  #approval-approve, #approval-deny { padding:10px 20px; font-size:14.5px; font-weight:600;
    border:0; border-radius:9px; cursor:pointer; color:#fff; font-family:inherit; }
  #approval-approve { background:var(--accent); } #approval-deny { background:var(--danger); }
  /* ---- settings / providers ---- */
  .provider { padding:18px; margin:14px 0; }
  .provider h3 { margin:0 0 10px; font-size:15.5px; }
  .provider label, .conn-card label, .custom-form label {
    display:block; font-size:13px; color:var(--muted); margin:12px 0 5px; }
  .provider input { width:100%; }
  .badge { font-size:11.5px; font-weight:600; padding:2.5px 9px; border-radius:999px;
    background:#efeeea; color:var(--muted); vertical-align:2px; }
  .badge.ok { background:var(--accent-soft); color:var(--accent); }
  .badge.mid { background:var(--warn-bg); color:#8a6d1f; }
  .status { margin-top:12px; color:var(--muted); white-space:pre-wrap; line-height:1.55; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:14px; }
  .full-perm { background:var(--surface); border:1px solid var(--border);
    border-radius:var(--radius); box-shadow:var(--shadow); padding:18px; margin:18px 0; }
  .full-perm.on { border-color:var(--warn-border); background:var(--warn-bg); }
  .full-perm h3 { margin-top:0; }
  /* ---- connectors ---- */
  .conn-grid { display:grid; grid-template-columns:1fr 1fr; gap:16px; margin-top:16px; }
  .conn-card { padding:18px; }
  .conn-card h3 { margin:0 0 4px; font-size:16px; }
  .conn-card .cat { color:var(--muted); font-size:12.5px; margin:0 0 8px; }
  .conn-card .desc { color:#3c4148; font-size:13.5px; line-height:1.55; margin:0 0 8px; }
  .conn-card input[type=text], .conn-card input[type=password],
  .custom-form input[type=text], .custom-form input[type=password],
  .custom-form select { width:100%; }
  .toggle-line { display:flex; align-items:center; gap:9px; font-size:14px;
    color:var(--ink); margin:12px 0 2px; cursor:pointer; }
  .toggle-line input { width:17px; height:17px; accent-color:var(--accent); }
  .ep-row { display:grid; grid-template-columns:1fr 110px 1fr 1fr auto; gap:8px; margin-top:8px; }
  .ep-row input, .ep-row select { width:100%; }
  .ep-call { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-top:10px; }
  .ep-call .ep-name { font-weight:600; font-size:13.5px; }
  .call-out { margin-top:12px; }
  /* ---- voice call ---- */
  .call-card { background:var(--surface); border:1px solid var(--border);
    border-radius:var(--radius); box-shadow:var(--shadow); padding:22px; }
  .call-head { display:flex; align-items:center; gap:16px; }
  .call-head .character-circle { width:64px; height:64px; flex:0 0 64px; }
  .call-head .eye { top:25px; } .call-head .eye-left{left:20px} .call-head .eye-right{right:20px}
  .call-head .mouth { top:40px; }
  .call-name { font-size:19px; font-weight:650; }
  .call-status { color:var(--muted); font-size:14px; margin-top:2px; }
  .call-timer { margin-left:auto; color:var(--muted); font-variant-numeric:tabular-nums;
    font-size:15px; }
  .call-dot { display:inline-block; width:9px; height:9px; border-radius:50%;
    background:#c9c9c4; margin-right:7px; vertical-align:1px; }
  .call-dot.live { background:var(--accent); animation:pulse 1.6s ease-in-out infinite; }
  @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:.35} }
  #voice-transcript { min-height:180px; max-height:42vh; overflow-y:auto;
    display:flex; flex-direction:column; gap:10px; margin-top:18px;
    padding:16px; background:#fbfbfa; border:1px solid var(--border);
    border-radius:var(--radius); }
  .call-controls { display:flex; gap:10px; flex-wrap:wrap; margin-top:16px; }
  .call-controls button { flex:1 1 auto; }
  button.act.danger { background:var(--danger); }
  button.soft.on { background:var(--accent-soft); color:var(--accent);
    border-color:var(--accent); font-weight:600; }
  .voice-grid { display:grid; grid-template-columns:1fr 1fr; gap:6px 18px; margin-top:8px; }
  .voice-grid label { display:block; font-size:13px; color:var(--muted); margin:12px 0 5px; }
  .voice-grid select, .voice-grid input[type=range] { width:100%; }
  #voice-approval { margin-top:14px; padding:16px 18px; background:var(--warn-bg);
    border:1px solid var(--warn-border); border-radius:var(--radius); }
  #voice-approval p { margin:0 0 12px; line-height:1.55; white-space:pre-wrap; }
  /* ---- mobile ---- */
  @media (max-width:820px) {
    .app { flex-direction:column; }
    .sidebar { width:auto; flex:none; height:auto; position:static;
      border-right:0; border-bottom:1px solid var(--border);
      padding:14px 16px 10px; gap:12px; }
    .character-frame { width:44px; height:44px; }
    .character-circle { width:42px; height:42px; }
    nav.tabs { flex-direction:row; overflow-x:auto; padding-bottom:4px;
      scrollbar-width:none; }
    nav.tabs::-webkit-scrollbar { display:none; }
    nav.tabs button { white-space:nowrap; }
    .sidebar-foot { display:none; }
    .wrap { padding:24px 16px 44px; }
    .conn-grid, .grid, .voice-grid { grid-template-columns:1fr; }
    .ep-row { grid-template-columns:1fr; }
    .row { flex-direction:column; align-items:stretch; }
    .row > * { width:100%; }
    .msg { max-width:92%; }
  }
</style>
</head>
<body>
<div class="app">
<aside class="sidebar">
  <div class="brand">
    <div class="character-area">__CHARACTER__</div>
    <div>
      <h1>Blanc</h1>
      <p>Namaste Lavish, tumhara apna local dost.</p>
    </div>
  </div>

<nav class="tabs" id="tabs">
  <button type="button" data-panel="chat" class="active">Chat</button>
  <button type="button" data-panel="voice">Voice Call</button>
  <button type="button" data-panel="settings">Settings</button>
  <button type="button" data-panel="tools">Tools</button>
  <button type="button" data-panel="memory">Memory</button>
  <button type="button" data-panel="goals">Goals</button>
  <button type="button" data-panel="reminders">Reminders / Scheduler</button>
  <button type="button" data-panel="trade">Paper Trading</button>
  <button type="button" data-panel="documents">Documents</button>
  <button type="button" data-panel="connectors">Connectors</button>
  <button type="button" data-panel="doctor">Doctor</button>
  <button type="button" data-panel="backup">Backup</button>
  <button type="button" data-panel="bugbounty">Bug Bounty</button>
</nav>
  <div class="sidebar-foot">Sab kuch is computer par rehta hai.<br>
  Secret sirf .env me, chat me kabhi nahi.</div>
</aside>
<main class="main">
<div class="wrap">

<section class="panel active" id="panel-chat">
  <h2>Chat</h2>
  <p class="hint">Mode chuno aur baat karo. Bug Bounty / Cyber mode sirf authorized targets ke liye hai bro.</p>
  <div id="chat" aria-live="polite">
    <div class="msg blanc" id="greeting">Hello! Neeche apna sawaal likho aur Bhejo dabao.</div>
    <div id="typing" class="typing" hidden>Blanc soch raha hai<span class="typing-dots"><span>.</span><span>.</span><span>.</span></span></div>
  </div>
  <div id="approval" hidden>
    <p id="approval-text"></p>
    <div class="approval-buttons">
      <button id="approval-approve" type="button">Allow karo</button>
      <button id="approval-deny" type="button">Mat karo</button>
    </div>
  </div>
  <form id="chat-form" class="row">
    <select id="mode" aria-label="Mode chuno">
      <option value="normal" selected>Normal</option>
      <option value="dev">Dev (coding)</option>
      <option value="cyber">Bug Bounty / Cyber (security)</option>
      <option value="research">Research</option>
      <option value="writing">Writing</option>
      <option value="trade">Trade (paper)</option>
    </select>
    <input id="message" type="text" placeholder="Yahan likho..." autocomplete="off">
    <button id="send" class="act" type="submit">Bhejo</button>
  </form>
</section>

<section class="panel" id="panel-voice">
  <h2>Voice Call</h2>
  <p class="hint">Blanc se bol kar baat karo bro — call start karo, bolo, Blanc
  sunega, sochega aur bol kar jawab dega, phir khud sunna start kar dega.
  Ye browser ki awaaz se chalta hai, koi API key nahi chahiye. Chrome ya Edge
  browser best rahega aur mic ki permission deni padegi. Isi computer par
  (localhost) sab chalega; phone se LAN par mic ke liye HTTPS lagega,
  ye browser ka rule hai.</p>
  <div class="call-card">
    <div class="call-head">
      <div class="character-circle" aria-hidden="true">
        <span class="eye eye-left"></span><span class="eye eye-right"></span>
        <span class="mouth"></span>
      </div>
      <div>
        <div class="call-name">Blanc</div>
        <div class="call-status"><span class="call-dot" id="voice-dot"></span><span id="voice-status">Call band hai bro — start dabao</span></div>
      </div>
      <div class="call-timer" id="voice-timer">00:00</div>
    </div>
    <div id="voice-transcript" aria-live="polite">
      <div class="msg system">Yahan call ki baat-cheet likhi aayegi, aur ye chat memory me bhi save hogi.</div>
    </div>
    <div id="voice-approval" hidden>
      <p id="voice-approval-text"></p>
      <div class="approval-buttons">
        <button id="voice-approval-approve" type="button">Allow karo</button>
        <button id="voice-approval-deny" type="button">Mat karo</button>
      </div>
    </div>
    <div class="call-controls">
      <button id="voice-start" class="act" type="button">Call start karo</button>
      <button id="voice-end" class="act danger" type="button" hidden>Call khatam karo</button>
      <button id="voice-ptt" class="soft" type="button">Push-to-talk (dabaye rakho)</button>
      <button id="voice-mute" class="soft" type="button">Mute</button>
      <button id="voice-speaker" class="soft on" type="button">Speaker on</button>
      <button id="voice-stop-speak" class="soft" type="button">Bolna roko</button>
    </div>
    <div class="voice-grid">
      <div>
        <label for="voice-mode">Mode</label>
        <select id="voice-mode">
          <option value="normal" selected>Normal</option>
          <option value="dev">Dev (coding)</option>
          <option value="cyber">Bug Bounty / Cyber (security)</option>
          <option value="research">Research</option>
          <option value="writing">Writing</option>
          <option value="trade">Trade (paper)</option>
        </select>
      </div>
      <div>
        <label for="voice-lang">Bhasha (bolne-sunne ki)</label>
        <select id="voice-lang">
          <option value="hi-IN" selected>Hindi (hi-IN)</option>
          <option value="en-IN">English India (en-IN)</option>
          <option value="en-US">English US (en-US)</option>
          <option value="auto">Auto</option>
        </select>
      </div>
      <div>
        <label for="voice-voice">Blanc ki awaaz (browser wali)</label>
        <select id="voice-voice"><option value="">Browser ki default awaaz</option></select>
      </div>
      <div>
        <label class="toggle-line" style="margin-top:30px">
          <input id="voice-backend" type="checkbox">
          Achhi awaaz try karo (edge-tts, install ho tab)
        </label>
      </div>
      <div>
        <label for="voice-rate">Bolne ki speed <span id="voice-rate-val">1.0</span></label>
        <input id="voice-rate" type="range" min="0.5" max="2" step="0.1" value="1">
      </div>
      <div>
        <label for="voice-pitch">Awaaz ka pitch <span id="voice-pitch-val">1.0</span></label>
        <input id="voice-pitch" type="range" min="0.5" max="2" step="0.1" value="1">
      </div>
    </div>
    <div class="row">
      <button id="voice-save" class="soft" type="button">Voice settings save karo</button>
    </div>
    <div id="voice-note" class="status"></div>
  </div>
</section>

<section class="panel" id="panel-settings">
  <h2>Settings — Custom API</h2>
  <p class="hint">Apni API key yahan daalo, wo sirf tumhari local .env file me save hogi.
  Key hamesha masked dikhegi (****last4) — poori key browser me kabhi nahi aati.
  Key wala box khaali chhoda to purani key waisi hi rahegi. Key daalne ke baad
  <strong>Models fetch karo</strong> dabao — model list aa jayegi, wahi se dhundh
  kar select karo aur Save dabao. Model ka naam haath se bhi likh sakte ho.
  Order me provider ids comma se likho, pehle wala pehle chalega, fail ho to agla.</p>
  <label for="settings-order">Provider order</label>
  <div class="row">
    <input id="settings-order" type="text" style="flex:1" placeholder="gemini,groq,openrouter,openai,nvidia,custom">
    <button id="settings-save" class="act" type="button">Save karo</button>
    <button id="settings-refresh" class="soft" type="button">Refresh</button>
  </div>
  <div id="settings-providers"></div>
  <div id="settings-status" class="status"></div>

  <div class="full-perm" id="full-perm-box">
    <h3>Full Permission Mode</h3>
    <p class="hint">Band hai to har sensitive kaam (mail bhejna, post karna,
    file overwrite, terminal ka dangerous command, connector write, report
    bhejna) pehle tumse approval mangega — ye default aur surakshit hai.
    <strong>On karne par Blanc ye kaam bina poochhe khud kar dega</strong> aur
    har auto-approved kaam neeche audit log me likha jayega. Dhyaan se on
    karo bro — galat kaam bhi bina ruke ho sakta hai. Kuch hard lines phir
    bhi kabhi nahi tutti: disk format/wipe, government/IIT bina written
    permission, Shopify, real-money trading, secret bahar bhejna, illegal
    hacking/malware — ye dono mode me blocked hain.</p>
    <label class="toggle-line">
      <input id="full-permission-toggle" type="checkbox">
      Full Permission Mode chalu karo (bina approval kaam hoga)
    </label>
    <div id="full-permission-status" class="status"></div>
    <h3>Audit log — auto-approved kaam</h3>
    <p class="hint">Full mode me jo kaam bina poochhe hue, wo yahan dikhte hain
    (workspace/audit_log.jsonl file me bhi rehte hain).</p>
    <button id="audit-refresh" class="soft" type="button">Audit log dekho</button>
    <pre class="out" id="audit-out">Abhi kuch nahi dikha bro — button dabao.</pre>
  </div>
</section>

<section class="panel" id="panel-tools">
  <h2>Tools</h2>
  <p class="hint">Blanc ke paas kaun se tools hain, yahan dikhega.</p>
  <button id="tools-refresh" class="soft" type="button">Refresh karo</button>
  <ul class="clean" id="tools-list"></ul>
  <div id="tools-note" class="status"></div>
</section>

<section class="panel" id="panel-memory">
  <h2>Memory</h2>
  <p class="hint">Blanc ko jo yaad hai wo dhundho. Galat yaad ho to sudharo ya bhula do.</p>
  <div class="row">
    <input id="memory-q" type="text" style="flex:1" placeholder="Kya dhundhna hai? (khaali = sab)">
    <button id="memory-search" class="act" type="button">Dhundho</button>
  </div>
  <ul class="clean" id="memory-list"></ul>
  <div id="memory-status" class="status"></div>
</section>

<section class="panel" id="panel-goals">
  <h2>Goals</h2>
  <p class="hint">Apne bade goals yahan rakho, progress bhi jodte raho bro.</p>
  <div class="row">
    <input id="goal-title" type="text" style="flex:2" placeholder="Goal ka naam">
    <input id="goal-note" type="text" style="flex:1" placeholder="Note (optional)">
    <button id="goal-add" class="act" type="button">Goal jodo</button>
  </div>
  <ul class="clean" id="goals-list"></ul>
  <div id="goals-status" class="status"></div>
</section>

<section class="panel" id="panel-reminders">
  <h2>Reminders / Scheduler</h2>
  <p class="hint">Reminder lagao, scheduled task banao, ya kisi page par watch lagao.</p>
  <h3>Reminder</h3>
  <div class="row">
    <input id="reminder-text" type="text" style="flex:2" placeholder="Kya yaad dilana hai?">
    <input id="reminder-due" type="text" style="flex:1" placeholder="Kab? (2026-12-20 10:00)">
    <button id="reminder-add" class="act" type="button">Reminder lagao</button>
  </div>
  <ul class="clean" id="reminders-list"></ul>
  <h3>Scheduler</h3>
  <div class="row">
    <input id="sched-text" type="text" style="flex:2" placeholder="Scheduled kaam">
    <input id="sched-due" type="text" style="flex:1" placeholder="Kab?">
    <input id="sched-recurrence" type="text" style="flex:1" placeholder="daily / weekly (optional)">
    <button id="sched-add" class="act" type="button">Schedule karo</button>
  </div>
  <pre class="out" id="scheduler-out">Abhi kuch nahi hai.</pre>
  <h3>Page Watch</h3>
  <div class="row">
    <input id="watch-url" type="text" style="flex:2" placeholder="https://example.com/page">
    <input id="watch-keyword" type="text" style="flex:1" placeholder="Keyword (optional)">
    <button id="watch-add" class="act" type="button">Watch lagao</button>
  </div>
  <div id="reminders-status" class="status"></div>
</section>

<section class="panel" id="panel-trade">
  <h2>Paper Trading</h2>
  <p class="hint">Sirf nakli paisa bro — real trading kabhi nahi, broker login kabhi nahi.</p>
  <button id="trade-refresh" class="soft" type="button">Report dekho</button>
  <pre class="out" id="trade-out">Report load ho rahi hai...</pre>
</section>

<section class="panel" id="panel-documents">
  <h2>Documents</h2>
  <p class="hint">Report, PDF, CSV, slides ya dashboard banao. CSV ke liye har line ek row,
  comma se column. Slides/cards ke liye har line: Title | Text.</p>
  <div class="row">
    <select id="doc-kind">
      <option value="report">Report (HTML)</option>
      <option value="pdf">PDF</option>
      <option value="csv">CSV</option>
      <option value="slides">Slides</option>
      <option value="dashboard">Dashboard</option>
    </select>
    <input id="doc-filename" type="text" style="flex:1" placeholder="file-naam">
    <input id="doc-title" type="text" style="flex:1" placeholder="Title">
  </div>
  <div class="row"><textarea id="doc-content" placeholder="Content yahan likho..."></textarea></div>
  <div class="row"><button id="doc-create" class="act" type="button">Banao</button></div>
  <div id="documents-status" class="status"></div>
</section>

<section class="panel" id="panel-connectors">
  <h2>Connectors</h2>
  <p class="hint">Apne accounts aur APIs yahan jodo bro. Card par fields bharo,
  Connect dabao, phir Test karo. Secret hamesha masked dikhega (****last4) —
  poora secret browser me kabhi wapas nahi aata, wo sirf tumhari local
  .env file me rehta hai. Khaali secret box matlab purana wala hi rahega.
  Write wala kaam (bhejna/banana/badlana) Blanc approval ke baad hi karega.</p>
  <div class="row">
    <input id="conn-search" type="text" style="flex:2" placeholder="Connector dhundho... (jaise gmail, slack)">
    <select id="conn-category" style="flex:1" aria-label="Category chuno">
      <option value="">Saari categories</option>
    </select>
    <button id="connectors-refresh" class="soft" type="button">Refresh karo</button>
  </div>
  <div id="conn-status" class="status"></div>
  <div id="conn-grid" class="conn-grid"></div>
  <ul class="clean" id="connectors-list" hidden></ul>

  <h3>Custom Connector banao — apni koi bhi API jodo</h3>
  <p class="hint">Jo service list me nahi hai, uski API yahan jod do. Base URL,
  auth type aur kam se kam ek endpoint (naam, method, path) chahiye.
  Secret sirf is computer ki custom_connectors.json file me rahega,
  masked hi dikhega. Write method (POST/PUT/PATCH/DELETE) chalane se pehle
  Blanc tumse confirm karega.</p>
  <div class="custom-form">
    <label for="custom-name">Naam</label>
    <input id="custom-name" type="text" placeholder="jaise Meri Shop API">
    <label for="custom-base-url">Base URL</label>
    <input id="custom-base-url" type="text" placeholder="https://api.example.com/v1">
    <label for="custom-auth-type">Auth type</label>
    <select id="custom-auth-type">
      <option value="none">Koi auth nahi (none)</option>
      <option value="api_key">API key (header me)</option>
      <option value="bearer">Bearer token</option>
      <option value="basic">Basic (username + password)</option>
    </select>
    <label for="custom-header-name">Header ka naam (API key ke liye, jaise X-API-Key)</label>
    <input id="custom-header-name" type="text" placeholder="X-API-Key">
    <label for="custom-username">Username (sirf Basic auth ke liye)</label>
    <input id="custom-username" type="text" autocomplete="off" placeholder="username">
    <label for="custom-secret">Secret / API key / password (kisi ko mat bhejna)</label>
    <input id="custom-secret" type="password" autocomplete="off" placeholder="secret yahan daalo">
    <h3>Endpoints</h3>
    <p class="hint">Har endpoint: naam, method, path (jaise /orders ya /users/{id}), chhoti description.</p>
    <div id="custom-endpoints"></div>
    <div class="row">
      <button id="custom-add-endpoint" class="soft" type="button">+ Endpoint jodo</button>
      <button id="custom-save" class="act" type="button">Custom connector save karo</button>
    </div>
    <div id="custom-status" class="status"></div>
  </div>

  <h3>Mere custom connectors</h3>
  <div id="custom-list" class="conn-grid"></div>
</section>

<section class="panel" id="panel-doctor">
  <h2>Doctor</h2>
  <p class="hint">Setup check — kya ready hai, kya baki hai. Keys kabhi nahi dikhti.</p>
  <button id="doctor-refresh" class="soft" type="button">Check karo</button>
  <pre class="out" id="doctor-out">Check dabao bro.</pre>
</section>

<section class="panel" id="panel-backup">
  <h2>Backup</h2>
  <p class="hint">Memory/goals/reminders ka backup banao ya purana backup merge karo.
  Import se pehle Blanc approval mangega.</p>
  <div class="row">
    <input id="backup-filename" type="text" style="flex:1" value="blanc-backup.json">
    <button id="backup-export" class="act" type="button">Backup banao</button>
    <button id="backup-import" class="soft" type="button">Backup import karo</button>
  </div>
  <div id="backup-status" class="status"></div>
</section>

<section class="panel" id="panel-bugbounty">
  <h2>Bug Bounty</h2>
  <p class="hint">Lavish method: sirf authorized/program targets, Medium+ confirmed
  bug hi count, profiler nahi, duplicate check pehle, report bhejna approval ke baad.
  Government/IIT bina written permission aur Shopify kabhi nahi.</p>
  <div class="row">
    <input id="bb-domain" type="text" style="flex:1" placeholder="Target domain, jaise example.com">
    <button id="bb-check" class="act" type="button">Duplicate check</button>
    <button id="bb-recon" class="soft" type="button">Safe recon</button>
  </div>
  <label class="hint"><input id="bb-authorized" type="checkbox">
    Main confirm karta hu ye target authorized hai / public bug bounty program hai</label>
  <div id="bb-status" class="status"></div>
  <h3>Reported sites</h3>
  <pre id="bb-reported" class="out"></pre>
  <h3>Hunt sessions</h3>
  <pre id="bb-hunts" class="out"></pre>
  <button id="bb-refresh" class="soft" type="button">Refresh</button>
</section>

</div>
</main>
</div>

<script>
  const $ = (id) => document.getElementById(id);

  async function api(path, options) {
    const res = await fetch(path, options || {});
    if (res.status === 401) { window.location.href = "/login"; throw new Error("PIN chahiye"); }
    let data = {};
    try { data = await res.json(); } catch (e) { data = {}; }
    return { status: res.status, data: data };
  }
  function postJson(path, body) {
    return api(path, { method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body || {}) });
  }
  function itemText(item) {
    if (typeof item === "string") return item;
    if (item && typeof item === "object") {
      let t = item.title || item.text || item.name || item.description || JSON.stringify(item);
      if (item.due) t += " — " + item.due;
      if (item.latest_progress) t += " | latest: " + item.latest_progress;
      return t;
    }
    return String(item);
  }
  function renderList(id, items, emptyText) {
    const ul = $(id); ul.textContent = "";
    if (!items || !items.length) {
      const li = document.createElement("li"); li.className = "khaali";
      li.textContent = emptyText || "Abhi kuch nahi hai."; ul.appendChild(li); return;
    }
    items.forEach((item) => {
      const li = document.createElement("li"); li.textContent = itemText(item); ul.appendChild(li);
    });
  }

  // ---- tabs
  const loaders = {};
  document.querySelectorAll("#tabs button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#tabs button").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll("section.panel").forEach((s) => s.classList.remove("active"));
      btn.classList.add("active");
      $("panel-" + btn.dataset.panel).classList.add("active");
      const load = loaders[btn.dataset.panel];
      if (load) load();
    });
  });

  // ---- chat
  const chat = $("chat"), typing = $("typing");
  function addMsg(text, who) {
    const div = document.createElement("div");
    div.className = "msg " + who; div.textContent = text;
    chat.insertBefore(div, typing); chat.scrollTop = chat.scrollHeight;
  }
  async function loadHistory() {
    try {
      const r = await api("/api/history");
      const items = r.data.history || [];
      if (items.length) {
        const g = $("greeting"); if (g) g.remove();
        items.forEach((it) => addMsg(it.content || "",
          it.role === "user" ? "user" : (it.role === "system" ? "system" : "blanc")));
      }
    } catch (e) { /* history na mile to page phir bhi chalega */ }
  }
  $("chat-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const message = $("message").value.trim();
    if (!message) return;
    addMsg(message, "user"); $("message").value = "";
    $("send").disabled = true; typing.hidden = false; chat.scrollTop = chat.scrollHeight;
    try {
      const r = await postJson("/api/chat", { message: message, mode: $("mode").value });
      addMsg(r.data.reply || "Kuch gadbad ho gayi, dobara try karo.", "blanc");
    } catch (e) {
      addMsg("Server se baat nahi ho payi. Blanc chal raha hai ya nahi, check karo.", "blanc");
    } finally { typing.hidden = true; $("send").disabled = false; $("message").focus(); }
  });

  // ---- approval polling
  async function pollApproval() {
    try {
      const r = await api("/api/approval");
      if (r.data.pending) {
        const text = "Blanc ye sensitive kaam karna chahta hai:\n"
          + r.data.pending.description + "\nAllow karu?";
        $("approval-text").textContent = text;
        $("approval").hidden = false;
        $("voice-approval-text").textContent = text;
        $("voice-approval").hidden = false;
        if (voiceState.active
            && voiceState.approvalSpokenId !== r.data.pending.id) {
          voiceState.approvalSpokenId = r.data.pending.id;
          speak("Bro, ek sensitive kaam hai. " + r.data.pending.description
                + ". Allow karna hai to Allow karo dabao, nahi to Mat karo.");
        }
      } else {
        $("approval").hidden = true;
        $("voice-approval").hidden = true;
        voiceState.approvalSpokenId = null;
      }
    } catch (e) { /* server band ho to chup raho */ }
  }
  async function resolveApproval(approved) {
    $("approval").hidden = true;
    try { await postJson("/api/approval", { approved: approved }); } catch (e) {}
    pollApproval();
  }
  $("approval-approve").addEventListener("click", () => resolveApproval(true));
  $("approval-deny").addEventListener("click", () => resolveApproval(false));

  // ---- settings
  let settingsProviders = [];
  function providerRow(p) {
    const box = document.createElement("div"); box.className = "provider";
    const head = document.createElement("h3");
    head.textContent = p.name + " (" + p.id + ") ";
    const badge = document.createElement("span");
    badge.className = "badge" + (p.configured ? " ok" : "");
    badge.textContent = p.configured ? "ready hai" : "setup baki hai";
    head.appendChild(badge); box.appendChild(head);
    const fields = [
      ["name", "Naam", "text", p.name, ""],
      ["base_url", "Base URL", "text", p.base_url, "https://.../v1"],
      ["model", "Model", "text", p.model, "model ka naam"],
      ["api_key", "API key (khaali = purani rakho)", "password", "",
        p.key_masked ? ("saved: " + p.key_masked) : "key yahan daalo"]
    ];
    fields.forEach(([key, label, type, value, placeholder]) => {
      const lab = document.createElement("label"); lab.textContent = label; box.appendChild(lab);
      const input = document.createElement("input");
      input.type = type; input.value = value || ""; input.placeholder = placeholder;
      input.id = "set-" + p.id + "-" + key; input.autocomplete = "off";
      box.appendChild(input);
    });
    const row = document.createElement("div"); row.className = "row";
    const testBtn = document.createElement("button");
    testBtn.type = "button"; testBtn.className = "soft"; testBtn.textContent = "Connection test karo";
    testBtn.addEventListener("click", () => testProvider(p.id));
    const fetchBtn = document.createElement("button");
    fetchBtn.type = "button"; fetchBtn.className = "soft";
    fetchBtn.id = "set-" + p.id + "-fetch-models";
    fetchBtn.textContent = "Models fetch karo";
    fetchBtn.addEventListener("click", () => fetchModels(p.id));
    row.appendChild(fetchBtn);
    const clearLab = document.createElement("label");
    const clearBox = document.createElement("input");
    clearBox.type = "checkbox"; clearBox.id = "set-" + p.id + "-clear";
    clearLab.appendChild(clearBox);
    clearLab.appendChild(document.createTextNode(" saved key saaf kar do"));
    row.appendChild(testBtn); row.appendChild(clearLab); box.appendChild(row);
    const st = document.createElement("div"); st.className = "status"; st.id = "set-" + p.id + "-status";
    box.appendChild(st);
    const picker = document.createElement("div");
    picker.id = "set-" + p.id + "-model-picker"; picker.hidden = true;
    const searchLab = document.createElement("label");
    searchLab.textContent = "Model dhundho aur select karo";
    picker.appendChild(searchLab);
    const search = document.createElement("input");
    search.type = "text"; search.id = "set-" + p.id + "-model-search";
    search.placeholder = "model ka naam likh kar dhundho...";
    search.autocomplete = "off";
    search.addEventListener("input", () => filterModels(p.id));
    picker.appendChild(search);
    const select = document.createElement("select");
    select.id = "set-" + p.id + "-model-select"; select.size = 6;
    select.style.width = "100%";
    select.setAttribute("aria-label", "Model select karo");
    select.addEventListener("change", () => {
      if (!select.value) return;
      $("set-" + p.id + "-model").value = select.value;
      st.textContent = "Model select ho gaya bro: " + select.value
        + " — ab Save dabao.";
    });
    picker.appendChild(select);
    box.appendChild(picker);
    return box;
  }
  async function loadSettings() {
    try {
      const r = await api("/api/settings");
      settingsProviders = r.data.providers || [];
      $("settings-order").value = (r.data.order || settingsProviders.map((p) => p.id)).join(",");
      const box = $("settings-providers"); box.textContent = "";
      settingsProviders.forEach((p) => box.appendChild(providerRow(p)));
    } catch (e) { $("settings-status").textContent = "Settings load nahi hui bro."; }
  }
  function collectProvider(id) {
    const clear = $("set-" + id + "-clear").checked;
    return {
      name: $("set-" + id + "-name").value.trim(),
      base_url: $("set-" + id + "-base_url").value.trim(),
      model: $("set-" + id + "-model").value.trim(),
      api_key: clear ? "__CLEAR__" : $("set-" + id + "-api_key").value.trim()
    };
  }
  const fetchedModels = {};
  function renderModelOptions(id) {
    const select = $("set-" + id + "-model-select");
    const q = $("set-" + id + "-model-search").value.trim().toLowerCase();
    const all = fetchedModels[id] || [];
    const shown = q ? all.filter((m) => m.toLowerCase().includes(q)) : all;
    select.textContent = "";
    shown.forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m; opt.textContent = m;
      select.appendChild(opt);
    });
    if (!shown.length) {
      const opt = document.createElement("option");
      opt.value = ""; opt.textContent = "Koi model nahi mila is naam se bro";
      select.appendChild(opt);
    }
    const current = $("set-" + id + "-model").value.trim();
    if (shown.includes(current)) select.value = current;
  }
  function filterModels(id) { renderModelOptions(id); }
  async function fetchModels(id) {
    const st = $("set-" + id + "-status");
    const btn = $("set-" + id + "-fetch-models");
    st.textContent = "Model list aa rahi hai bro...";
    btn.disabled = true;
    try {
      const f = collectProvider(id);
      const r = await postJson("/api/settings/models",
        { id: id, base_url: f.base_url, model: f.model,
          api_key: (f.api_key === "__CLEAR__" ? "" : f.api_key) });
      if (r.data.ok && (r.data.models || []).length) {
        fetchedModels[id] = r.data.models;
        $("set-" + id + "-model-picker").hidden = false;
        renderModelOptions(id);
        st.textContent = "Ho gaya: " + (r.data.message
          || (r.data.count + " model mil gaye bro."));
      } else {
        st.textContent = "Fail: " + (r.data.message || r.data.error
          || "Model list nahi aayi bro — model ka naam haath se likh sakte ho.");
      }
    } catch (e) {
      st.textContent = "Model fetch nahi ho paya bro — net check karo, "
        + "ya model ka naam haath se likh do.";
    } finally { btn.disabled = false; }
  }
  async function testProvider(id) {
    const st = $("set-" + id + "-status");
    st.textContent = "Test ho raha hai...";
    try {
      const f = collectProvider(id);
      const r = await postJson("/api/settings/test",
        { id: id, base_url: f.base_url, model: f.model,
          api_key: f.api_key === "__CLEAR__" ? "" : f.api_key });
      st.textContent = (r.data.ok ? "Ho gaya: " : "Fail: ") + (r.data.message || "");
    } catch (e) { st.textContent = "Test nahi ho paya bro."; }
  }
  $("settings-save").addEventListener("click", async () => {
    const providers = {};
    settingsProviders.forEach((p) => { providers[p.id] = collectProvider(p.id); });
    const order = $("settings-order").value.split(",").map((s) => s.trim()).filter(Boolean);
    try {
      const r = await postJson("/api/settings", { order: order, providers: providers });
      if (r.status === 200 && r.data.ok) {
        $("settings-status").textContent = "Save ho gaya bro — .env update ho gayi, keys masked hi rahengi.";
        loadSettings();
      } else {
        $("settings-status").textContent = "Save nahi hua: " + (r.data.error || r.status);
      }
    } catch (e) { $("settings-status").textContent = "Save nahi ho paya bro."; }
  });
  $("settings-refresh").addEventListener("click", loadSettings);

  // ---- full permission mode + audit log
  async function loadFullPermission() {
    try {
      const r = await api("/api/full-permission");
      const on = !!(r.data && r.data.enabled);
      $("full-permission-toggle").checked = on;
      $("full-perm-box").classList.toggle("on", on);
      $("full-permission-status").textContent = on
        ? "Full Permission Mode ON hai bro — sensitive kaam bina poochhe hoga, audit log me likha jayega."
        : "Full Permission Mode band hai — har sensitive kaam pehle approval mangega.";
    } catch (e) { /* settings load par phir try hoga */ }
  }
  async function loadAudit() {
    try {
      const r = await api("/api/audit?limit=50");
      const items = (r.data && r.data.entries) || [];
      $("audit-out").textContent = items.length
        ? items.map((e) => e.time + " · " + e.decision + " · " + e.action).join("\n")
        : "Audit log khaali hai bro — abhi koi auto-approved kaam nahi hua.";
    } catch (e) {
      $("audit-out").textContent = "Audit log load nahi hua bro.";
    }
  }
  $("full-permission-toggle").addEventListener("change", async (event) => {
    const on = event.target.checked;
    if (on && !window.confirm(
        "Dhyaan se bro! Full Permission Mode on karne par Blanc mail bhejna, "
        + "post karna, file badalna, connector write aur report bhejna bina "
        + "poochhe khud kar dega. Har kaam audit log me likha jayega, aur "
        + "hard lines (disk format, govt/IIT, Shopify, real trading, secret "
        + "bahar bhejna) phir bhi blocked rahengi. Pakka on karu?")) {
      event.target.checked = false;
      return;
    }
    const r = await postJson("/api/full-permission", { enabled: on });
    if (r.data && r.data.ok) {
      loadFullPermission();
      loadAudit();
    } else {
      event.target.checked = !on;
      $("full-permission-status").textContent = "Toggle nahi hua: "
        + ((r.data && r.data.error) || r.status);
    }
  });
  $("audit-refresh").addEventListener("click", loadAudit);
  loaders.settings = function () { loadSettings(); loadFullPermission(); loadAudit(); };

  // ---- tools
  async function loadTools() {
    try {
      const r = await api("/api/tools");
      renderList("tools-list", r.data.tools || [], "Tools ki list nahi mili.");
      $("tools-note").textContent = r.data.note || "";
    } catch (e) { $("tools-note").textContent = "Tools load nahi hue bro."; }
  }
  $("tools-refresh").addEventListener("click", loadTools);
  loaders.tools = loadTools;

  // ---- memory
  async function loadMemory() {
    try {
      const q = encodeURIComponent($("memory-q").value.trim());
      const r = await api("/api/memory?q=" + q);
      const items = r.data.results || r.data.memories || [];
      const ul = $("memory-list"); ul.textContent = "";
      if (!items.length) {
        const li = document.createElement("li"); li.className = "khaali";
        li.textContent = "Kuch nahi mila bro."; ul.appendChild(li); return;
      }
      items.forEach((item) => {
        const li = document.createElement("li");
        li.textContent = itemText(item) + " ";
        if (item && item.id !== undefined) {
          const fix = document.createElement("button");
          fix.type = "button"; fix.className = "soft"; fix.textContent = "Sudharo";
          fix.addEventListener("click", async () => {
            const text = window.prompt("Sahi baat likho bro:", item.text || "");
            if (text === null) return;
            await postJson("/api/memory/correct", { id: item.id, text: text });
            loadMemory();
          });
          const del = document.createElement("button");
          del.type = "button"; del.className = "soft"; del.textContent = "Bhula do";
          del.addEventListener("click", async () => {
            await postJson("/api/memory/forget", { id: item.id });
            loadMemory();
          });
          li.appendChild(fix); li.appendChild(document.createTextNode(" ")); li.appendChild(del);
        }
        ul.appendChild(li);
      });
    } catch (e) { $("memory-status").textContent = "Memory load nahi hui bro."; }
  }
  $("memory-search").addEventListener("click", loadMemory);
  loaders.memory = loadMemory;

  // ---- goals
  async function loadGoals() {
    try {
      const r = await api("/api/goals");
      const items = r.data.goals || [];
      const ul = $("goals-list"); ul.textContent = "";
      if (!items.length) {
        const li = document.createElement("li"); li.className = "khaali";
        li.textContent = "Abhi koi goal nahi hai bro."; ul.appendChild(li); return;
      }
      items.forEach((g) => {
        const li = document.createElement("li");
        li.textContent = itemText(g) + " ";
        if (g && g.id !== undefined) {
          const btn = document.createElement("button");
          btn.type = "button"; btn.className = "soft"; btn.textContent = "Progress jodo";
          btn.addEventListener("click", async () => {
            const note = window.prompt("Progress note likho bro:");
            if (!note) return;
            await postJson("/api/goals/progress", { goal_id: g.id, note: note, count: 0 });
            loadGoals();
          });
          li.appendChild(btn);
        }
        ul.appendChild(li);
      });
    } catch (e) { $("goals-status").textContent = "Goals load nahi hue bro."; }
  }
  $("goal-add").addEventListener("click", async () => {
    const title = $("goal-title").value.trim();
    if (!title) { $("goals-status").textContent = "Goal ka naam to likho bro."; return; }
    const r = await postJson("/api/goals", { title: title, note: $("goal-note").value.trim() });
    $("goals-status").textContent = r.data.ok ? "Goal jud gaya bro." : ("Nahi juda: " + (r.data.error || ""));
    $("goal-title").value = ""; $("goal-note").value = ""; loadGoals();
  });
  loaders.goals = loadGoals;

  // ---- reminders / scheduler / watch
  async function loadReminders() {
    try {
      const r = await api("/api/reminders");
      renderList("reminders-list", r.data.reminders || [], "Abhi koi reminder nahi hai.");
      const s = await api("/api/scheduler");
      $("scheduler-out").textContent =
        s.data.text || (s.data.items && s.data.items.length
          ? s.data.items.map(itemText).join("\n") : "Abhi koi scheduled task nahi hai.");
    } catch (e) { $("reminders-status").textContent = "Load nahi hua bro."; }
  }
  $("reminder-add").addEventListener("click", async () => {
    const text = $("reminder-text").value.trim();
    if (!text) return;
    const r = await postJson("/api/reminders", { text: text, due: $("reminder-due").value.trim() });
    $("reminders-status").textContent = r.data.ok ? "Reminder lag gaya bro." : ("Nahi laga: " + (r.data.error || ""));
    $("reminder-text").value = ""; loadReminders();
  });
  $("sched-add").addEventListener("click", async () => {
    const text = $("sched-text").value.trim();
    if (!text) return;
    const r = await postJson("/api/scheduler", { text: text, due: $("sched-due").value.trim(),
      recurrence: $("sched-recurrence").value.trim(), kind: "reminder" });
    $("reminders-status").textContent = r.data.result || r.data.error || "Schedule ho gaya bro.";
    $("sched-text").value = ""; loadReminders();
  });
  $("watch-add").addEventListener("click", async () => {
    const url = $("watch-url").value.trim();
    if (!url) return;
    const r = await postJson("/api/watch", { url: url, keyword: $("watch-keyword").value.trim() });
    $("reminders-status").textContent = r.data.result || r.data.error || "Watch lag gaya bro.";
    $("watch-url").value = "";
  });
  loaders.reminders = loadReminders;

  // ---- trade
  async function loadTrade() {
    try {
      const r = await api("/api/trade");
      $("trade-out").textContent = r.data.report || r.data.note || "Report nahi mili bro.";
    } catch (e) { $("trade-out").textContent = "Report load nahi hui bro."; }
  }
  $("trade-refresh").addEventListener("click", loadTrade);
  loaders.trade = loadTrade;

  // ---- documents
  $("doc-create").addEventListener("click", async () => {
    const kind = $("doc-kind").value;
    const content = $("doc-content").value;
    const lines = content.split("\n").map((s) => s.trim()).filter(Boolean);
    const body = { kind: kind, filename: $("doc-filename").value.trim(),
      title: $("doc-title").value.trim() || "Blanc Document", content: content };
    if (kind === "csv") body.rows = lines.map((l) => l.split(",").map((c) => c.trim()));
    if (kind === "slides") body.slides = lines.map((l) => l.split("|").map((c) => c.trim()));
    if (kind === "dashboard") body.cards = lines.map((l) => l.split("|").map((c) => c.trim()));
    const r = await postJson("/api/documents", body);
    $("documents-status").textContent =
      r.data.result || r.data.error || "Ban gaya bro.";
  });

  // ---- connectors (catalog grid + custom builder)
  let connData = [];
  let customData = [];
  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }
  function statusBadge(c) {
    const badge = el("span", "badge");
    if (c.status === "ready") { badge.className = "badge ok"; badge.textContent = "ready hai"; }
    else if (c.status === "configured" || c.configured) {
      badge.className = "badge mid"; badge.textContent = "configured hai";
    } else { badge.textContent = "setup baki hai"; }
    if (c.enabled === false) badge.textContent += " · band hai";
    return badge;
  }
  function renderConnectors() {
    const q = $("conn-search").value.trim().toLowerCase();
    const cat = $("conn-category").value;
    const grid = $("conn-grid"); grid.textContent = "";
    const shown = connData.filter((c) => {
      if (cat && c.category !== cat) return false;
      if (!q) return true;
      const hay = ((c.name || "") + " " + (c.id || "") + " " + (c.category || "")
        + " " + (c.description || "")).toLowerCase();
      return hay.indexOf(q) !== -1;
    });
    if (!shown.length) {
      grid.appendChild(el("p", "khaali",
        "Is search/category me koi connector nahi mila bro — search saaf karke dekho."));
      return;
    }
    shown.forEach((c) => grid.appendChild(connectorCard(c)));
  }
  function connectorCard(c) {
    const card = el("div", "conn-card");
    const head = el("h3", "", (c.name || c.id) + " ");
    head.appendChild(statusBadge(c)); card.appendChild(head);
    card.appendChild(el("p", "cat", "Category: " + (c.category || "Baaki") + " · id: " + c.id));
    if (c.description) card.appendChild(el("p", "desc", c.description));
    if (c.setup && c.setup !== c.description) {
      card.appendChild(el("p", "desc", "Setup: " + c.setup));
    }
    // chalu / band toggle
    const toggleLine = el("label", "toggle-line");
    const toggle = document.createElement("input");
    toggle.type = "checkbox"; toggle.checked = c.enabled !== false;
    toggle.addEventListener("change", async () => {
      const r = await postJson("/api/connectors/enable",
        { id: c.id, enabled: toggle.checked });
      if (r.data && r.data.ok) {
        $("conn-status").textContent = (c.name || c.id)
          + (toggle.checked ? " chalu kar diya bro." : " band kar diya bro.");
        loadConnectors();
      } else {
        toggle.checked = !toggle.checked;
        $("conn-status").textContent = "Toggle nahi hua: "
          + ((r.data && r.data.error) || r.status);
      }
    });
    toggleLine.appendChild(toggle);
    toggleLine.appendChild(document.createTextNode(" Ye connector chalu rakho"));
    card.appendChild(toggleLine);
    // connect form — catalog fields se banta hai
    const inputs = {};
    (c.fields || []).forEach((f) => {
      const lab = el("label", "", f.label + (f.required ? " (zaroori)" : "")
        + (f.help ? " — " + f.help : ""));
      card.appendChild(lab);
      const input = document.createElement("input");
      input.type = f.secret ? "password" : "text";
      input.autocomplete = "off";
      input.value = f.secret ? "" : (f.value || "");
      input.placeholder = f.secret
        ? (f.masked ? ("saved: " + f.masked + " (khaali = purana rakho)")
                    : (f.placeholder || "secret yahan daalo"))
        : (f.placeholder || f.label);
      inputs[f.key] = input;
      card.appendChild(input);
    });
    if (!(c.fields || []).length && c.hint) {
      card.appendChild(el("p", "desc", c.hint));
    }
    const st = el("div", "status");
    const row = el("div", "row");
    const saveBtn = el("button", "act", c.configured ? "Save karo" : "Connect karo");
    saveBtn.type = "button";
    saveBtn.addEventListener("click", async () => {
      const fields = {};
      Object.keys(inputs).forEach((key) => {
        const val = inputs[key].value.trim();
        if (val) fields[key] = val;
      });
      if (!Object.keys(fields).length) {
        st.textContent = "Pehle fields bharo bro, phir Connect dabao.";
        return;
      }
      st.textContent = "Save ho raha hai...";
      const r = await postJson("/api/connectors/connect", { id: c.id, fields: fields });
      if (r.data && r.data.ok) {
        st.textContent = "Connect ho gaya bro — ab Test dabakar check kar lo.";
        loadConnectors();
      } else {
        st.textContent = "Connect nahi hua: " + ((r.data && r.data.error) || r.status);
      }
    });
    row.appendChild(saveBtn);
    const testBtn = el("button", "soft", "Test karo");
    testBtn.type = "button";
    testBtn.addEventListener("click", async () => {
      st.textContent = "Test ho raha hai bro...";
      const r = await postJson("/api/connectors/test", { id: c.id });
      const d = r.data || {};
      st.textContent = (d.ok ? "Test pass: " : "Test fail: ")
        + (d.message || d.error || "koi jawab nahi aaya");
    });
    row.appendChild(testBtn);
    if (c.configured) {
      const discBtn = el("button", "soft", "Disconnect karo");
      discBtn.type = "button";
      discBtn.addEventListener("click", async () => {
        if (!window.confirm((c.name || c.id)
            + " disconnect kar du bro? Saved secret .env se hat jayega.")) return;
        const r = await postJson("/api/connectors/disconnect", { id: c.id });
        if (r.data && r.data.ok) {
          $("conn-status").textContent = (c.name || c.id) + " disconnect ho gaya bro.";
          loadConnectors();
        } else {
          st.textContent = "Disconnect nahi hua: "
            + ((r.data && r.data.error) || r.status);
        }
      });
      row.appendChild(discBtn);
    }
    card.appendChild(row);
    card.appendChild(st);
    return card;
  }
  async function loadConnectors() {
    try {
      const r = await api("/api/connectors");
      connData = (r.data && r.data.connectors) || [];
      if (r.data && r.data.custom) {
        customData = r.data.custom;
      } else {
        const cr = await api("/api/connectors/custom");
        customData = (cr.data && cr.data.custom) || [];
      }
      // category filter ke options catalog se banao, chuni hui category rakho
      const sel = $("conn-category");
      const chosen = sel.value;
      const cats = [];
      connData.forEach((c) => {
        if (c.category && cats.indexOf(c.category) === -1) cats.push(c.category);
      });
      sel.textContent = "";
      const all = el("option", "", "Saari categories"); all.value = "";
      sel.appendChild(all);
      cats.sort().forEach((cat) => {
        const opt = el("option", "", cat); opt.value = cat; sel.appendChild(opt);
      });
      sel.value = cats.indexOf(chosen) !== -1 ? chosen : "";
      const ready = connData.filter((c) => c.configured).length;
      $("conn-status").textContent = "Kul " + connData.length + " connectors, "
        + ready + " configured, " + customData.length + " custom. "
        + "Jo chahiye use search karo, card par Connect karo bro.";
      renderConnectors();
      renderCustom();
    } catch (e) {
      $("conn-status").textContent = "Connectors load nahi hue bro — Refresh dabao.";
    }
  }
  $("connectors-refresh").addEventListener("click", loadConnectors);
  $("conn-search").addEventListener("input", renderConnectors);
  $("conn-category").addEventListener("change", renderConnectors);
  loaders.connectors = loadConnectors;

  // ---- custom connector builder
  function addEndpointRow(name, method, path, description) {
    const box = $("custom-endpoints");
    const row = el("div", "ep-row");
    const nameIn = document.createElement("input");
    nameIn.type = "text"; nameIn.placeholder = "Endpoint ka naam (jaise orders_list)";
    nameIn.className = "ep-name-in"; nameIn.value = name || "";
    const methodSel = document.createElement("select");
    methodSel.className = "ep-method-in";
    ["GET", "POST", "PUT", "PATCH", "DELETE"].forEach((m) => {
      const opt = el("option", "", m); opt.value = m; methodSel.appendChild(opt);
    });
    methodSel.value = method || "GET";
    const pathIn = document.createElement("input");
    pathIn.type = "text"; pathIn.placeholder = "Path (jaise /orders)";
    pathIn.className = "ep-path-in"; pathIn.value = path || "";
    const descIn = document.createElement("input");
    descIn.type = "text"; descIn.placeholder = "Description (optional)";
    descIn.className = "ep-desc-in"; descIn.value = description || "";
    const removeBtn = el("button", "soft", "Hatao");
    removeBtn.type = "button";
    removeBtn.addEventListener("click", () => {
      if (box.querySelectorAll(".ep-row").length <= 1) {
        $("custom-status").textContent =
          "Kam se kam ek endpoint to chahiye bro — ye wala rakho.";
        return;
      }
      row.remove();
    });
    row.appendChild(nameIn); row.appendChild(methodSel);
    row.appendChild(pathIn); row.appendChild(descIn);
    row.appendChild(removeBtn);
    box.appendChild(row);
    return row;
  }
  $("custom-add-endpoint").addEventListener("click", () => addEndpointRow());
  addEndpointRow();
  $("custom-save").addEventListener("click", async () => {
    const endpoints = [];
    document.querySelectorAll("#custom-endpoints .ep-row").forEach((row) => {
      const name = row.querySelector(".ep-name-in").value.trim();
      const path = row.querySelector(".ep-path-in").value.trim();
      if (!name && !path) return;
      endpoints.push({
        name: name,
        method: row.querySelector(".ep-method-in").value,
        path: path,
        description: row.querySelector(".ep-desc-in").value.trim()
      });
    });
    const body = {
      name: $("custom-name").value.trim(),
      base_url: $("custom-base-url").value.trim(),
      auth_type: $("custom-auth-type").value,
      header_name: $("custom-header-name").value.trim(),
      username: $("custom-username").value.trim(),
      secret: $("custom-secret").value,
      endpoints: endpoints
    };
    if (!body.name || !body.base_url) {
      $("custom-status").textContent = "Naam aur Base URL dono chahiye bro.";
      return;
    }
    if (!endpoints.length || endpoints.some((e) => !e.name || !e.path)) {
      $("custom-status").textContent =
        "Kam se kam ek endpoint ka naam aur path bharo bro.";
      return;
    }
    $("custom-status").textContent = "Save ho raha hai...";
    const r = await postJson("/api/connectors/custom", body);
    $("custom-secret").value = "";
    if (r.data && r.data.ok) {
      $("custom-status").textContent =
        "Custom connector jud gaya bro — neeche card me dikhega, wahi se endpoint chalao.";
      loadConnectors();
    } else {
      $("custom-status").textContent = "Save nahi hua: "
        + ((r.data && r.data.error) || r.status);
    }
  });
  function renderCustom() {
    const box = $("custom-list"); box.textContent = "";
    if (!customData.length) {
      box.appendChild(el("p", "khaali",
        "Abhi koi custom connector nahi hai bro — upar wale form se pehla banao."));
      return;
    }
    customData.forEach((c) => box.appendChild(customCard(c)));
  }
  function customCard(c) {
    const card = el("div", "conn-card");
    const head = el("h3", "", (c.name || c.id) + " ");
    head.appendChild(statusBadge(c)); card.appendChild(head);
    card.appendChild(el("p", "cat", "Custom · id: " + c.id + " · " + (c.base_url || "")));
    card.appendChild(el("p", "desc", "Auth: " + (c.auth_type || "none")
      + (c.secret_masked ? " · secret saved: " + c.secret_masked : " · secret nahi hai")));
    const paramsLab = el("label", "", "Params JSON (optional, jaise {\"limit\": 5})");
    card.appendChild(paramsLab);
    const paramsIn = document.createElement("input");
    paramsIn.type = "text"; paramsIn.placeholder = "{}";
    card.appendChild(paramsIn);
    const bodyLab = el("label", "", "Body JSON (optional, write ke liye)");
    card.appendChild(bodyLab);
    const bodyIn = document.createElement("input");
    bodyIn.type = "text"; bodyIn.placeholder = "{}";
    card.appendChild(bodyIn);
    const out = el("pre", "out call-out", "Endpoint chalao, jawab yahan dikhega.");
    (c.endpoints || []).forEach((ep) => {
      const line = el("div", "ep-call");
      line.appendChild(el("span", "ep-name",
        ep.method + " " + ep.name + " (" + ep.path + ")"));
      if (ep.description) line.appendChild(el("span", "cat", ep.description));
      const callBtn = el("button", "soft", "Chalao");
      callBtn.type = "button";
      callBtn.addEventListener("click", async () => {
        let params = null, body = null;
        try {
          if (paramsIn.value.trim()) params = JSON.parse(paramsIn.value);
          if (bodyIn.value.trim()) body = JSON.parse(bodyIn.value);
        } catch (e) {
          out.textContent = "Params/Body JSON galat hai bro — sahi JSON likho, jaise {\"limit\": 5}";
          return;
        }
        const isWrite = ["POST", "PUT", "PATCH", "DELETE"].indexOf(ep.method) !== -1;
        let approved = false;
        if (isWrite) {
          approved = window.confirm("Ye WRITE wala kaam hai bro: " + ep.method
            + " " + ep.path + " (" + (c.name || c.id) + "). Chalau?");
          if (!approved) { out.textContent = "Approval nahi diya, nahi chalaya bro."; return; }
        }
        out.textContent = "Chal raha hai bro...";
        const r = await postJson("/api/connectors/custom/call", {
          id: c.id, endpoint: ep.name, params: params, body: body,
          approved: approved
        });
        const d = r.data || {};
        if (d.ok) {
          out.textContent = typeof d.result === "string" ? d.result
            : JSON.stringify(d.result, null, 2);
        } else {
          out.textContent = "Nahi chala: " + (d.error || d.message || r.status);
        }
      });
      line.appendChild(callBtn);
      card.appendChild(line);
    });
    const row = el("div", "row");
    const removeBtn = el("button", "soft", "Custom connector hatao");
    removeBtn.type = "button";
    removeBtn.addEventListener("click", async () => {
      if (!window.confirm((c.name || c.id)
          + " hata du bro? Uska saved secret bhi hat jayega.")) return;
      const r = await postJson("/api/connectors/custom/remove", { id: c.id });
      if (r.data && r.data.ok) {
        $("custom-status").textContent = (c.name || c.id) + " hat gaya bro.";
        loadConnectors();
      } else {
        out.textContent = "Hata nahi: " + ((r.data && r.data.error) || r.status);
      }
    });
    row.appendChild(removeBtn);
    card.appendChild(row);
    card.appendChild(out);
    return card;
  }

  // ---- doctor
  async function loadDoctor() {
    try {
      const r = await api("/api/doctor");
      $("doctor-out").textContent = r.data.text
        || (r.data.checks ? JSON.stringify(r.data.checks, null, 2) : "")
        || r.data.message || "Doctor report nahi mili bro.";
    } catch (e) { $("doctor-out").textContent = "Doctor check nahi ho paya bro."; }
  }
  $("doctor-refresh").addEventListener("click", loadDoctor);
  loaders.doctor = loadDoctor;

  // ---- bug bounty
  async function loadBugBounty() {
    try {
      const r = await api("/api/bugbounty");
      $("bb-reported").textContent = r.data.reported || "Abhi kuch nahi hai.";
      $("bb-hunts").textContent = r.data.hunts || "Abhi kuch nahi hai.";
    } catch (e) { $("bb-status").textContent = "Bug bounty data load nahi hua bro."; }
  }
  $("bb-refresh").addEventListener("click", loadBugBounty);
  $("bb-check").addEventListener("click", async () => {
    const domain = $("bb-domain").value.trim(); if (!domain) return;
    const r = await postJson("/api/bugbounty/check", { domain: domain });
    $("bb-status").textContent = r.data.result || r.data.error || "";
  });
  $("bb-recon").addEventListener("click", async () => {
    const domain = $("bb-domain").value.trim(); if (!domain) return;
    $("bb-status").textContent = "Recon chal raha hai bro...";
    const r = await postJson("/api/bugbounty/recon",
      { target: domain, confirmed_authorized: $("bb-authorized").checked });
    $("bb-status").textContent = r.data.result || r.data.error || "";
  });
  loaders.bugbounty = loadBugBounty;

  // ---- backup
  async function backup(action) {
    const r = await postJson("/api/backup/" + action,
      { filename: $("backup-filename").value.trim() || "blanc-backup.json" });
    $("backup-status").textContent = r.data.result || r.data.error || "Ho gaya bro.";
  }
  $("backup-export").addEventListener("click", () => backup("export"));
  $("backup-import").addEventListener("click", () => backup("import"));

  // ---- voice call
  const voiceState = {
    active: false, muted: false, speaker: true, busy: false,
    speaking: false, listening: false, ptt: false, recognition: null,
    timerId: null, startedAt: 0, approvalSpokenId: null, audio: null,
    interimEl: null
  };
  function voiceStatus(text, live) {
    $("voice-status").textContent = text;
    $("voice-dot").classList.toggle("live", !!live);
  }
  function voiceAddMsg(text, who) {
    const box = $("voice-transcript");
    const div = document.createElement("div");
    div.className = "msg " + who; div.textContent = text;
    box.appendChild(div); box.scrollTop = box.scrollHeight;
    return div;
  }
  function cleanForSpeech(text) {
    let t = String(text || "");
    t = t.replace(/```[\s\S]*?```/g, " Code chat me bhej diya hai. ");
    t = t.replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1");
    t = t.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1");
    t = t.replace(/https?:\/\/\S+/g, "link chat me hai");
    t = t.replace(/^\s*#{1,6}\s*/gm, "").replace(/^\s*[-*+]\s+/gm, "");
    t = t.replace(/(\*\*|__)(.*?)\1/g, "$2").replace(/(\*|_)(.*?)\1/g, "$2");
    t = t.replace(/`([^`]*)`/g, "$1").replace(/~~(.*?)~~/g, "$1");
    t = t.replace(/\|/g, ", ").replace(/\s+/g, " ").trim();
    return t;
  }
  function recognitionCtor() {
    return window.SpeechRecognition || window.webkitSpeechRecognition || null;
  }
  function voiceLang() {
    const v = $("voice-lang").value;
    return v === "auto" ? (navigator.language || "hi-IN") : v;
  }
  function populateVoices() {
    if (!("speechSynthesis" in window)) return;
    const sel = $("voice-voice");
    const current = sel.value;
    const lang = voiceLang().slice(0, 2).toLowerCase();
    const voices = window.speechSynthesis.getVoices();
    sel.textContent = "";
    const def = document.createElement("option");
    def.value = ""; def.textContent = "Browser ki default awaaz";
    sel.appendChild(def);
    voices
      .slice()
      .sort((a, b) => {
        const am = a.lang.toLowerCase().indexOf(lang) === 0 ? 0 : 1;
        const bm = b.lang.toLowerCase().indexOf(lang) === 0 ? 0 : 1;
        return am - bm;
      })
      .forEach((v) => {
        const opt = document.createElement("option");
        opt.value = v.name;
        opt.textContent = v.name + " (" + v.lang + ")";
        sel.appendChild(opt);
      });
    if (current) sel.value = current;
  }
  if ("speechSynthesis" in window) {
    populateVoices();
    window.speechSynthesis.onvoiceschanged = populateVoices;
  }
  function stopSpeaking() {
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    if (voiceState.audio) {
      try { voiceState.audio.pause(); } catch (e) {}
      voiceState.audio = null;
    }
    voiceState.speaking = false;
  }
  function speakBrowser(text, done) {
    if (!("speechSynthesis" in window)) { done(); return; }
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = voiceLang();
    utter.rate = parseFloat($("voice-rate").value) || 1;
    utter.pitch = parseFloat($("voice-pitch").value) || 1;
    const wanted = $("voice-voice").value;
    if (wanted) {
      const match = window.speechSynthesis.getVoices()
        .filter((v) => v.name === wanted)[0];
      if (match) utter.voice = match;
    }
    utter.onend = done;
    utter.onerror = done;
    window.speechSynthesis.speak(utter);
  }
  async function speak(text) {
    const spoken = cleanForSpeech(text);
    if (!voiceState.speaker || !spoken) { maybeListen(); return; }
    voiceState.speaking = true;
    voiceStatus("Bol raha hu bro", true);
    const finish = () => {
      voiceState.speaking = false;
      voiceState.audio = null;
      maybeListen();
    };
    if ($("voice-backend").checked) {
      try {
        const res = await fetch("/api/voice/tts", {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({ text: spoken })
        });
        const kind = res.headers.get("Content-Type") || "";
        if (res.ok && kind.indexOf("audio") !== -1) {
          const blob = await res.blob();
          const audio = new Audio(URL.createObjectURL(blob));
          voiceState.audio = audio;
          audio.onended = finish;
          audio.onerror = () => speakBrowser(spoken, finish);
          audio.play();
          return;
        }
        const data = await res.json().catch(() => ({}));
        if (data.error) $("voice-note").textContent = data.error;
      } catch (e) { /* browser awaaz par gir jao */ }
    }
    speakBrowser(spoken, finish);
  }
  function stopListening() {
    if (voiceState.recognition && voiceState.listening) {
      try { voiceState.recognition.stop(); } catch (e) {}
    }
    voiceState.listening = false;
  }
  function maybeListen() {
    if (!voiceState.active || voiceState.muted || voiceState.busy
        || voiceState.speaking || voiceState.listening) return;
    setTimeout(startListening, 350);
  }
  function startListening() {
    if (!voiceState.active || voiceState.muted || voiceState.busy
        || voiceState.speaking || voiceState.listening) return;
    const Ctor = recognitionCtor();
    if (!Ctor) return;
    const rec = new Ctor();
    voiceState.recognition = rec;
    rec.lang = voiceLang();
    rec.interimResults = true;
    rec.continuous = false;
    rec.maxAlternatives = 1;
    rec.onstart = () => {
      voiceState.listening = true;
      voiceStatus(voiceState.ptt ? "Bol bro, sun raha hu (button chhodo to bhejunga)"
                                 : "Sun raha hu bro, bolo", true);
    };
    rec.onresult = (event) => {
      let interim = "", finalText = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const piece = event.results[i][0].transcript;
        if (event.results[i].isFinal) finalText += piece;
        else interim += piece;
      }
      if (interim) {
        if (!voiceState.interimEl) {
          voiceState.interimEl = voiceAddMsg("", "user");
        }
        voiceState.interimEl.textContent = interim;
        $("voice-transcript").scrollTop = $("voice-transcript").scrollHeight;
      }
      if (finalText.trim()) {
        if (voiceState.interimEl) {
          voiceState.interimEl.remove();
          voiceState.interimEl = null;
        }
        handleVoiceText(finalText.trim());
      }
    };
    rec.onerror = (event) => {
      voiceState.listening = false;
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        voiceStatus("Mic ki permission nahi mili bro", false);
        $("voice-note").textContent =
          "Bro, mic band hai. Browser ke address bar ke paas mic wala "
          + "nishan dabakar Allow karo, phir call dobara start karo.";
        endCall(true);
      } else if (event.error === "no-speech") {
        maybeListen();
      } else if (event.error !== "aborted") {
        voiceStatus("Sunne me dikkat aayi bro (" + event.error + ")", false);
        maybeListen();
      }
    };
    rec.onend = () => {
      voiceState.listening = false;
      if (voiceState.interimEl && !voiceState.busy) {
        voiceState.interimEl.remove();
        voiceState.interimEl = null;
      }
      maybeListen();
    };
    try { rec.start(); } catch (e) { voiceState.listening = false; }
  }
  async function handleVoiceText(text) {
    if (!text || voiceState.busy) return;
    voiceState.busy = true;
    stopListening();
    voiceAddMsg(text, "user");
    voiceStatus("Soch raha hu bro", true);
    let reply = "";
    try {
      const r = await postJson("/api/chat",
        { message: text, mode: $("voice-mode").value });
      reply = r.data.reply || "Kuch gadbad ho gayi bro, dobara bolo.";
    } catch (e) {
      reply = "Server se baat nahi ho payi bro. Blanc chal raha hai ya nahi, check karo.";
    }
    voiceAddMsg(reply, "blanc");
    voiceState.busy = false;
    if (voiceState.active || voiceState.ptt) {
      voiceState.ptt = false;
      speak(reply);
    }
  }
  function tickTimer() {
    const secs = Math.floor((Date.now() - voiceState.startedAt) / 1000);
    const mm = String(Math.floor(secs / 60)).padStart(2, "0");
    const ss = String(secs % 60).padStart(2, "0");
    $("voice-timer").textContent = mm + ":" + ss;
  }
  async function startCall() {
    if (!recognitionCtor()) {
      voiceStatus("Is browser me voice call nahi chalegi bro", false);
      $("voice-note").textContent =
        "Bro, is browser me bol kar sunne wala feature (SpeechRecognition) "
        + "nahi hai. Chrome ya Edge browser kholo, wahan chalega. "
        + "Tab tak chat me likh kar kaam karo.";
      return;
    }
    if (!window.isSecureContext) {
      $("voice-note").textContent =
        "Bro, mic ke liye surakshit page chahiye — localhost par chalega, "
        + "phone/LAN par HTTPS lagega. Ye browser ka rule hai.";
      return;
    }
    if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        stream.getTracks().forEach((t) => t.stop());
      } catch (e) {
        voiceStatus("Mic ki permission nahi mili bro", false);
        $("voice-note").textContent =
          "Bro, mic ki permission do tabhi call chalegi. Browser ke "
          + "address bar ke paas mic wala nishan dabakar Allow karo.";
        return;
      }
    }
    voiceState.active = true;
    voiceState.muted = false;
    $("voice-mute").textContent = "Mute";
    $("voice-mute").classList.remove("on");
    $("voice-start").hidden = true;
    $("voice-end").hidden = false;
    voiceState.startedAt = Date.now();
    tickTimer();
    voiceState.timerId = setInterval(tickTimer, 1000);
    voiceAddMsg("Call start ho gayi bro, bolo kya kaam hai.", "system");
    speak("Radhe Radhe bro, main Blanc hu. Bolo, kya kaam hai?");
  }
  function endCall(silent) {
    voiceState.active = false;
    voiceState.ptt = false;
    stopListening();
    stopSpeaking();
    if (voiceState.timerId) clearInterval(voiceState.timerId);
    voiceState.timerId = null;
    $("voice-start").hidden = false;
    $("voice-end").hidden = true;
    if (!silent) {
      voiceStatus("Call khatam ho gayi bro", false);
      voiceAddMsg("Call khatam. Phir baat karenge bro.", "system");
    }
  }
  $("voice-start").addEventListener("click", startCall);
  $("voice-end").addEventListener("click", () => endCall(false));
  $("voice-mute").addEventListener("click", () => {
    voiceState.muted = !voiceState.muted;
    $("voice-mute").textContent = voiceState.muted ? "Unmute" : "Mute";
    $("voice-mute").classList.toggle("on", voiceState.muted);
    if (voiceState.muted) {
      stopListening();
      voiceStatus("Mute hai bro — Blanc sun nahi raha", voiceState.active);
    } else {
      voiceStatus("Sun raha hu bro, bolo", true);
      maybeListen();
    }
  });
  $("voice-speaker").addEventListener("click", () => {
    voiceState.speaker = !voiceState.speaker;
    $("voice-speaker").textContent =
      voiceState.speaker ? "Speaker on" : "Speaker band";
    $("voice-speaker").classList.toggle("on", voiceState.speaker);
    if (!voiceState.speaker) stopSpeaking();
  });
  $("voice-stop-speak").addEventListener("click", () => {
    stopSpeaking();
    voiceStatus("Bolna rok diya bro, ab tum bolo", voiceState.active);
    maybeListen();
  });
  const pttBtn = $("voice-ptt");
  function pttDown(event) {
    event.preventDefault();
    if (!recognitionCtor()) { startCall(); return; }
    stopSpeaking();
    voiceState.ptt = true;
    const wasActive = voiceState.active;
    voiceState.active = true;
    if (!wasActive) {
      voiceState.startedAt = Date.now();
      tickTimer();
      voiceState.timerId = setInterval(tickTimer, 1000);
      $("voice-start").hidden = true;
      $("voice-end").hidden = false;
    }
    startListening();
  }
  function pttUp() {
    if (voiceState.ptt) stopListening();
  }
  pttBtn.addEventListener("mousedown", pttDown);
  pttBtn.addEventListener("touchstart", pttDown);
  pttBtn.addEventListener("mouseup", pttUp);
  pttBtn.addEventListener("mouseleave", pttUp);
  pttBtn.addEventListener("touchend", pttUp);
  $("voice-lang").addEventListener("change", populateVoices);
  ["voice-rate", "voice-pitch"].forEach((id) => {
    $(id).addEventListener("input", () => {
      $(id + "-val").textContent = Number($(id).value).toFixed(1);
    });
  });
  async function loadVoiceSettings() {
    try {
      const r = await api("/api/voice/settings");
      const d = r.data || {};
      const st = d.settings || {};
      if (st.language) $("voice-lang").value = st.language;
      if (st.rate) {
        $("voice-rate").value = st.rate;
        $("voice-rate-val").textContent = Number(st.rate).toFixed(1);
      }
      if (st.pitch) {
        $("voice-pitch").value = st.pitch;
        $("voice-pitch-val").textContent = Number(st.pitch).toFixed(1);
      }
      if (typeof st.speaker === "boolean") {
        voiceState.speaker = st.speaker;
        $("voice-speaker").textContent =
          st.speaker ? "Speaker on" : "Speaker band";
        $("voice-speaker").classList.toggle("on", st.speaker);
      }
      populateVoices();
      if (st.voice) $("voice-voice").value = st.voice;
      let note = d.note || "";
      if (d.edge_tts) note += " edge-tts ready hai — achhi awaaz wala option on kar sakte ho.";
      if (d.whisper) note += " Whisper ready hai — Telegram/WhatsApp voice note bhi samajh aayega.";
      $("voice-note").textContent = note;
    } catch (e) { /* settings na mile to default chalega */ }
  }
  $("voice-save").addEventListener("click", async () => {
    const r = await postJson("/api/voice/settings", {
      language: $("voice-lang").value,
      voice: $("voice-voice").value,
      rate: parseFloat($("voice-rate").value),
      pitch: parseFloat($("voice-pitch").value),
      speaker: voiceState.speaker
    });
    $("voice-note").textContent = (r.data && r.data.ok)
      ? "Voice settings save ho gayi bro."
      : "Save nahi hua: " + ((r.data && r.data.error) || r.status);
  });
  $("voice-approval-approve").addEventListener("click", () => resolveApproval(true));
  $("voice-approval-deny").addEventListener("click", () => resolveApproval(false));
  loaders.voice = loadVoiceSettings;

  loadHistory();
  pollApproval();
  setInterval(pollApproval, 1500);
</script>
</body>
</html>
"""

_LOGIN_PAGE = r"""<!DOCTYPE html>
<html lang="hi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Blanc — PIN daalo</title>
<style>
  * { box-sizing:border-box; }
  body { margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;
    background:#f6f6f4; color:#1c1f23; }
  .box { width:min(360px,92vw); background:#ffffff; border:1px solid #e4e2dc;
    border-radius:16px; padding:30px 26px; text-align:center;
    box-shadow:0 1px 2px rgba(28,31,35,.05), 0 8px 28px rgba(28,31,35,.06); }
  .box h1 { margin:0 0 6px; font-size:26px; font-weight:650; letter-spacing:-.015em; }
  input { width:100%; padding:12px; font-size:16px; border-radius:9px; text-align:center;
    border:1px solid #e4e2dc; background:#fff; color:#1c1f23; outline:none; font-family:inherit; }
  input:focus { border-color:#14665a; box-shadow:0 0 0 3px #e7f0ed; }
  button { width:100%; margin-top:12px; padding:12px; font-size:15px; font-weight:600;
    border:0; border-radius:9px; background:#14665a; color:#fff; cursor:pointer; font-family:inherit; }
  p { color:#6a7078; line-height:1.55; }
  #err { color:#b3261e; min-height:20px; }
</style>
</head>
<body>
<div class="box">
  <h1>Blanc</h1>
  <p>Bro, ye Blanc tumhara apna hai — andar aane ke liye PIN daalo.</p>
  <form id="login-form">
    <input id="pin" type="password" inputmode="numeric" placeholder="PIN" autocomplete="current-password">
    <button type="submit">Andar aao</button>
  </form>
  <p id="err"></p>
</div>
<script>
  document.getElementById("login-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const pin = document.getElementById("pin").value;
    try {
      const res = await fetch("/api/login", { method: "POST",
        headers: {"Content-Type": "application/json"}, body: JSON.stringify({pin: pin}) });
      if (res.ok) { window.location.href = "/"; }
      else { document.getElementById("err").textContent = "PIN galat hai bro, dobara try karo."; }
    } catch (e) {
      document.getElementById("err").textContent = "Server se baat nahi ho payi bro.";
    }
  });
</script>
</body>
</html>
"""


def render_page(character_html=""):
    """Poora web app page HTML return karo (character iframe srcdoc me)."""
    return _PAGE.replace("__CHARACTER__", _character_block(character_html or ""))


# ------------------------------------------------------------------ server
def make_server(host="127.0.0.1", port=8765, agent_runner=None, tools=None,
                memory=None, approval_broker=None, env=None, env_path=None,
                character_path=None, whatsapp_bot=None, doctor_fn=None,
                settings_tester=None, settings_models_fetcher=None,
                on_settings_saved=None,
                custom_store_path=None, on_connectors_changed=None,
                audit_path=None, voice_tts_runner=None,
                voice_transcribe_transport=None):
    """HTTP server bana kar return karo (caller serve_forever chalaye).

    port=0 doge to OS khaali port chunta hai (tests ke liye); asal port
    server.server_address[1] se milega. server.approval_broker par broker
    milta hai (diya gaya ya naya banaya hua) taaki ApprovalGate se jod sako.

    Security: host localhost na ho aur BLANC_WEB_PIN set na ho to
    ValueError — LAN/VPS bina PIN nahi chalega bro.
    """
    env_path = Path(env_path) if env_path else BASE_DIR / ".env"
    # Custom connectors (secret samet) .env ke paas wali file me rehte hain;
    # asal project me ye <project>/custom_connectors.json hi hai.
    custom_store_path = (Path(custom_store_path) if custom_store_path
                         else env_path.parent / "custom_connectors.json")
    # Full Permission Mode ka audit log workspace me rehta hai.
    audit_path = (Path(audit_path) if audit_path
                  else env_path.parent / "workspace" / "audit_log.jsonl")
    if character_path is None:
        default_character = BASE_DIR / "assets" / "blanc-character.html"
        if default_character.is_file():
            character_path = default_character

    # Effective env: os.environ (env na diya ho to) < .env file < diya gaya
    # env dict. Settings save hone par .env ki nayi values isme ghus jati
    # hain, taaki GET hamesha taaza masked haalat dikhaye.
    overrides = ({str(k): str(v) for k, v in dict(env).items()}
                 if env else {})
    merged = {}
    if env is None:
        merged.update(os.environ)
    merged.update(blanc_settings.read_env_file(env_path))
    merged.update(overrides)
    state = {"env": merged, "lock": threading.Lock(),
             "overrides": overrides, "env_given": env is not None}
    pin = str(merged.get("BLANC_WEB_PIN", "") or "").strip()

    host_key = str(host or "").strip().lower().strip("[]")
    if host_key not in LOCAL_HOSTS and not pin:
        raise ValueError(
            "Ruko bro — LAN/VPS par bina PIN ke Blanc nahi chalega. "
            ".env me BLANC_WEB_PIN set karo, phir dobara start karo. "
            "Sirf is computer par chalana hai to host 127.0.0.1 rakho."
        )

    broker = approval_broker if approval_broker is not None else ApprovalBroker()

    def effective_env():
        """Taaza env: os.environ (env na diya ho to) < .env file < overrides.

        .env har baar padhi jati hai taaki Connectors page se connect/
        disconnect karte hi status turant sahi dikhe. Connector badalne
        par uske field overrides hat jate hain (neeche dekho), warna
        purani di hui value disconnect ke baad bhi configured dikhati.
        """
        with state["lock"]:
            overrides = dict(state["overrides"])
            env_given = state["env_given"]
        merged = {}
        if not env_given:
            merged.update(os.environ)
        merged.update(blanc_settings.read_env_file(env_path))
        merged.update(overrides)
        return merged

    def full_permission_enabled():
        value = str(effective_env().get("BLANC_FULL_PERMISSION", "")
                    or "").strip().lower()
        return value in ("1", "true", "yes", "on", "haan")

    def audit_entries(limit=50):
        try:
            lines = audit_path.read_text(
                encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            return []
        entries = []
        for line in lines[-max(1, int(limit or 50)):]:
            try:
                item = json.loads(line)
            except (ValueError, TypeError):
                continue
            if isinstance(item, dict):
                entries.append({
                    "time": str(item.get("time", "")),
                    "action": str(item.get("action", ""))[:500],
                    "decision": str(item.get("decision", "")),
                    "mode": str(item.get("mode", "")),
                })
        entries.reverse()
        return entries

    def connectors_changed(connector_id=None):
        """Connector badla: overrides saaf, tools/agent ko khabar do."""
        if connector_id:
            names = set()
            for item in catalog_items():
                if item.get("id") == connector_id:
                    for field in item.get("fields") or []:
                        names.add(field.get("env") or field.get("key"))
                        names.add(field.get("key"))
            with state["lock"]:
                for name in names:
                    if name:
                        state["overrides"].pop(str(name), None)
        # Tools ka env bhi taaza kar do taaki agent bina restart naye
        # connector use kar sake (secret sirf andar rehta hai).
        tools_env = getattr(tools, "env", None)
        if isinstance(tools_env, dict):
            fresh = blanc_settings.read_env_file(env_path)
            tools_env.update(fresh)
        if on_connectors_changed is not None:
            try:
                _call_flexible(on_connectors_changed)
            except Exception:
                pass

    def catalog_items():
        """Catalog + status, masked. Catalog missing ho to purani list."""
        catalog = _catalog_module()
        if catalog is not None and hasattr(catalog, "get_catalog"):
            try:
                raw = catalog.get_catalog(
                    effective_env(),
                    custom_store_path=str(custom_store_path))
            except TypeError:
                raw = catalog.get_catalog(effective_env())
            items = []
            for item in raw or []:
                normalized = _normalize_connector(item)
                if normalized:
                    items.append(normalized)
            return items
        items = []
        for item in blanc_settings.connector_status(effective_env()):
            normalized = _normalize_connector(item)
            if normalized:
                items.append(normalized)
        return items

    def custom_items():
        catalog = _catalog_module()
        if catalog is None or not hasattr(catalog, "list_custom_connectors"):
            return []
        try:
            raw = catalog.list_custom_connectors(str(custom_store_path))
        except Exception:
            return []
        items = []
        for item in raw or []:
            normalized = _normalize_custom(item)
            if normalized:
                items.append(normalized)
        return items

    # ---------------------------------------------------------- data helpers
    def history_items():
        fn = _method(memory, "recent_conversation")
        if fn is None:
            return [], "Memory setup nahi hai bro — purani chat nahi dikhegi."
        raw = _call_flexible(fn, 50)
        items = []
        for item in raw or []:
            if isinstance(item, dict) and item.get("content"):
                items.append({"role": str(item.get("role", "assistant")),
                              "content": str(item["content"])})
            elif isinstance(item, str) and item:
                items.append({"role": "assistant", "content": item})
        return items, None

    def goals_items():
        fn = _method(memory, "list_goals") or _method(tools, "list_goals")
        if fn is None:
            return None
        return _as_items(fn())

    def reminders_items():
        fn = _method(memory, "list_reminders") or _method(tools, "list_reminders")
        if fn is None:
            return None
        return _as_items(_call_flexible(fn, False))

    class BlancWebHandler(BaseHTTPRequestHandler):
        server_version = "BlancWebApp"

        def log_message(self, format, *args):
            pass  # console saaf rakho

        # ------------------------------------------------------ responses
        def _send(self, status, body, content_type, extra_headers=None):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for key, val in (extra_headers or {}).items():
                self.send_header(key, val)
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status, payload, extra_headers=None):
            self._send(status, json.dumps(payload, default=str),
                       "application/json; charset=utf-8", extra_headers)

        def _error(self, status, message):
            self._send_json(status, {"ok": False, "error": str(message)})

        # ------------------------------------------------------ request body
        def _read_body(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0:
                return b""
            if length > MAX_BODY:
                raise ValueError("Body bahut badi hai bro.")
            return self.rfile.read(length)

        def _read_json(self):
            raw = self._read_body()
            if not raw:
                return {}
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}

        # ------------------------------------------------------ auth
        def _authed(self):
            if not pin:
                return True
            header_pin = str(self.headers.get("X-Blanc-Pin") or "").strip()
            if header_pin and hmac.compare_digest(header_pin, pin):
                return True
            cookie_header = self.headers.get("Cookie") or ""
            if cookie_header:
                cookie = SimpleCookie()
                try:
                    cookie.load(cookie_header)
                except Exception:
                    cookie = SimpleCookie()
                morsel = cookie.get("blanc_pin")
                if morsel is not None and hmac.compare_digest(
                        str(morsel.value).strip(), pin):
                    return True
            return False

        def _require_auth(self, path):
            """True = aage badho. False = 401 bhej diya gaya hai."""
            if not pin:
                return True
            if path in ("/health", "/webhook/whatsapp", "/login", "/api/login"):
                return True
            if path == "/" or path.startswith("/api/") or path in (
                    "/chat", "/history", "/panel", "/approval"):
                if self._authed():
                    return True
                self._send_json(401, {
                    "ok": False,
                    "error": "PIN chahiye bro — sahi PIN daalo, phir andar aao.",
                })
                return False
            return True

        # ------------------------------------------------------ GET
        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            if not self._require_auth(path):
                return
            try:
                if path == "/":
                    page = render_page(_read_character(character_path))
                    self._send(200, page, "text/html; charset=utf-8")
                elif path == "/login":
                    self._send(200, _LOGIN_PAGE, "text/html; charset=utf-8")
                elif path == "/health":
                    self._send_json(200, {"status": "ok", "agent": "Blanc"})
                elif path in ("/api/history", "/history"):
                    items, note = history_items()
                    payload = {"history": items}
                    if note:
                        payload["note"] = note
                    self._send_json(200, payload)
                elif path == "/panel":
                    self._send_json(200, {
                        "goals": goals_items() or [],
                        "reminders": reminders_items() or [],
                    })
                elif path in ("/api/approval", "/approval"):
                    self._send_json(200, {"pending": broker.pending()})
                elif path == "/api/settings":
                    providers = blanc_settings.provider_settings(effective_env())
                    self._send_json(200, {
                        "providers": providers,
                        "order": [p["id"] for p in providers],
                        "full_permission": full_permission_enabled(),
                    })
                elif path == "/api/full-permission":
                    self._send_json(200, {
                        "ok": True, "enabled": full_permission_enabled(),
                    })
                elif path == "/api/audit":
                    try:
                        limit = int(query.get("limit") or 50)
                    except ValueError:
                        limit = 50
                    self._send_json(200, {
                        "ok": True, "entries": audit_entries(limit),
                    })
                elif path == "/api/tools":
                    self._get_tools()
                elif path == "/api/memory":
                    self._get_memory(query.get("q", ""))
                elif path == "/api/goals":
                    items = goals_items()
                    payload = {"goals": items or []}
                    if items is None:
                        payload["note"] = "Goals setup nahi hai bro — memory jodo pehle."
                    self._send_json(200, payload)
                elif path == "/api/reminders":
                    items = reminders_items()
                    payload = {"reminders": items or []}
                    if items is None:
                        payload["note"] = "Reminders setup nahi hai bro — memory jodo pehle."
                    self._send_json(200, payload)
                elif path == "/api/scheduler":
                    self._get_scheduler()
                elif path == "/api/trade":
                    self._get_trade()
                elif path == "/api/connectors":
                    self._get_connectors()
                elif path == "/api/connectors/custom":
                    self._send_json(200, {"ok": True,
                                          "custom": custom_items()})
                elif path == "/api/voice/settings":
                    self._get_voice_settings()
                elif path == "/api/doctor":
                    self._get_doctor()
                elif path == "/api/bugbounty":
                    self._get_bugbounty()
                elif path == "/webhook/whatsapp":
                    self._whatsapp_verify(query)
                else:
                    self._error(404, "Ye page nahi mila bro.")
            except Exception as exc:
                self._error(500, f"Kuch gadbad ho gayi bro: {exc}")

        def _get_tools(self):
            fn = _method(tools, "tool_names")
            if fn is None:
                self._send_json(200, {
                    "tools": [],
                    "note": "Tools ki list setup nahi hai bro — tools.tool_names() jodo.",
                })
                return
            names = fn()
            self._send_json(200, {"tools": _as_items(names)})

        def _get_memory(self, query):
            fn = _method(memory, "search_memory") or _method(tools, "search_memory")
            if fn is None:
                self._send_json(200, {
                    "results": [], "memories": [],
                    "note": "Memory setup nahi hai bro.",
                })
                return
            items = _as_items(fn(query))
            self._send_json(200, {"results": items, "memories": items})

        def _get_scheduler(self):
            fn = _method(tools, "list_scheduled")
            if fn is None:
                self._send_json(200, {
                    "scheduled": [], "items": [], "text": "",
                    "note": "Scheduler setup nahi hai bro.",
                })
                return
            result = fn()
            if isinstance(result, str):
                self._send_json(200, {"scheduled": result, "items": [],
                                      "text": result})
            else:
                items = _as_items(result)
                self._send_json(200, {"scheduled": items, "items": items,
                                      "text": ""})

        def _get_trade(self):
            fn = _method(tools, "paper_report")
            if fn is None:
                self._send_json(200, {
                    "report": "",
                    "note": "Paper trading setup nahi hai bro.",
                })
                return
            self._send_json(200, {"report": str(fn())})

        def _get_bugbounty(self):
            reported_fn = _method(tools, "bb_list_reported")
            hunts_fn = _method(tools, "bb_list_hunts")
            self._send_json(200, {
                "reported": str(reported_fn()) if reported_fn else "Bug bounty setup nahi hai bro.",
                "hunts": str(hunts_fn()) if hunts_fn else "",
            })

        def _bugbounty_call(self, name, *args):
            fn = _method(tools, name)
            if fn is None:
                self._send_json(200, {"result": "Bug bounty setup nahi hai bro."})
                return
            self._send_json(200, {"result": str(fn(*args))})

        def _bugbounty_recon(self, data):
            fn = _method(tools, "bb_recon")
            if fn is None:
                self._send_json(200, {"result": "Bug bounty setup nahi hai bro."})
                return
            result = fn(str(data.get("target", "")),
                        confirmed_authorized=bool(data.get("confirmed_authorized")))
            self._send_json(200, {"result": str(result)})

        def _bugbounty_draft(self, data):
            fn = _method(tools, "bb_report_draft")
            if fn is None:
                self._send_json(200, {"result": "Bug bounty setup nahi hai bro."})
                return
            result = fn(str(data.get("vulnerability", "")), str(data.get("severity", "")),
                        str(data.get("endpoint", "")), str(data.get("what_happens", "")),
                        str(data.get("poc", "")), str(data.get("impact", "")),
                        str(data.get("fix", "")))
            self._send_json(200, {"result": str(result)})

        def _bugbounty_log(self, data):
            fn = _method(tools, "bb_log_hunt")
            if fn is None:
                self._send_json(200, {"result": "Bug bounty setup nahi hai bro."})
                return
            result = fn(str(data.get("target", "")), str(data.get("checks", "")),
                        str(data.get("result", "")), note=str(data.get("note", "")))
            self._send_json(200, {"result": str(result)})

        def _get_doctor(self):
            if doctor_fn is None:
                self._send_json(200, {
                    "doctor": None, "text": "", "checks": [],
                    "message": "Doctor setup nahi hai bro — doctor_fn jodo pehle.",
                })
                return
            result = _call_flexible(doctor_fn, effective_env())
            if isinstance(result, str):
                self._send_json(200, {"doctor": result, "text": result,
                                      "checks": []})
            elif isinstance(result, (list, tuple)):
                checks = _as_items(result)
                self._send_json(200, {"doctor": checks, "checks": checks,
                                      "text": "\n".join(str(c) for c in checks)})
            elif isinstance(result, dict):
                self._send_json(200, {"doctor": _json_safe(result),
                                      "text": str(result.get("text", "")),
                                      "checks": _as_items(result.get("checks"))})
            else:
                self._send_json(200, {"doctor": str(result),
                                      "text": str(result), "checks": []})

        # ------------------------------------------------------ WhatsApp
        def _whatsapp_verify(self, query):
            mode = query.get("hub.mode", "")
            token = query.get("hub.verify_token", "")
            challenge = query.get("hub.challenge", "")
            params = {"hub.mode": mode, "hub.verify_token": token,
                      "hub.challenge": challenge,
                      "mode": mode, "verify_token": token,
                      "challenge": challenge}
            verify = _method(whatsapp_bot, "verify")
            if verify is None:
                try:
                    import blanc_whatsapp
                    verify = getattr(blanc_whatsapp, "verify_webhook", None)
                    if not callable(verify):
                        verify = None
                except Exception:
                    verify = None
            if verify is None:
                self._send(403, "WhatsApp setup nahi hai bro.",
                           "text/plain; charset=utf-8")
                return
            try:
                result = verify(params, effective_env())
            except TypeError:
                try:
                    result = _call_flexible(verify, params, mode, token, challenge)
                except Exception:
                    result = None
            except Exception:
                result = None
            if isinstance(result, tuple) and len(result) == 2:
                status, body = result
                self._send(int(status), str(body), "text/plain; charset=utf-8")
            elif isinstance(result, str) and result:
                self._send(200, result, "text/plain; charset=utf-8")
            elif result is True and challenge:
                self._send(200, challenge, "text/plain; charset=utf-8")
            elif isinstance(result, dict) and result.get("challenge"):
                self._send(200, str(result["challenge"]),
                           "text/plain; charset=utf-8")
            else:
                self._send(403, "Verify nahi hua bro.",
                           "text/plain; charset=utf-8")

        def _whatsapp_post(self):
            raw = self._read_body()
            if whatsapp_bot is None:
                self._send_json(503, {
                    "ok": False,
                    "error": ("WhatsApp bot setup nahi hai bro — .env me "
                              "WHATSAPP_TOKEN, WHATSAPP_PHONE_NUMBER_ID, "
                              "WHATSAPP_VERIFY_TOKEN aur "
                              "WHATSAPP_ALLOWED_NUMBERS daalo, phir bot jodo."),
                })
                return
            handler = _method(whatsapp_bot, "handle_payload")
            if handler is None:
                self._send_json(503, {
                    "ok": False,
                    "error": "WhatsApp bot me handle_payload nahi hai bro.",
                })
                return
            signature = self.headers.get("X-Hub-Signature-256") or ""
            headers = {k: v for k, v in self.headers.items()}
            try:
                result = _call_flexible(handler, raw, signature, headers)
            except Exception as exc:
                self._error(500, f"WhatsApp message sambhal nahi paya bro: {exc}")
                return
            if isinstance(result, dict):
                payload = dict(result)
                payload.setdefault("ok", True)
                self._send_json(200, _json_safe(payload))
            elif result is False:
                self._send_json(403, {"ok": False,
                                      "error": "WhatsApp verify fail ho gaya bro."})
            elif isinstance(result, str):
                self._send_json(200, {"ok": True, "reply": result})
            else:
                self._send_json(200, {"ok": True})

        # ------------------------------------------------------ POST
        def do_POST(self):
            parsed = urlparse(self.path)
            path = parsed.path
            if not self._require_auth(path):
                return
            try:
                if path == "/webhook/whatsapp":
                    self._whatsapp_post()
                    return
                try:
                    data = self._read_json()
                except (ValueError, UnicodeDecodeError):
                    self._error(400, "Galat JSON bheja gaya bro.")
                    return
                if path == "/api/login":
                    self._login(data)
                elif path in ("/api/chat", "/chat"):
                    self._chat(data)
                elif path in ("/api/approval", "/approval"):
                    approved = bool(data.get("approved"))
                    ok = broker.resolve(approved)
                    self._send_json(200, {"ok": ok, "approved": approved})
                elif path == "/api/settings":
                    self._save_settings(data)
                elif path == "/api/settings/test":
                    self._test_settings(data)
                elif path == "/api/settings/models":
                    self._fetch_models(data)
                elif path == "/api/voice/settings":
                    self._save_voice_settings(data)
                elif path == "/api/voice/tts":
                    self._voice_tts(data)
                elif path == "/api/voice/transcribe":
                    self._voice_transcribe(data)
                elif path == "/api/full-permission":
                    self._set_full_permission(data)
                elif path == "/api/connectors/connect":
                    self._connector_connect(data)
                elif path == "/api/connectors/test":
                    self._connector_test(data)
                elif path == "/api/connectors/disconnect":
                    self._connector_disconnect(data)
                elif path == "/api/connectors/enable":
                    self._connector_enable(data)
                elif path == "/api/connectors/custom":
                    self._custom_add(data)
                elif path == "/api/connectors/custom/remove":
                    self._custom_remove(data)
                elif path == "/api/connectors/custom/call":
                    self._custom_call(data)
                elif path == "/api/memory/forget":
                    self._memory_forget(data)
                elif path == "/api/memory/correct":
                    self._memory_correct(data)
                elif path == "/api/goals":
                    self._add_goal(data)
                elif path == "/api/goals/progress":
                    self._goal_progress(data)
                elif path == "/api/reminders":
                    self._add_reminder(data)
                elif path == "/api/scheduler":
                    self._schedule(data)
                elif path == "/api/watch":
                    self._watch(data)
                elif path == "/api/documents":
                    self._document(data)
                elif path == "/api/backup/export":
                    self._backup(data, "export_backup")
                elif path == "/api/backup/import":
                    self._backup(data, "import_backup")
                elif path == "/api/bugbounty/check":
                    self._bugbounty_call("bb_check_duplicate",
                                         str(data.get("domain", "")))
                elif path == "/api/bugbounty/recon":
                    self._bugbounty_recon(data)
                elif path == "/api/bugbounty/draft":
                    self._bugbounty_draft(data)
                elif path == "/api/bugbounty/log":
                    self._bugbounty_log(data)
                else:
                    self._error(404, "Ye page nahi mila bro.")
            except Exception as exc:
                self._error(500, f"Kuch gadbad ho gayi bro: {exc}")

        # ------------------------------------------------------ voice
        def _get_voice_settings(self):
            if blanc_voice is None:
                self._error(503, "Voice module setup nahi hai bro.")
                return
            payload = blanc_voice.voice_status(effective_env())
            payload["ok"] = True
            payload["full_permission"] = full_permission_enabled()
            self._send_json(200, payload)

        def _save_voice_settings(self, data):
            if blanc_voice is None:
                self._error(503, "Voice module setup nahi hai bro.")
                return
            try:
                settings = blanc_voice.save_voice_settings(env_path, data)
            except ValueError as exc:
                self._error(400, str(exc))
                return
            with state["lock"]:
                for name in ("BLANC_VOICE_LANG", "BLANC_VOICE_NAME",
                             "BLANC_VOICE_RATE", "BLANC_VOICE_PITCH",
                             "BLANC_VOICE_SPEAKER", "BLANC_EDGE_VOICE"):
                    state["overrides"].pop(name, None)
                state["env"].update(blanc_settings.read_env_file(env_path))
            self._send_json(200, {"ok": True, "settings": settings,
                                  "message": "Voice settings save ho gayi bro."})

        def _voice_tts(self, data):
            if blanc_voice is None:
                self._error(503, "Voice module setup nahi hai bro.")
                return
            audio, message = blanc_voice.synthesize_tts(
                str(data.get("text", "")), env=effective_env(),
                runner=voice_tts_runner)
            if not audio:
                self._send_json(503, {"ok": False, "error": message,
                                      "fallback": "browser"})
                return
            self._send(200, audio, "audio/mpeg")

        def _voice_transcribe(self, data):
            if blanc_voice is None:
                self._error(503, "Voice module setup nahi hai bro.")
                return
            encoded = str(data.get("audio_base64", "") or "")
            if not encoded:
                self._error(400, "Audio bhejo bro (audio_base64 me).")
                return
            try:
                audio = base64.b64decode(encoded, validate=True)
            except (ValueError, TypeError):
                self._error(400, "Audio sahi format me nahi hai bro.")
                return
            text, message = blanc_voice.transcribe_audio(
                audio,
                filename=str(data.get("filename", "audio.ogg")),
                env=effective_env(),
                transport=voice_transcribe_transport,
                language=str(data.get("language", "") or "") or None)
            if text is None:
                self._send_json(503, {"ok": False, "error": message})
                return
            self._send_json(200, {"ok": True, "text": text,
                                  "message": message})

        # ------------------------------------------------------ connectors
        def _get_connectors(self):
            items = catalog_items()
            categories = []
            for item in items:
                if item["category"] not in categories:
                    categories.append(item["category"])
            self._send_json(200, {
                "ok": True,
                "connectors": items,
                "categories": sorted(categories),
                "custom": custom_items(),
            })

        def _catalog_or_503(self):
            catalog = _catalog_module()
            if catalog is None:
                self._error(503, "Connector catalog abhi available nahi hai "
                                 "bro — blanc_catalog module chahiye.")
            return catalog

        def _connector_id(self, data):
            return str(data.get("id") or data.get("connector_id")
                       or "").strip()

        def _connector_connect(self, data):
            catalog = self._catalog_or_503()
            if catalog is None:
                return
            cid = self._connector_id(data)
            fields = data.get("fields")
            if not cid or not isinstance(fields, dict) or not fields:
                self._error(400, "Connector id aur fields bhar ke bhejo bro.")
                return
            clean = {str(k): str(v) for k, v in fields.items()
                     if v is not None and str(v).strip() != ""}
            if not clean:
                self._error(400, "Koi field bhara hi nahi bro — pehle bharo.")
                return
            try:
                catalog.save_connector_fields(str(env_path), cid, clean)
            except (ValueError, KeyError) as exc:
                self._error(400, f"Connect nahi hua bro: {exc}")
                return
            connectors_changed(cid)
            item = next((i for i in catalog_items() if i["id"] == cid), None)
            self._send_json(200, {
                "ok": True, "connector": item,
                "message": "Connect ho gaya bro — ab Test dabakar check karo. "
                           "Secret masked hi dikhega.",
            })

        def _connector_test(self, data):
            catalog = self._catalog_or_503()
            if catalog is None:
                return
            cid = self._connector_id(data)
            if not cid:
                self._error(400, "Kaun sa connector test karna hai bro — id bhejo.")
                return
            try:
                result = catalog.test_connector(cid, effective_env())
            except Exception as exc:
                result = {"ok": False,
                          "message": f"Test fail ho gaya bro: {exc}"}
            if isinstance(result, bool):
                result = {"ok": result,
                          "message": "Connection chal gaya bro." if result
                          else "Connection fail ho gaya bro."}
            elif isinstance(result, str):
                result = {"ok": True, "message": result}
            elif not isinstance(result, dict):
                result = {"ok": bool(result), "message": str(result)}
            # Test message me galti se secret aa jaye to mask kar do.
            message = str(result.get("message", "") or "")
            for value in effective_env().values():
                value = str(value or "")
                if len(value) >= 8 and value in message:
                    message = message.replace(value, "****")
            self._send_json(200, {"ok": bool(result.get("ok")),
                                  "message": message})

        def _fetch_models(self, data):
            """Key ke baad provider se model list lao (key bahar nahi jati)."""
            provider, pid = self._resolve_provider(data)
            if provider is None:
                self._error(400, f"Unknown provider id: {pid!r} — ye nahi chalega bro.")
                return
            try:
                if settings_models_fetcher is not None:
                    result = _call_flexible(settings_models_fetcher, provider)
                else:
                    result = blanc_settings.fetch_models(provider)
            except Exception as exc:
                result = {"ok": False, "models": [], "count": 0,
                          "message": f"Model fetch fail ho gaya bro: {exc}"}
            if isinstance(result, (list, tuple)):
                models = [str(m) for m in result if str(m).strip()]
                result = {"ok": bool(models), "models": models,
                          "count": len(models),
                          "message": f"{len(models)} model mil gaye bro."}
            elif not isinstance(result, dict):
                result = {"ok": False, "models": [], "count": 0,
                          "message": str(result)}
            models = [str(m) for m in (result.get("models") or [])
                      if str(m).strip()]
            message = str(result.get("message", "") or "")
            if provider.get("api_key"):
                message = message.replace(provider["api_key"], "****")
                models = [m for m in models if provider["api_key"] not in m]
            self._send_json(200, {
                "ok": bool(result.get("ok")) and bool(models),
                "models": models,
                "count": len(models),
                "message": message,
            })

        def _connector_disconnect(self, data):
            catalog = self._catalog_or_503()
            if catalog is None:
                return
            cid = self._connector_id(data)
            if not cid:
                self._error(400, "Kaun sa connector disconnect karna hai bro?")
                return
            try:
                catalog.disconnect_connector(str(env_path), cid)
            except (ValueError, KeyError) as exc:
                self._error(400, f"Disconnect nahi hua bro: {exc}")
                return
            connectors_changed(cid)
            item = next((i for i in catalog_items() if i["id"] == cid), None)
            self._send_json(200, {
                "ok": True, "connector": item,
                "message": "Disconnect ho gaya bro — saved secret hat gaya.",
            })

        def _connector_enable(self, data):
            catalog = self._catalog_or_503()
            if catalog is None:
                return
            cid = self._connector_id(data)
            if not cid or "enabled" not in data:
                self._error(400, "Connector id aur enabled (true/false) bhejo bro.")
                return
            enabled = bool(data.get("enabled"))
            try:
                catalog.set_connector_enabled(str(env_path), cid, enabled)
            except (ValueError, KeyError) as exc:
                self._error(400, f"Toggle nahi hua bro: {exc}")
                return
            connectors_changed(cid)
            item = next((i for i in catalog_items() if i["id"] == cid), None)
            self._send_json(200, {
                "ok": True, "connector": item, "enabled": enabled,
                "message": "Connector chalu kar diya bro." if enabled
                           else "Connector band kar diya bro.",
            })

        def _custom_add(self, data):
            catalog = self._catalog_or_503()
            if catalog is None:
                return
            spec_in = data.get("spec") if isinstance(
                data.get("spec"), dict) else data
            endpoints = []
            for ep in spec_in.get("endpoints") or []:
                if isinstance(ep, dict):
                    endpoints.append({
                        "name": str(ep.get("name", "") or "").strip(),
                        "method": str(ep.get("method", "GET") or "GET").upper(),
                        "path": str(ep.get("path", "") or "").strip(),
                        "description": str(ep.get("description", "") or ""),
                    })
            spec = {
                "name": str(spec_in.get("name", "") or "").strip(),
                "base_url": str(spec_in.get("base_url", "") or "").strip(),
                "auth_type": str(spec_in.get("auth_type", "none")
                                 or "none").strip().lower(),
                "header_name": str(spec_in.get("header_name", "") or "").strip(),
                "username": str(spec_in.get("username", "") or "").strip(),
                "secret": str(spec_in.get("secret", "") or ""),
                "endpoints": endpoints,
            }
            spec["auth"] = {
                "type": spec["auth_type"],
                "header_name": spec["header_name"],
                "username": spec["username"],
                "secret": spec["secret"],
            }
            if not spec["name"] or not spec["base_url"]:
                self._error(400, "Custom connector ka naam aur base URL "
                                 "dono chahiye bro.")
                return
            if not endpoints or any(not e["name"] or not e["path"]
                                    for e in endpoints):
                self._error(400, "Kam se kam ek endpoint ka naam aur path "
                                 "bharo bro.")
                return
            if spec["auth_type"] not in ("none", "api_key", "bearer", "basic"):
                self._error(400, "Auth type galat hai bro — none, api_key, "
                                 "bearer ya basic me se chuno.")
                return
            try:
                created = catalog.add_custom_connector(
                    str(custom_store_path), spec)
            except (ValueError, KeyError) as exc:
                self._error(400, f"Custom connector save nahi hua bro: {exc}")
                return
            connectors_changed()
            self._send_json(200, {
                "ok": True,
                "custom": _normalize_custom(created) if isinstance(
                    created, dict) else None,
                "custom_list": custom_items(),
                "message": "Custom connector jud gaya bro — secret masked "
                           "hi dikhega.",
            })

        def _custom_remove(self, data):
            catalog = self._catalog_or_503()
            if catalog is None:
                return
            cid = str(data.get("id") or data.get("custom_id") or "").strip()
            if not cid:
                self._error(400, "Kaun sa custom connector hatana hai bro?")
                return
            try:
                catalog.remove_custom_connector(str(custom_store_path), cid)
            except (ValueError, KeyError) as exc:
                self._error(400, f"Hata nahi bro: {exc}")
                return
            connectors_changed()
            self._send_json(200, {
                "ok": True, "custom": custom_items(),
                "message": "Custom connector hat gaya bro.",
            })

        def _custom_call(self, data):
            catalog = self._catalog_or_503()
            if catalog is None:
                return
            cid = str(data.get("id") or data.get("custom_id") or "").strip()
            endpoint = str(data.get("endpoint") or "").strip()
            if not cid or not endpoint:
                self._error(400, "Custom connector id aur endpoint ka naam "
                                 "dono bhejo bro.")
                return
            params = data.get("params")
            body = data.get("body")
            if params is not None and not isinstance(params, dict):
                self._error(400, "Params JSON object hona chahiye bro.")
                return
            if body is not None and not isinstance(body, dict):
                self._error(400, "Body JSON object hona chahiye bro.")
                return
            approved = bool(data.get("approved"))
            # Write method bina approval ke yahi ruk jayega — catalog ko
            # bhi approval callback jata hai, dohari suraksha.
            method = ""
            for item in custom_items():
                if item["id"] == cid:
                    for ep in item.get("endpoints") or []:
                        if ep.get("name") == endpoint:
                            method = str(ep.get("method", "")).upper()
            if method in ("POST", "PUT", "PATCH", "DELETE") and not approved:
                self._send_json(403, {
                    "ok": False,
                    "error": "Ye write wala kaam hai bro — pehle approval "
                             "do, phir chalega.",
                    "needs_approval": True, "method": method,
                })
                return
            try:
                result = catalog.call_custom_connector(
                    str(custom_store_path), cid, endpoint,
                    params=params, body=body,
                    approve=lambda description: approved)
            except (ValueError, KeyError) as exc:
                self._error(400, f"Call nahi chali bro: {exc}")
                return
            except Exception as exc:
                self._error(502, f"Custom connector se jawab nahi aaya bro: {exc}")
                return
            if isinstance(result, dict) and result.get("ok") is False:
                self._send_json(200, {
                    "ok": False,
                    "error": str(result.get("message")
                                 or result.get("error")
                                 or "Call fail ho gayi bro."),
                    "result": _scrub_secrets(_json_safe(
                        result.get("result", result.get("data")))),
                })
                return
            if isinstance(result, dict):
                payload = result.get("result", result.get("data",
                                       result.get("text",
                                       result.get("message", result))))
            else:
                payload = result
            self._send_json(200, {
                "ok": True,
                "result": _scrub_secrets(_json_safe(payload)),
                "message": "Ho gaya bro.",
            })

        def _set_full_permission(self, data):
            if "enabled" not in data:
                self._error(400, "enabled true/false bhejo bro.")
                return
            enabled = bool(data.get("enabled"))
            blanc_settings.write_env_values(
                env_path,
                {"BLANC_FULL_PERMISSION": "1" if enabled else "0"})
            with state["lock"]:
                state["overrides"]["BLANC_FULL_PERMISSION"] = (
                    "1" if enabled else "0")
            # Agent ke tools/gate ko turant khabar — bina restart lagega.
            tools_env = getattr(tools, "env", None)
            if isinstance(tools_env, dict):
                tools_env["BLANC_FULL_PERMISSION"] = "1" if enabled else "0"
            gate = getattr(tools, "gate", None)
            setter = getattr(gate, "set_full_permission", None)
            if callable(setter):
                setter(enabled)
            if on_connectors_changed is not None:
                try:
                    _call_flexible(on_connectors_changed)
                except Exception:
                    pass
            self._send_json(200, {
                "ok": True, "enabled": enabled,
                "message": ("Full Permission Mode ON ho gaya bro — sensitive "
                            "kaam bina poochhe hoga, audit log me likha "
                            "jayega. Hard lines phir bhi blocked rahengi."
                            if enabled else
                            "Full Permission Mode band ho gaya bro — ab har "
                            "sensitive kaam pehle approval mangega."),
            })

        def _login(self, data):
            given = str(data.get("pin", "") or "").strip()
            if not pin:
                self._send_json(200, {"ok": True,
                                      "message": "PIN set hi nahi hai bro, seedha andar aao."})
                return
            if given and hmac.compare_digest(given, pin):
                cookie = (f"blanc_pin={pin}; Path=/; HttpOnly; "
                          "SameSite=Lax; Max-Age=2592000")
                self._send_json(200, {"ok": True, "message": "Aa gaye bro!"},
                                {"Set-Cookie": cookie})
            else:
                self._send_json(401, {"ok": False,
                                      "error": "PIN galat hai bro, dobara try karo."})

        def _chat(self, data):
            message = data.get("message", "")
            if not isinstance(message, str):
                message = str(message)
            mode = str(data.get("mode", "normal") or "normal").strip().lower()
            if mode not in MODES:
                mode = "normal"
            if agent_runner is None:
                self._send_json(200, {"reply": _NO_RUNNER_REPLY})
                return
            try:
                reply = _call_runner(agent_runner, message, mode)
            except Exception as exc:
                self._send_json(500, {
                    "reply": f"Blanc ko jawab banane me dikkat aayi bro: {exc}",
                    "error": str(exc),
                })
                return
            self._send_json(200, {"reply": str(reply), "mode": mode})

        def _save_settings(self, data):
            try:
                providers = blanc_settings.save_provider_settings(env_path, data)
            except ValueError as exc:
                self._error(400, str(exc))
                return
            with state["lock"]:
                state["env"].update(blanc_settings.read_env_file(env_path))
            payload = {"ok": True, "providers": providers,
                       "order": [p["id"] for p in providers],
                       "message": "Save ho gaya bro — .env update ho gayi."}
            if on_settings_saved is not None:
                try:
                    _call_flexible(on_settings_saved, providers)
                except Exception as exc:
                    payload["warning"] = (
                        f"Settings save ho gayi, par reload me dikkat aayi bro: {exc}")
            self._send_json(200, payload)

        def _resolve_provider(self, data):
            """Request + saved .env mila kar provider banao (key sirf andar).

            Khaali ya masked key aaye to saved key use hoti hai — browser
            ko poori key kabhi milti hi nahi, isliye wo bhej bhi nahi
            sakta. Unknown id par (None, pid) wapas aata hai.
            """
            fields = {}
            if isinstance(data.get("provider"), dict):
                fields.update(data["provider"])
            for key in ("id", "name", "base_url", "model", "api_key"):
                if key in data:
                    fields[key] = data[key]
            pid = str(fields.get("id", "") or "").strip().lower()
            provider = {"name": "", "base_url": "", "model": "", "api_key": ""}
            if pid:
                saved = blanc_settings.saved_provider(effective_env(), pid)
                if saved is None:
                    return None, pid
                provider.update(saved)
            for key in ("name", "base_url", "model"):
                value = str(fields.get(key, "") or "").strip()
                if value:
                    provider[key] = value
            given_key = str(fields.get("api_key", "") or "").strip()
            if given_key and not given_key.startswith("****") \
                    and given_key != blanc_settings.CLEAR_KEY:
                provider["api_key"] = given_key
            if pid:
                provider["id"] = pid
            return provider, pid

        def _test_settings(self, data):
            provider, pid = self._resolve_provider(data)
            if provider is None:
                self._error(400, f"Unknown provider id: {pid!r} — ye nahi chalega bro.")
                return
            try:
                if settings_tester is not None:
                    result = _call_flexible(settings_tester, provider)
                else:
                    result = blanc_settings.test_connection(provider)
            except Exception as exc:
                result = {"ok": False, "message": f"Test fail ho gaya bro: {exc}"}
            if isinstance(result, bool):
                result = {"ok": result,
                          "message": "Connection chal gaya bro." if result
                          else "Connection fail ho gaya bro."}
            elif isinstance(result, str):
                result = {"ok": True, "message": result}
            elif not isinstance(result, dict):
                result = {"ok": bool(result), "message": str(result)}
            message = str(result.get("message", "") or "")
            if provider.get("api_key"):
                message = message.replace(provider["api_key"], "****")
            self._send_json(200, {"ok": bool(result.get("ok")),
                                  "message": message})

        def _memory_forget(self, data):
            fn = _method(memory, "delete_memory") or _method(tools, "forget_memory")
            if fn is None:
                self._error(503, "Memory setup nahi hai bro.")
                return
            if data.get("id") is None:
                self._error(400, "Kaun si yaad bhulani hai bro — id bhejo.")
                return
            result = fn(data["id"])
            self._send_json(200, {"ok": bool(result) if isinstance(result, bool) else True,
                                  "result": _json_safe(result)})

        def _memory_correct(self, data):
            fn = _method(memory, "correct_memory") or _method(tools, "correct_memory")
            if fn is None:
                self._error(503, "Memory setup nahi hai bro.")
                return
            if data.get("id") is None or not str(data.get("text", "") or "").strip():
                self._error(400, "Id aur sahi baat dono bhejo bro.")
                return
            result = fn(data["id"], str(data["text"]))
            self._send_json(200, {"ok": bool(result) if isinstance(result, bool) else True,
                                  "result": _json_safe(result)})

        def _add_goal(self, data):
            fn = _method(memory, "add_goal") or _method(tools, "add_goal")
            if fn is None:
                self._error(503, "Goals setup nahi hai bro — memory jodo pehle.")
                return
            title = str(data.get("title", "") or "").strip()
            if not title:
                self._error(400, "Goal ka naam to likho bro.")
                return
            result = _call_flexible(fn, title, str(data.get("note", "") or ""))
            self._send_json(200, {"ok": True, "id": _json_safe(result),
                                  "result": _json_safe(result)})

        def _goal_progress(self, data):
            fn = _method(memory, "add_goal_progress") or _method(tools, "add_goal_progress")
            if fn is None:
                self._error(503, "Goals setup nahi hai bro — memory jodo pehle.")
                return
            if data.get("goal_id") is None:
                self._error(400, "Goal id bhejo bro.")
                return
            try:
                count = int(data.get("count") or 0)
            except (TypeError, ValueError):
                count = 0
            result = _call_flexible(fn, data["goal_id"],
                                    str(data.get("note", "") or ""), count)
            self._send_json(200, {"ok": True, "id": _json_safe(result),
                                  "result": _json_safe(result)})

        def _add_reminder(self, data):
            fn = _method(memory, "add_reminder") or _method(tools, "add_reminder")
            if fn is None:
                self._error(503, "Reminders setup nahi hai bro — memory jodo pehle.")
                return
            text = str(data.get("text", "") or "").strip()
            if not text:
                self._error(400, "Reminder me kya likhna hai bro?")
                return
            result = _call_flexible(fn, text, str(data.get("due", "") or ""))
            self._send_json(200, {"ok": True, "id": _json_safe(result),
                                  "result": _json_safe(result)})

        def _schedule(self, data):
            fn = _method(tools, "schedule_task")
            if fn is None:
                self._error(503, "Scheduler setup nahi hai bro.")
                return
            text = str(data.get("text", "") or "").strip()
            if not text:
                self._error(400, "Scheduled kaam to likho bro.")
                return
            result = _call_flexible(fn, text, str(data.get("due", "") or ""),
                                    str(data.get("recurrence", "") or ""),
                                    str(data.get("kind", "reminder") or "reminder"))
            self._send_json(200, {"ok": True, "result": _json_safe(result)})

        def _watch(self, data):
            fn = _method(tools, "add_watch")
            if fn is None:
                self._error(503, "Watch setup nahi hai bro — scheduler jodo pehle.")
                return
            url = str(data.get("url", "") or "").strip()
            if not url:
                self._error(400, "Watch ke liye URL bhejo bro.")
                return
            result = _call_flexible(fn, url, str(data.get("keyword", "") or ""))
            self._send_json(200, {"ok": True, "result": _json_safe(result)})

        def _document(self, data):
            kind = str(data.get("kind", "") or "").strip().lower()
            method_name = {
                "report": "create_report", "pdf": "create_pdf",
                "csv": "create_csv", "slides": "create_slides",
                "dashboard": "create_dashboard",
            }.get(kind)
            if method_name is None:
                self._error(400, "Document kind galat hai bro — report/pdf/csv/slides/dashboard me se chuno.")
                return
            fn = _method(tools, method_name)
            if fn is None:
                self._error(503, "Documents setup nahi hai bro.")
                return
            default_names = {"report": "report.html", "pdf": "document.pdf",
                             "csv": "data.csv", "slides": "slides.html",
                             "dashboard": "dashboard.html"}
            filename = str(data.get("filename", "") or "").strip() or default_names[kind]
            title = str(data.get("title", "") or "").strip() or "Blanc Document"
            content = data.get("content", data.get("text",
                             data.get("markdown", data.get("markdown_text", ""))))
            content = "" if content is None else str(content)
            if kind in ("report", "pdf"):
                result = fn(filename, title, content)
            elif kind == "csv":
                rows = data.get("rows")
                if rows is None:
                    rows = [line.split(",") for line in content.splitlines()
                            if line.strip()]
                result = fn(filename, rows)
            elif kind == "slides":
                slides = data.get("slides")
                if slides is None:
                    slides = [[line, ""] for line in content.splitlines()
                              if line.strip()]
                result = fn(filename, title, slides)
            else:  # dashboard
                cards = data.get("cards")
                if cards is None:
                    cards = [[line, ""] for line in content.splitlines()
                             if line.strip()]
                result = fn(filename, title, cards)
            self._send_json(200, {"ok": True, "kind": kind,
                                  "result": _json_safe(result)})

        def _backup(self, data, method_name):
            fn = _method(tools, method_name)
            if fn is None:
                self._error(503, "Backup setup nahi hai bro.")
                return
            filename = str(data.get("filename", "") or "").strip() or "blanc-backup.json"
            result = _call_flexible(fn, filename)
            self._send_json(200, {"ok": True, "result": _json_safe(result)})

    server = ThreadingHTTPServer((host, port), BlancWebHandler)
    server.daemon_threads = True
    server.approval_broker = broker
    server.env_path = env_path
    server.custom_store_path = custom_store_path
    server.audit_path = audit_path
    return server


def serve(host="127.0.0.1", port=8765, **kwargs):
    """Blanc web app chalao aur browser me kholne ka URL batao.

    Ctrl+C dabane par saaf band ho jata hai. LAN/VPS host doge to .env
    me BLANC_WEB_PIN hona hi chahiye, warna start nahi hoga.
    """
    server = make_server(host=host, port=port, **kwargs)
    actual_port = server.server_address[1]
    shown_host = "127.0.0.1" if str(host) in ("0.0.0.0", "::", "") else host
    print(f"Blanc tayyar hai bro! Browser me ye kholo: http://{shown_host}:{actual_port}/")
    if str(host) not in LOCAL_HOSTS:
        print("Dhyaan do: ye is computer ke bahar se bhi khulega, PIN laga hai.")
    print("Band karne ke liye Ctrl+C dabao.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBlanc band ho raha hai. Phir milenge, Lavish!")
    finally:
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Blanc web app (local, Hinglish UI)")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Host (default sirf is computer par: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port (default 8765)")
    args = parser.parse_args()
    serve(host=args.host, port=args.port)
