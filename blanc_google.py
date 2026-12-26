"""Blanc Google OAuth - write Calendar, read Drive/Docs, via the real Google API.

Standard library only. The client ID/secret come only from the env dict
(the parent reads them from .env); never hardcode them. After login, the
token is saved to google_token.json - that file is secret and must never
be committed to git (it should be in .gitignore). Creating a Calendar
event goes through the approval gate. User-facing strings are in
English, and no method raises.

The transport pattern matches blanc_connectors:
    transport(url, method, headers, data) -> dict or str
if data is a dict, form or JSON is sent based on Content-Type; the
response is a dict if JSON, otherwise raw text (for Drive export).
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

# Read+write Calendar events; read-only Drive; read-only Docs.
DEFAULT_SCOPES = (
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/documents.readonly",
)

# Token file name - the parent must add it to .gitignore.
DEFAULT_TOKEN_FILENAME = "google_token.json"


def _env_value(env, key):
    value = (env or {}).get(key, "")
    return value.strip() if isinstance(value, str) else value


def _approved(gate, description):
    """Without a gate, approval is not assumed - sensitive actions stop."""
    if gate is None:
        return False
    try:
        return bool(gate.request(description))
    except Exception:
        return False


def google_setup_message(env):
    """Setup steps if the client ID/secret are missing, otherwise an empty string."""
    if _env_value(env, "GOOGLE_CLIENT_ID") and _env_value(env, "GOOGLE_CLIENT_SECRET"):
        return ""
    return (
        "Google is not set up yet. Writing to Calendar and reading Drive/Docs "
        "requires OAuth. Steps:\n"
        "  1. Create a project at console.cloud.google.com (or select an existing one).\n"
        "  2. In 'APIs & Services', enable the Google Calendar API, Google Drive API, and "
        "Google Docs API.\n"
        "  3. Create the OAuth consent screen (External; add your email as a test user).\n"
        "  4. Credentials > Create credentials > OAuth client ID > application type "
        "choose 'Desktop app'. The localhost redirect works automatically.\n"
        "  5. Add these two lines to the .env file:\n"
        "       GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com\n"
        "       GOOGLE_CLIENT_SECRET=xxxx\n"
        "  6. Then run google_login - you will log in in the browser and the token "
        f"will be saved to {DEFAULT_TOKEN_FILENAME} (this file is secret; do not share it)."
    )


def _login_needed_message():
    return (
        "You are not logged in to Google (token missing or expired). "
        "Run google_login and allow access with your Google account in the browser; "
        f"the token will then be saved to {DEFAULT_TOKEN_FILENAME}."
    )


def _default_transport(url, method, headers, data):
    """Real HTTP transport. Form or JSON body; response dict or raw text."""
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
        return raw  # plain-text response, e.g. a Drive export


# ---------------------------------------------------------------- OAuth
def build_auth_url(client_id, redirect_uri, scopes=DEFAULT_SCOPES):
    """Google login URL to open in the browser (offline access + consent)."""
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",  # a refresh token is issued, so no repeated login
        "prompt": "consent",  # ensures a refresh token on every login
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
        return {"error": f"Could not reach the Google token server. (error: {exc})"}
    if not isinstance(data, dict):
        return {"error": f"Unexpected response from Google: {data}"}
    return data


def exchange_code(code, env, transport=None, redirect_uri=None):
    """Exchange the code received after login for access + refresh tokens.

    Returns Google's response dict, or an {"error": ...} dict on failure.
    redirect_uri must match the one used in the auth URL.
    """
    code = (code or "").strip()
    if not code:
        return {"error": "The login code is empty - run google_login again."}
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
    """Get a new access token from the refresh token. Returns a dict, or {"error": ...} on failure."""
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
        """Save the token dict. Keep the old refresh_token if the refresh response lacks one."""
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
        """The saved token dict, or None if the file is missing or corrupt."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return None
        return data if isinstance(data, dict) else None

    def get_valid_access_token(self, env, transport=None, now=None):
        """Return a working access token; if expired, refresh and re-save it.

        None if there is no token or the refresh fails.
        """
        token = self.load()
        if not token:
            return None
        moment = time.time() if now is None else now
        access = token.get("access_token")
        expiry = token.get("expiry")
        # 60-second margin so it does not expire mid-request.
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
    """Extract the login code from text pasted by the user.

    Either the code alone or the full redirect URL
    (http://127.0.0.1:port/?code=...) works. Returns None for an error
    URL or empty text.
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
    """Extract (code, error) from a localhost redirect path."""
    query = urllib.parse.parse_qs(urllib.parse.urlparse(path or "").query)
    code = (query.get("code") or [None])[0]
    error = (query.get("error") or [None])[0]
    return code, error


class _CallbackHandler(BaseHTTPRequestHandler):
    """Small handler that captures the Google redirect. Stores the code on the server."""

    def do_GET(self):
        code, error = parse_callback_path(self.path)
        self.server.blanc_code = code
        self.server.blanc_error = error
        if code:
            body = "<h2>Login successful!</h2><p>Close the browser and return to Blanc.</p>"
        else:
            body = "<h2>Login did not complete.</h2><p>Return to Blanc and try again.</p>"
        payload = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass  # keep the terminal clean


def run_oauth_flow(env, token_path, open_browser=True, input_fn=input,
                   transport=None, print_fn=print, timeout=180):
    """Run the browser login and save the token. Returns a result string.

    A small localhost server captures Google's redirect. If the browser
    does not open or no response arrives in time, it asks for the code
    to be pasted manually.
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
            "Starting Google login.\n"
            "Choose your Google account in the browser and click Allow.\n"
            f"If the browser does not open, open this link manually:\n{auth_url}"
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
                server.handle_request()  # wait for one redirect
                code = getattr(server, "blanc_code", None)
                if getattr(server, "blanc_error", None):
                    return (
                        "Google login was denied "
                        f"({server.blanc_error}). Run google_login again and click Allow."
                    )
        if not code:
            print_fn(
                "Enter the code manually: paste the full URL shown in the browser "
                "address bar after login (it contains ?code=...), or paste only the code."
            )
            try:
                pasted = input_fn("Paste the code or the full URL: ")
            except EOFError:
                pasted = ""
            code = extract_code_from_input(pasted)
        if not code:
            return "No login code received - run google_login again."
        token = exchange_code(code, env, transport=transport, redirect_uri=redirect_uri)
        if not token.get("access_token"):
            detail = token.get("error_description") or token.get("error") or token
            return f"Google login did not complete. (error: {detail})"
        TokenStore(token_path).save(token)
        return (
            f"Google login successful! The token is saved in {Path(token_path).name}. "
            "Creating calendar events and reading Drive/Docs will now work. "
            "This token file is secret - do not share it with anyone."
        )
    finally:
        if server is not None:
            try:
                server.server_close()
            except Exception:
                pass


# ---------------------------------------------------------------- API base
class _GoogleAPI:
    """Shared part for calling Google APIs with a TokenStore access token."""

    def __init__(self, env, token_store, transport=None):
        self.env = env or {}
        # If a path string is given, build a TokenStore - convenient for the parent.
        self.token_store = (
            token_store if isinstance(token_store, TokenStore) else TokenStore(token_store)
        )
        self.transport = transport or _default_transport

    def _ready_message(self):
        """Message if setup/login is incomplete, otherwise an empty string."""
        setup = google_setup_message(self.env)
        if setup:
            return setup
        if not self.token_store.load():
            return _login_needed_message()
        return ""

    def _access_token(self):
        """(token, error_message) - exactly one of the two is always empty."""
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
    """Real Google Calendar API - read events, create events after approval."""

    def __init__(self, env, gate, token_store, transport=None):
        super().__init__(env, token_store, transport=transport)
        self.gate = gate

    def status(self):
        problem = self._ready_message()
        if problem:
            return problem
        return "Google Calendar is ready - events can be read; creating an event requires approval."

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
            "singleEvents": "true",  # Google expands recurring events itself
            "orderBy": "startTime",
        })
        url = f"{CALENDAR_API}/calendars/primary/events?{params}"
        try:
            data = self._call("GET", url, token)
        except Exception as exc:
            return f"Could not fetch calendar events. Check your login/token. (error: {exc})"
        items = data.get("items") if isinstance(data, dict) else None
        if not items:
            return "There are no upcoming events."
        lines = [f"Upcoming calendar events (first {len(items)}):"]
        for item in items:
            if not isinstance(item, dict):
                continue
            start = item.get("start") or {}
            when = start.get("dateTime") or start.get("date") or "?"
            line = f"- {when}  {item.get('summary') or '(no title)'}"
            if item.get("location"):
                line += f"  @ {item['location']}"
            lines.append(line)
            if item.get("description"):
                lines.append(f"    {item['description']}")
        return "\n".join(lines)

    def create_event(self, title, start_iso, end_iso, description=""):
        """Create an event - the API is not touched without the approval gate.

        start_iso/end_iso in ISO format: '2026-12-20T14:00:00+05:30', or
        just '2026-12-20' for an all-day event.
        """
        problem = self._ready_message()
        if problem:
            return problem
        title = (title or "").strip()
        start_iso = (start_iso or "").strip()
        end_iso = (end_iso or "").strip()
        if not title or not start_iso or not end_iso:
            return "The event title, start time, and end time are all required."
        if not _approved(
            self.gate,
            f"Create a Google Calendar event: {title} | {start_iso} to {end_iso}",
        ):
            return "The event was not created - approval was not granted."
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
            return f"Could not create the event. Check the time format and your login. (error: {exc})"
        if isinstance(data, dict) and data.get("id"):
            link = data.get("htmlLink") or ""
            return f"Event created: {title} ({start_iso})" + (f"\n{link}" if link else "")
        return f"Unexpected response from Google Calendar: {data}"


# ---------------------------------------------------------------- Drive / Docs API
class GoogleDriveAPI(_GoogleAPI):
    """Real Google Drive API (read-only) - list files, export doc text."""

    def status(self):
        problem = self._ready_message()
        if problem:
            return problem
        return "Google Drive is ready (read-only)."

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
            return f"Could not fetch Drive files. Check your login/token. (error: {exc})"
        files = data.get("files") if isinstance(data, dict) else None
        if not files:
            return "No files found in Drive."
        lines = [f"{len(files)} Drive files (recently modified first):"]
        for item in files:
            if isinstance(item, dict):
                lines.append(
                    f"- {item.get('name', '?')}  [{item.get('id', '?')}]  {item.get('mimeType', '')}"
                )
        return "\n".join(lines)

    def export_text(self, file_id):
        """Extract plain text from a Google Doc/Sheet file (Drive export)."""
        token, problem = self._access_token()
        if problem:
            return problem
        file_id = (file_id or "").strip()
        if not file_id:
            return "Provide the file ID - the Drive list shows an ID next to each file."
        url = (
            f"{DRIVE_API}/files/{urllib.parse.quote(file_id, safe='')}"
            "/export?mimeType=text%2Fplain"
        )
        try:
            data = self._call("GET", url, token)
        except Exception as exc:
            return f"Could not fetch the file text. Check the ID. (error: {exc})"
        if isinstance(data, str) and data.strip():
            return data.strip()
        return "No text could be extracted from the file - is it a Google Doc/Sheet? Regular files cannot be exported this way."


class GoogleDocsAPI(_GoogleAPI):
    """Real Google Docs API (read-only) - document text."""

    def status(self):
        problem = self._ready_message()
        if problem:
            return problem
        return "Google Docs is ready (read-only)."

    def read_doc(self, doc_id):
        token, problem = self._access_token()
        if problem:
            return problem
        doc_id = (doc_id or "").strip()
        if not doc_id:
            return "Provide the document ID - the Drive list shows an ID next to each file."
        url = f"{DOCS_API}/documents/{urllib.parse.quote(doc_id, safe='')}"
        try:
            data = self._call("GET", url, token)
        except Exception as exc:
            return f"Could not read the document. Check the ID and your login. (error: {exc})"
        if not isinstance(data, dict):
            return f"Unexpected response from the Docs API: {data}"
        parts = []
        body = data.get("body") or {}
        for element in body.get("content") or []:
            paragraph = (element or {}).get("paragraph") or {}
            for piece in paragraph.get("elements") or []:
                text_run = (piece or {}).get("textRun") or {}
                if text_run.get("content"):
                    parts.append(text_run["content"])
        text = "".join(parts).strip()
        title = data.get("title") or "(no title)"
        return f"Title: {title}\n\n{text or '(the document is empty)'}"
