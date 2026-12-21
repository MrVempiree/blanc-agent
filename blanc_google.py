"""Blanc Google OAuth - Calendar likhna, Drive/Docs padhna, asal Google API se.

Stdlib only. Client ID/secret sirf env dict se aate hain (parent .env se
padh ke deta hai), kabhi hardcode nahi. Login ke baad token google_token.json
file me save hota hai - ye file secret hai, git me kabhi mat dalna
(.gitignore me honi chahiye). Calendar me event banana approval gate se
guzarta hai. User-facing strings Roman Hinglish me hain, koi method raise
nahi karta.

Transport pattern blanc_connectors jaisa hai:
    transport(url, method, headers, data) -> dict ya str
data dict ho to Content-Type dekh ke form ya JSON bhejta hai; jawab JSON
ho to dict, warna raw text (Drive export ke liye).
"""

import json
import time
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
CALENDAR_API = "https://www.googleapis.com/calendar/v3"
DRIVE_API = "https://www.googleapis.com/drive/v3"
DOCS_API = "https://docs.googleapis.com/v1"

# Calendar events padhna+likhna, Drive sirf padhna, Docs sirf padhna.
DEFAULT_SCOPES = (
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/documents.readonly",
)

# Token file ka naam - parent ko .gitignore me dalna hai.
DEFAULT_TOKEN_FILENAME = "google_token.json"


def _env_value(env, key):
    value = (env or {}).get(key, "")
    return value.strip() if isinstance(value, str) else value


def _approved(gate, description):
    """Gate na ho to approval nahi mana jayega - sensitive kaam rukega."""
    if gate is None:
        return False
    try:
        return bool(gate.request(description))
    except Exception:
        return False


def google_setup_message(env):
    """Client ID/secret na ho to Hinglish setup steps, warna khaali string."""
    if _env_value(env, "GOOGLE_CLIENT_ID") and _env_value(env, "GOOGLE_CLIENT_SECRET"):
        return ""
    return (
        "Google setup nahi hai, Lavish. Calendar me likhne aur Drive/Docs padhne ke liye "
        "OAuth chahiye. Steps:\n"
        "  1. console.cloud.google.com par project banao (ya purana chuno).\n"
        "  2. 'APIs & Services' me Google Calendar API, Google Drive API aur "
        "Google Docs API enable karo.\n"
        "  3. OAuth consent screen banao (External, apna email test user me dalo).\n"
        "  4. Credentials > Create credentials > OAuth client ID > application type "
        "'Desktop app' chuno. Localhost redirect apne aap chal jayega.\n"
        "  5. .env file me ye do cheezein dalo:\n"
        "       GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com\n"
        "       GOOGLE_CLIENT_SECRET=xxxx\n"
        "  6. Phir google_login chalao - browser me login hoga aur token "
        f"{DEFAULT_TOKEN_FILENAME} me save ho jayega (ye file secret hai, share mat karna)."
    )


def _login_needed_message():
    return (
        "Google login nahi hua hai, Lavish (token nahi mila ya expire ho gaya). "
        "google_login chalao, browser me apne Google account se allow karo, "
        f"phir token {DEFAULT_TOKEN_FILENAME} me save ho jayega."
    )


def _default_transport(url, method, headers, data):
    """Asal HTTP transport. Form ya JSON body, jawab dict ya raw text."""
    body = None
    final_headers = dict(headers or {})
    if data is not None:
        if "application/x-www-form-urlencoded" in final_headers.get("Content-Type", ""):
            body = urllib.parse.urlencode(data).encode("utf-8")
        else:
            body = json.dumps(data).encode("utf-8")
            final_headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=body, headers=final_headers, method=method)
    with urllib.request.urlopen(request, timeout=20) as response:
        raw = response.read().decode("utf-8", errors="replace")
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        return raw  # Drive export jaisa plain text jawab


# ---------------------------------------------------------------- OAuth
def build_auth_url(client_id, redirect_uri, scopes=DEFAULT_SCOPES):
    """Browser me khulne wala Google login URL (offline access + consent)."""
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",  # refresh token milega, baar-baar login nahi
        "prompt": "consent",  # har login par refresh token pakka mile
    }
    return AUTH_URL + "?" + urllib.parse.urlencode(params)


def _token_request(form, env, transport):
    setup = google_setup_message(env)
    if setup:
        return {"error": setup, "setup_needed": True}
    form = dict(form)
    form["client_id"] = _env_value(env, "GOOGLE_CLIENT_ID")
    form["client_secret"] = _env_value(env, "GOOGLE_CLIENT_SECRET")
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": "BlancAgent",
    }
    try:
        data = (transport or _default_transport)(TOKEN_URL, "POST", headers, form)
    except Exception as exc:
        return {"error": f"Google token server se baat nahi ho payi, Lavish. (error: {exc})"}
    if not isinstance(data, dict):
        return {"error": f"Google se ajeeb jawab aaya, Lavish: {data}"}
    return data


def exchange_code(code, env, transport=None, redirect_uri=None):
    """Login ke baad mile code ko access + refresh token me badlo.

    Wapas Google ka jawab dict; galti ho to {"error": ...} dict.
    redirect_uri wahi hona chahiye jo auth URL me gaya tha.
    """
    code = (code or "").strip()
    if not code:
        return {"error": "Login code khaali hai, Lavish - google_login dobara chalao."}
    return _token_request(
        {
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri
            or _env_value(env, "GOOGLE_REDIRECT_URI")
            or "http://127.0.0.1/",
        },
        env,
        transport,
    )


def refresh_access_token(refresh_token, env, transport=None):
    """Refresh token se naya access token lao. Wapas dict, galti par {"error": ...}."""
    refresh_token = (refresh_token or "").strip()
    if not refresh_token:
        return {"error": _login_needed_message()}
    return _token_request(
        {"refresh_token": refresh_token, "grant_type": "refresh_token"},
        env,
        transport,
    )


class TokenStore:
    """google_token.json me token save/load. Expire ho to khud refresh."""

    def __init__(self, path):
        self.path = Path(path)

    def save(self, token, now=None):
        """Token dict save karo. Refresh jawab me refresh_token na ho to purana rakho."""
        token = dict(token or {})
        existing = self.load() or {}
        if not token.get("refresh_token") and existing.get("refresh_token"):
            token["refresh_token"] = existing["refresh_token"]
        if token.get("expires_in") is not None and not token.get("expiry"):
            base = time.time() if now is None else now
            try:
                token["expiry"] = base + float(token["expires_in"])
            except (TypeError, ValueError):
                pass
        keep = {
            key: token[key]
            for key in ("access_token", "refresh_token", "expiry", "token_type", "scope")
            if token.get(key) is not None
        }
        if self.path.parent and str(self.path.parent) not in ("", "."):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(keep, indent=2), encoding="utf-8")
        return keep

    def load(self):
        """Save kiya token dict, ya file na ho/kharab ho to None."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return None
        return data if isinstance(data, dict) else None

    def get_valid_access_token(self, env, transport=None, now=None):
        """Chalta hua access token do; expire ho to refresh karke re-save karo.

        Token hi na ho ya refresh fail ho to None.
        """
        token = self.load()
        if not token:
            return None
        moment = time.time() if now is None else now
        access = token.get("access_token")
        expiry = token.get("expiry")
        # 60 second ka margin - beech request me expire na ho jaye.
        if access and isinstance(expiry, (int, float)) and expiry - 60 > moment:
            return access
        refresh = token.get("refresh_token")
        if not refresh:
            return access or None
        fresh = refresh_access_token(refresh, env, transport=transport)
        if not fresh.get("access_token"):
            return None
        saved = self.save(fresh, now=moment)
        return saved.get("access_token")


def extract_code_from_input(text):
    """User ke paste kiye text se login code nikalo.

    Sirf code, ya pura redirect URL (http://127.0.0.1:port/?code=...) dono
    chalenge. Error wala URL ya khaali text ho to None.
    """
    text = (text or "").strip()
    if not text:
        return None
    if "code=" in text:
        query = urllib.parse.urlparse(text).query or text.split("?", 1)[-1]
        values = urllib.parse.parse_qs(query).get("code")
        return values[0] if values else None
    if " " in text or "error=" in text:
        return None
    return text


def parse_callback_path(path):
    """Localhost redirect ke path se (code, error) nikalo."""
    query = urllib.parse.parse_qs(urllib.parse.urlparse(path or "").query)
    code = (query.get("code") or [None])[0]
    error = (query.get("error") or [None])[0]
    return code, error


class _CallbackHandler(BaseHTTPRequestHandler):
    """Google redirect pakadne wala chhota handler. Code server par rakhta hai."""

    def do_GET(self):
        code, error = parse_callback_path(self.path)
        self.server.blanc_code = code
        self.server.blanc_error = error
        if code:
            body = "<h2>Login ho gaya, Lavish!</h2><p>Browser band karke Blanc par wapas jao.</p>"
        else:
            body = "<h2>Login pura nahi hua.</h2><p>Blanc par wapas ja ke dobara try karo.</p>"
        payload = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass  # terminal saaf rakho


def run_oauth_flow(env, token_path, open_browser=True, input_fn=input,
                   transport=None, print_fn=print, timeout=180):
    """Browser login karwa ke token save karo. Wapas Hinglish result string.

    Localhost par chhota server khulta hai jo Google ka redirect pakadta
    hai. Browser na khule ya samay par jawab na aaye to code haath se
    paste karne ko kehta hai.
    """
    setup = google_setup_message(env)
    if setup:
        return setup
    server = None
    code = None
    try:
        try:
            server = HTTPServer(("127.0.0.1", 0), _CallbackHandler)
        except Exception:
            server = None
        if server is not None:
            redirect_uri = f"http://127.0.0.1:{server.server_address[1]}/"
        else:
            redirect_uri = _env_value(env, "GOOGLE_REDIRECT_URI") or "http://127.0.0.1/"
        auth_url = build_auth_url(_env_value(env, "GOOGLE_CLIENT_ID"), redirect_uri)
        print_fn(
            "Google login shuru kar raha hu, Lavish.\n"
            "Browser me apna Google account chuno aur Allow karo.\n"
            f"Agar browser na khule to ye link haath se kholo:\n{auth_url}"
        )
        if open_browser and server is not None:
            try:
                opened = webbrowser.open(auth_url)
            except Exception:
                opened = False
            if opened:
                server.timeout = timeout
                server.blanc_code = None
                server.blanc_error = None
                server.handle_request()  # ek redirect ka intezaar
                code = getattr(server, "blanc_code", None)
                if getattr(server, "blanc_error", None):
                    return (
                        "Google login mana ho gaya, Lavish "
                        f"({server.blanc_error}). google_login dobara chala ke Allow karo."
                    )
        if not code:
            print_fn(
                "Code haath se do: login ke baad browser ke address bar me jo URL aaya "
                "(usme ?code=... hoga) wo pura paste karo, ya sirf code paste karo."
            )
            try:
                pasted = input_fn("Code ya pura URL paste karo: ")
            except EOFError:
                pasted = ""
            code = extract_code_from_input(pasted)
        if not code:
            return "Login code nahi mila, Lavish - google_login dobara chalao."
        token = exchange_code(code, env, transport=transport, redirect_uri=redirect_uri)
        if not token.get("access_token"):
            detail = token.get("error_description") or token.get("error") or token
            return f"Google login pura nahi hua, Lavish. (error: {detail})"
        TokenStore(token_path).save(token)
        return (
            f"Google login ho gaya, Lavish! Token {Path(token_path).name} me save hai. "
            "Ab calendar me event banana aur Drive/Docs padhna chalega. "
            "Ye token file secret hai - kisi ko mat dena."
        )
    finally:
        if server is not None:
            try:
                server.server_close()
            except Exception:
                pass


# ---------------------------------------------------------------- API base
class _GoogleAPI:
    """TokenStore se access token le ke Google API bulane ka saajha hissa."""

    def __init__(self, env, token_store, transport=None):
        self.env = env or {}
        # Path string mile to TokenStore bana lo - parent ke liye asaan.
        self.token_store = (
            token_store if isinstance(token_store, TokenStore) else TokenStore(token_store)
        )
        self.transport = transport or _default_transport

    def _ready_message(self):
        """Setup/login ki kami ho to Hinglish message, warna khaali string."""
        setup = google_setup_message(self.env)
        if setup:
            return setup
        if not self.token_store.load():
            return _login_needed_message()
        return ""

    def _access_token(self):
        """(token, error_message) - dono me se ek hamesha khaali hoga."""
        problem = self._ready_message()
        if problem:
            return None, problem
        token = self.token_store.get_valid_access_token(self.env, transport=self.transport)
        if not token:
            return None, _login_needed_message()
        return token, ""

    def _call(self, method, url, token, data=None):
        headers = {"Authorization": f"Bearer {token}", "User-Agent": "BlancAgent"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        return self.transport(url, method, headers, data)


# ---------------------------------------------------------------- Calendar API
class GoogleCalendarAPI(_GoogleAPI):
    """Asal Google Calendar API - events padhna, approval ke baad event banana."""

    def __init__(self, env, gate, token_store, transport=None):
        super().__init__(env, token_store, transport=transport)
        self.gate = gate

    def status(self):
        problem = self._ready_message()
        if problem:
            return problem
        return "Google Calendar taiyaar hai - events padh sakte hain, event banana approval ke baad hoga."

    def list_upcoming(self, limit=10, now=None):
        token, problem = self._access_token()
        if problem:
            return problem
        try:
            limit = max(1, int(limit))
        except Exception:
            limit = 10
        moment = now or datetime.now(timezone.utc)
        if moment.tzinfo is None:
            moment = moment.astimezone()
        params = urllib.parse.urlencode({
            "timeMin": moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "maxResults": limit,
            "singleEvents": "true",  # repeat wale events Google khud expand karega
            "orderBy": "startTime",
        })
        url = f"{CALENDAR_API}/calendars/primary/events?{params}"
        try:
            data = self._call("GET", url, token)
        except Exception as exc:
            return f"Calendar events la nahi paya, Lavish. Login/token check karo. (error: {exc})"
        items = data.get("items") if isinstance(data, dict) else None
        if not items:
            return "Aane wala koi event nahi hai, Lavish."
        lines = [f"Aane wale calendar events (pehle {len(items)}):"]
        for item in items:
            if not isinstance(item, dict):
                continue
            start = item.get("start") or {}
            when = start.get("dateTime") or start.get("date") or "?"
            line = f"- {when}  {item.get('summary') or '(bina naam)'}"
            if item.get("location"):
                line += f"  @ {item['location']}"
            lines.append(line)
            if item.get("description"):
                lines.append(f"    {item['description']}")
        return "\n".join(lines)

    def create_event(self, title, start_iso, end_iso, description=""):
        """Event banao - approval gate ke bina API ko haath bhi nahi lagega.

        start_iso/end_iso ISO format me: '2026-12-20T14:00:00+05:30' ya
        all-day ke liye sirf '2026-12-20'.
        """
        problem = self._ready_message()
        if problem:
            return problem
        title = (title or "").strip()
        start_iso = (start_iso or "").strip()
        end_iso = (end_iso or "").strip()
        if not title or not start_iso or not end_iso:
            return "Event ka naam, start aur end time teeno chahiye, Lavish."
        if not _approved(
            self.gate,
            f"Google Calendar me event banana hai: {title} | {start_iso} se {end_iso}",
        ):
            return "Event nahi banaya gaya, Lavish - approval nahi mila."
        token, problem = self._access_token()
        if problem:
            return problem

        def when(value):
            return {"date": value} if len(value) == 10 else {"dateTime": value}

        payload = {
            "summary": title,
            "start": when(start_iso),
            "end": when(end_iso),
        }
        if description:
            payload["description"] = description
        try:
            data = self._call(
                "POST", f"{CALENDAR_API}/calendars/primary/events", token, payload
            )
        except Exception as exc:
            return f"Event ban nahi paya, Lavish. Time format aur login check karo. (error: {exc})"
        if isinstance(data, dict) and data.get("id"):
            link = data.get("htmlLink") or ""
            return f"Event ban gaya, Lavish: {title} ({start_iso})" + (f"\n{link}" if link else "")
        return f"Google Calendar se ajeeb jawab aaya, Lavish: {data}"


# ---------------------------------------------------------------- Drive / Docs API
class GoogleDriveAPI(_GoogleAPI):
    """Asal Google Drive API (sirf padhna) - files list, doc ka text export."""

    def status(self):
        problem = self._ready_message()
        if problem:
            return problem
        return "Google Drive taiyaar hai (sirf padh sakte hain)."

    def list_files(self, limit=10):
        token, problem = self._access_token()
        if problem:
            return problem
        try:
            limit = max(1, int(limit))
        except Exception:
            limit = 10
        params = urllib.parse.urlencode({
            "pageSize": limit,
            "fields": "files(id,name,mimeType,modifiedTime)",
            "orderBy": "modifiedTime desc",
        })
        try:
            data = self._call("GET", f"{DRIVE_API}/files?{params}", token)
        except Exception as exc:
            return f"Drive files la nahi paya, Lavish. Login/token check karo. (error: {exc})"
        files = data.get("files") if isinstance(data, dict) else None
        if not files:
            return "Drive me koi file nahi mili, Lavish."
        lines = [f"Drive ki {len(files)} files (haale me badli hui pehle):"]
        for item in files:
            if isinstance(item, dict):
                lines.append(
                    f"- {item.get('name', '?')}  [{item.get('id', '?')}]  {item.get('mimeType', '')}"
                )
        return "\n".join(lines)

    def export_text(self, file_id):
        """Google Doc/Sheet file ka plain text nikalo (Drive export)."""
        token, problem = self._access_token()
        if problem:
            return problem
        file_id = (file_id or "").strip()
        if not file_id:
            return "File ki ID do, Lavish - Drive list me har file ke saath ID milti hai."
        url = (
            f"{DRIVE_API}/files/{urllib.parse.quote(file_id, safe='')}"
            "/export?mimeType=text%2Fplain"
        )
        try:
            data = self._call("GET", url, token)
        except Exception as exc:
            return f"File ka text la nahi paya, Lavish. ID check karo. (error: {exc})"
        if isinstance(data, str) and data.strip():
            return data.strip()
        return "File se text nahi mila, Lavish - ye Google Doc/Sheet hai na? Normal file export nahi hoti."


class GoogleDocsAPI(_GoogleAPI):
    """Asal Google Docs API (sirf padhna) - doc ka text."""

    def status(self):
        problem = self._ready_message()
        if problem:
            return problem
        return "Google Docs taiyaar hai (sirf padh sakte hain)."

    def read_doc(self, doc_id):
        token, problem = self._access_token()
        if problem:
            return problem
        doc_id = (doc_id or "").strip()
        if not doc_id:
            return "Doc ki ID do, Lavish - Drive list me har file ke saath ID milti hai."
        url = f"{DOCS_API}/documents/{urllib.parse.quote(doc_id, safe='')}"
        try:
            data = self._call("GET", url, token)
        except Exception as exc:
            return f"Doc padh nahi paya, Lavish. ID aur login check karo. (error: {exc})"
        if not isinstance(data, dict):
            return f"Docs API se ajeeb jawab aaya, Lavish: {data}"
        parts = []
        body = data.get("body") or {}
        for element in body.get("content") or []:
            paragraph = (element or {}).get("paragraph") or {}
            for piece in paragraph.get("elements") or []:
                text_run = (piece or {}).get("textRun") or {}
                if text_run.get("content"):
                    parts.append(text_run["content"])
        text = "".join(parts).strip()
        title = data.get("title") or "(bina title)"
        return f"Title: {title}\n\n{text or '(doc khaali hai)'}"
