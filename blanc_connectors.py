"""Blanc connectors - Gmail, GitHub, Calendar, Drive, Docs, X.

Standard library only. All keys come only from the env dict (the parent
reads them from .env); never hardcode them. Sending/publishing actions
go through the approval gate. User-facing strings are in English, and
no method raises.
"""

import base64
import email
import hashlib
import hmac
import imaplib
import json
import smtplib
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except Exception:  # very old Python - TZID events will be treated as local time
    ZoneInfo = None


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


def _urllib_json_transport(url, method, headers, data):
    """Default transport: send a JSON request and return the JSON dict."""
    body = None
    final_headers = dict(headers or {})
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        final_headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=body, headers=final_headers, method=method)
    with urllib.request.urlopen(request, timeout=20) as response:
        raw = response.read().decode("utf-8", errors="replace")
    return json.loads(raw) if raw.strip() else {}


# ---------------------------------------------------------------- Gmail
class GmailConnector:
    """Read Gmail via IMAP, send via SMTP (App Password required)."""

    def __init__(self, env, gate, imap_factory=None, smtp_factory=None):
        self.env = env or {}
        self.gate = gate
        self.imap_factory = imap_factory
        self.smtp_factory = smtp_factory

    def _credentials(self):
        return _env_value(self.env, "GMAIL_ADDRESS"), _env_value(self.env, "GMAIL_APP_PASSWORD")

    def _setup_message(self):
        return (
            "Gmail is not set up yet. The .env file needs these two entries:\n"
            "  GMAIL_ADDRESS=your@gmail.com\n"
            "  GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx\n"
            "An App Password is not your normal password - enable 2-Step Verification "
            "on your Google Account and create one under App Passwords. Full step-by-step instructions are in CONNECTORS.md."
        )

    def status(self):
        address, password = self._credentials()
        if address and password:
            return f"Gmail is ready: {address} (reading via IMAP, sending via SMTP after approval)."
        return self._setup_message()

    def search_mail(self, query, limit=5):
        address, password = self._credentials()
        if not address or not password:
            return self._setup_message()
        try:
            limit = max(1, int(limit))
        except Exception:
            limit = 5
        mail = None
        try:
            factory = self.imap_factory or (lambda: imaplib.IMAP4_SSL("imap.gmail.com"))
            mail = factory()
            mail.login(address, password)
            mail.select("INBOX")
            query = (query or "").strip()
            if query:
                safe = query.replace("\\", "\\\\").replace('"', '\\"')
                criteria = f'(TEXT "{safe}")'
            else:
                criteria = "ALL"
            _typ, data = mail.search(None, criteria)
            ids = data[0].split() if data and data[0] else []
            ids = ids[-limit:][::-1]  # newest first
            if not ids:
                return f"No mail found for '{query}'."
            lines = [f"{len(ids)} newest mail(s) for '{query}':" if query else f"{len(ids)} newest mail(s):"]
            for msg_id in ids:
                _typ, fetched = mail.fetch(
                    msg_id, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])"
                )
                header_bytes = b""
                for part in fetched or []:
                    if isinstance(part, tuple) and len(part) > 1:
                        header_bytes = part[1]
                        break
                message = email.message_from_bytes(header_bytes)
                lines.append(
                    f"\nFrom: {message.get('From', '(unknown)')}\n"
                    f"Subject: {message.get('Subject', '(no subject)')}\n"
                    f"Date: {message.get('Date', '(unknown)')}"
                )
            return "\n".join(lines)
        except Exception as exc:
            return (
                f"Could not read mail from Gmail. Check the App Password and your internet connection. "
                f"(error: {exc})"
            )
        finally:
            if mail is not None:
                try:
                    mail.logout()
                except Exception:
                    pass

    def send_mail(self, to, subject, body):
        address, password = self._credentials()
        if not address or not password:
            return self._setup_message()
        to = (to or "").strip()
        if not to or "@" not in to:
            return "Please provide a valid email address - it is not clear who to send to."
        if not _approved(self.gate, f"Send mail via Gmail: {to} | Subject: {subject}"):
            return "The mail was not sent - approval was not granted."
        message = EmailMessage()
        message["From"] = address
        message["To"] = to
        message["Subject"] = subject or ""
        message.set_content(body or "")
        server = None
        try:
            factory = self.smtp_factory or (lambda: smtplib.SMTP("smtp.gmail.com", 587, timeout=20))
            server = factory()
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(address, password)
            if hasattr(server, "send_message"):
                server.send_message(message)
            else:
                server.sendmail(address, [to], message.as_string())
            return f"Mail sent: {to} (Subject: {subject})"
        except Exception as exc:
            return f"Could not send the mail. Check the App Password and your internet connection. (error: {exc})"
        finally:
            if server is not None:
                try:
                    server.quit()
                except Exception:
                    pass


# ---------------------------------------------------------------- GitHub
class GitHubConnector:
    """GitHub REST API - read profile, repos, and PRs; create issues after approval."""

    API_BASE = "https://api.github.com"

    def __init__(self, env, gate, transport=None):
        self.env = env or {}
        self.gate = gate
        self.transport = transport or _urllib_json_transport

    def _setup_message(self):
        return (
            "GitHub is not set up yet. The .env file needs:\n"
            "  GITHUB_TOKEN=ghp_...\n"
            "  GITHUB_USERNAME=your-username\n"
            "Create the token at github.com > Settings > Developer settings > Personal access tokens. "
            "Full step-by-step instructions are in CONNECTORS.md."
        )

    def _headers(self):
        return {
            "Authorization": f"Bearer {_env_value(self.env, 'GITHUB_TOKEN')}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "BlancAgent",
        }

    def _call(self, method, path, data=None):
        return self.transport(self.API_BASE + path, method, self._headers(), data)

    def status(self):
        if _env_value(self.env, "GITHUB_TOKEN"):
            username = _env_value(self.env, "GITHUB_USERNAME") or "(username not set in .env)"
            return f"GitHub is ready: {username}. Creating an issue requires approval."
        return self._setup_message()

    def profile(self):
        if not _env_value(self.env, "GITHUB_TOKEN"):
            return self._setup_message()
        try:
            data = self._call("GET", "/user")
        except Exception as exc:
            return f"Could not fetch the GitHub profile. Check the token. (error: {exc})"
        if not isinstance(data, dict) or not data.get("login"):
            return f"Unexpected response from GitHub: {data}"
        return (
            f"GitHub profile: {data.get('login')}"
            + (f" ({data['name']})" if data.get("name") else "")
            + f"\nPublic repos: {data.get('public_repos', '?')}"
            + f"\nFollowers: {data.get('followers', '?')} | Following: {data.get('following', '?')}"
            + (f"\nBio: {data['bio']}" if data.get("bio") else "")
            + (f"\nURL: {data['html_url']}" if data.get("html_url") else "")
        )

    def list_repos(self, limit=10):
        if not _env_value(self.env, "GITHUB_TOKEN"):
            return self._setup_message()
        try:
            limit = max(1, int(limit))
        except Exception:
            limit = 10
        try:
            data = self._call("GET", f"/user/repos?per_page={limit}&sort=updated")
        except Exception as exc:
            return f"Could not fetch GitHub repos. Check the token. (error: {exc})"
        if not isinstance(data, list) or not data:
            return "No repos found."
        lines = [f"Your {len(data)} repo(s) (recently updated first):"]
        for repo in data[:limit]:
            if not isinstance(repo, dict):
                continue
            lines.append(
                f"- {repo.get('full_name', repo.get('name', '?'))}"
                + (f" | {repo['language']}" if repo.get("language") else "")
                + f" | stars: {repo.get('stargazers_count', 0)}"
                + (f"\n  {repo['description']}" if repo.get("description") else "")
            )
        return "\n".join(lines)

    def list_prs(self, repo):
        if not _env_value(self.env, "GITHUB_TOKEN"):
            return self._setup_message()
        repo = (repo or "").strip().strip("/")
        if "/" not in repo:
            return "Provide the repo in 'owner/name' format, e.g. MrVempiree/Aureluis-Ai"
        try:
            data = self._call("GET", f"/repos/{repo}/pulls?state=open&per_page=20")
        except Exception as exc:
            return f"Could not fetch PRs for {repo}. (error: {exc})"
        if not isinstance(data, list) or not data:
            return f"There are no open PRs in {repo}."
        lines = [f"Open PRs in {repo} ({len(data)}):"]
        for pr in data:
            if not isinstance(pr, dict):
                continue
            user = (pr.get("user") or {}).get("login", "?")
            lines.append(f"- #{pr.get('number', '?')} {pr.get('title', '')} (by {user}) {pr.get('html_url', '')}")
        return "\n".join(lines)

    def create_issue(self, repo, title, body):
        if not _env_value(self.env, "GITHUB_TOKEN"):
            return self._setup_message()
        repo = (repo or "").strip().strip("/")
        if "/" not in repo:
            return "Provide the repo in 'owner/name' format, e.g. MrVempiree/Aureluis-Ai"
        if not _approved(self.gate, f"Create a GitHub issue: {repo} | Title: {title}"):
            return "The issue was not created - approval was not granted."
        try:
            data = self._call("POST", f"/repos/{repo}/issues", {"title": title, "body": body})
        except Exception as exc:
            return f"Could not create the issue. (error: {exc})"
        if isinstance(data, dict) and data.get("html_url"):
            return f"Issue created: #{data.get('number', '?')} {data['html_url']}"
        return f"Unexpected response from GitHub: {data}"


# ---------------------------------------------------------------- Calendar (ICS)
def _unescape_ics(value):
    return (
        (value or "")
        .replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
    )


def parse_ics(text):
    """Extract events from ICS calendar text. Line folding and TZID are both handled.

    Wapas: list of dicts {summary, start, end, location, description,
    rrule, exdates, start_tzid}
    start/end are raw ICS values, e.g. 20261219T140000 or 20261219T083000Z.
    rrule is the raw RRULE value (e.g. 'FREQ=WEEKLY;COUNT=4'); exdates is
    a list of raw EXDATE values.
    """
    if not text:
        return []
    # Line folding: a line starting with a space/tab continues the previous line.
    unfolded = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw_line[:1] in (" ", "\t") and unfolded:
            unfolded[-1] += raw_line[1:]
        elif raw_line.strip():
            unfolded.append(raw_line.rstrip())

    events = []
    current = None
    for line in unfolded:
        if line.strip().upper() == "BEGIN:VEVENT":
            current = {
                "summary": "", "start": "", "end": "", "location": "",
                "description": "", "rrule": "", "exdates": [], "start_tzid": "",
            }
            continue
        if line.strip().upper() == "END:VEVENT":
            if current is not None:
                events.append(current)
            current = None
            continue
        if current is None or ":" not in line:
            continue
        name_part, value = line.split(":", 1)
        name = name_part.split(";", 1)[0].strip().upper()  # DTSTART;TZID=... -> DTSTART
        params = {}
        for piece in name_part.split(";")[1:]:
            if "=" in piece:
                param_key, param_value = piece.split("=", 1)
                params[param_key.strip().upper()] = param_value.strip()
        raw_value = value.strip()
        value = _unescape_ics(raw_value)
        if name == "SUMMARY":
            current["summary"] = value
        elif name == "DTSTART":
            current["start"] = value
            current["start_tzid"] = params.get("TZID", "")
        elif name == "DTEND":
            current["end"] = value
        elif name == "LOCATION":
            current["location"] = value
        elif name == "DESCRIPTION":
            current["description"] = value
        elif name == "RRULE":
            current["rrule"] = raw_value  # ';' is a separator; do not unescape
        elif name == "EXDATE":
            current["exdates"].extend(
                item.strip() for item in raw_value.split(",") if item.strip()
            )
    return events


def _escape_ics(value):
    return (
        str(value or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _ics_datetime(value):
    """Convert a datetime or '2026-12-19 14:00' / '20261219T140000' to ICS format."""
    if isinstance(value, datetime):
        return value.strftime("%Y%m%dT%H%M%S")
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y%m%dT%H%M%S")
        except ValueError:
            continue
    return text  # probably already in ICS format; leave it as is


def _parse_ics_datetime(value, tzid=""):
    """Convert a raw ICS date/datetime to an aware datetime.

    Returns (datetime, all_day), or (None, False) if it cannot be parsed.
    A 'Z' suffix means UTC; TZID means that timezone (local if zoneinfo is
    unavailable); no timezone means local time. A date alone is all-day.
    """
    text = str(value or "").strip()
    if not text:
        return None, False
    is_utc = text.endswith(("Z", "z"))
    core = text[:-1] if is_utc else text
    parsed = None
    all_day = False
    for fmt in ("%Y%m%dT%H%M%S", "%Y%m%dT%H%M"):
        try:
            parsed = datetime.strptime(core, fmt)
            break
        except ValueError:
            continue
    if parsed is None:
        try:
            parsed = datetime.strptime(core, "%Y%m%d")
            all_day = True
        except ValueError:
            return None, False
    if is_utc:
        return parsed.replace(tzinfo=timezone.utc), all_day
    if tzid and ZoneInfo is not None:
        try:
            return parsed.replace(tzinfo=ZoneInfo(tzid)), all_day
        except Exception:
            pass  # if tzdata is missing on Windows, assume local time
    return parsed.astimezone(), all_day  # treat naive datetimes as local time


def _format_ics_datetime(moment, original, all_day):
    """Write an occurrence back in the style of the original DTSTART."""
    if all_day:
        return moment.strftime("%Y%m%d")
    if str(original or "").strip().endswith(("Z", "z")):
        return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return moment.strftime("%Y%m%dT%H%M%S")


def _parse_rrule(value):
    """Convert 'FREQ=WEEKLY;INTERVAL=2;COUNT=4' to a dict. Invalid parts are ignored."""
    rule = {"freq": "", "interval": 1, "count": None, "until": ""}
    for piece in str(value or "").split(";"):
        if "=" not in piece:
            continue
        key, item = piece.split("=", 1)
        key, item = key.strip().upper(), item.strip()
        if key == "FREQ":
            rule["freq"] = item.upper()
        elif key == "INTERVAL":
            try:
                rule["interval"] = max(1, int(item))
            except ValueError:
                pass
        elif key == "COUNT":
            try:
                rule["count"] = max(0, int(item))
            except ValueError:
                pass
        elif key == "UNTIL":
            rule["until"] = item
    return rule


def _monthly_occurrence(base, months_ahead):
    """Same day months_ahead months after the base date; None if that day does not exist (31 Feb)."""
    month_index = (base.year * 12 + base.month - 1) + months_ahead
    year, month = divmod(month_index, 12)
    month += 1
    try:
        return base.replace(year=year, month=month)
    except ValueError:
        return None


def _expand_event(event, now, horizon):
    """Upcoming instances of an event: [(start_dt, event_copy), ...].

    Past instances are dropped (an event in progress is kept). RRULE
    FREQ=DAILY/WEEKLY/MONTHLY with INTERVAL/COUNT/UNTIL is expanded, but
    not beyond the horizon (usually now + 90 days). EXDATE instances are
    also dropped. If the start cannot be parsed, the event appears once,
    at the very end (it cannot be proven to be in the past).
    """
    start_dt, all_day = _parse_ics_datetime(event.get("start"), event.get("start_tzid", ""))
    if start_dt is None:
        return [(None, dict(event))]
    end_dt, _ = _parse_ics_datetime(event.get("end"), event.get("start_tzid", ""))
    duration = end_dt - start_dt if end_dt is not None and end_dt > start_dt else None
    if duration is None and all_day:
        duration = timedelta(days=1)

    excluded = set()
    for raw in event.get("exdates") or []:
        moment, _ = _parse_ics_datetime(raw, event.get("start_tzid", ""))
        if moment is not None:
            excluded.add(moment)

    def keep(moment, check_horizon=True):
        if moment in excluded or (check_horizon and moment > horizon):
            return False
        if moment >= now:
            return True
        return duration is not None and moment + duration > now  # currently in progress

    def instance(moment):
        copy = dict(event)
        copy["start"] = _format_ics_datetime(moment, event.get("start"), all_day)
        if duration is not None and event.get("end"):
            copy["end"] = _format_ics_datetime(moment + duration, event.get("end"), all_day)
        return (moment, copy)

    rule = _parse_rrule(event.get("rrule"))
    if rule["freq"] not in ("DAILY", "WEEKLY", "MONTHLY"):
        # A distant non-recurring event still shows - the horizon applies only to repeats.
        return [instance(start_dt)] if keep(start_dt, check_horizon=False) else []

    until_dt, until_all_day = _parse_ics_datetime(rule["until"], event.get("start_tzid", ""))
    instances = []
    generated = 0
    step = 0
    while step < 20000:  # safety cap - even a daily event will not loop for 50+ years
        if rule["freq"] == "DAILY":
            moment = start_dt + timedelta(days=step * rule["interval"])
        elif rule["freq"] == "WEEKLY":
            moment = start_dt + timedelta(weeks=step * rule["interval"])
        else:
            moment = _monthly_occurrence(start_dt, step * rule["interval"])
        step += 1
        if moment is None:
            continue  # a date like 31 Feb - per RFC it does not count
        if until_dt is not None:
            if until_all_day:
                if moment.date() > until_dt.date():
                    break
            elif moment > until_dt:
                break
        if moment > horizon:
            break  # later instances will be even further away
        generated += 1
        if rule["count"] is not None and generated > rule["count"]:
            break
        if keep(moment):
            instances.append(instance(moment))
    return instances


class CalendarConnector:
    """Read-only Google Calendar via the secret ICS URL. Writing requires OAuth."""

    def __init__(self, env, gate=None, opener=None):
        self.env = env or {}
        self.gate = gate
        self.opener = opener

    def _setup_message(self):
        return (
            "Calendar is not set up yet. The .env file needs:\n"
            "  GOOGLE_CALENDAR_ICS_URL=https://calendar.google.com/calendar/ical/.../basic.ics\n"
            "This is the 'secret address in iCal format' - find it under Google Calendar Settings > your calendar > "
            "'Secret address in iCal format'. Do not share this URL with anyone; "
            "anyone who has it can read your calendar. Steps are in CONNECTORS.md."
        )

    def status(self):
        if _env_value(self.env, "GOOGLE_CALENDAR_ICS_URL"):
            return (
                "Calendar is ready (read-only via ICS). "
                "To be clear: writing events to the calendar is not possible via ICS; that requires Google OAuth "
                "setup. Until then, Blanc can create an .ics file that you can import."
            )
        return self._setup_message()

    def upcoming(self, limit=10, now=None):
        """Upcoming events in start-time order. Past events are dropped.

        now can be injected for tests (naive means local time); if omitted,
        the actual current time is used. Recurring events are expanded
        for the next 90 days.
        """
        url = _env_value(self.env, "GOOGLE_CALENDAR_ICS_URL")
        if not url:
            return self._setup_message()
        try:
            limit = max(1, int(limit))
        except Exception:
            limit = 10
        try:
            if self.opener is not None:
                text = self.opener(url)
            else:
                request = urllib.request.Request(url, headers={"User-Agent": "BlancAgent"})
                with urllib.request.urlopen(request, timeout=20) as response:
                    text = response.read().decode("utf-8", errors="replace")
        except Exception as exc:
            return f"Could not read the calendar. Check the ICS URL. (error: {exc})"
        events = parse_ics(text)
        if not events:
            return "No events found in the calendar."
        if now is None:
            now = datetime.now(timezone.utc)
        elif now.tzinfo is None:
            now = now.astimezone()
        horizon = now + timedelta(days=90)
        instances = []
        for event in events:
            instances.extend(_expand_event(event, now, horizon))
        if not instances:
            return "There are no upcoming events - past events were removed."
        # In start order; events whose start did not parse go last.
        instances.sort(key=lambda item: (item[0] is None, item[0]))
        shown = [event for _moment, event in instances[:limit]]
        lines = [f"Upcoming calendar events (in start-time order, first {len(shown)}):"]
        for event in shown:
            line = f"- {event['start']}  {event['summary'] or '(no title)'}"
            if event.get("end"):
                line += f"  (ends: {event['end']})"
            if event.get("location"):
                line += f"  @ {event['location']}"
            lines.append(line)
            if event.get("description"):
                lines.append(f"    {event['description']}")
        return "\n".join(lines)

    def create_ics_file(self, path, title, start, end, description=""):
        """Create an .ics file for one event - it can be imported into Google Calendar."""
        try:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            lines = [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "PRODID:-//Blanc//Calendar//EN",
                "BEGIN:VEVENT",
                f"UID:{uuid.uuid4()}@blanc",
                f"DTSTAMP:{stamp}",
                f"DTSTART:{_ics_datetime(start)}",
                f"DTEND:{_ics_datetime(end)}",
                f"SUMMARY:{_escape_ics(title)}",
            ]
            if description:
                lines.append(f"DESCRIPTION:{_escape_ics(description)}")
            lines += ["END:VEVENT", "END:VCALENDAR", ""]
            target = Path(path)
            if target.parent and str(target.parent) not in ("", "."):
                target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("\r\n".join(lines), encoding="utf-8")
            return (
                f".ics file created: {target}\n"
                "Import it in Google Calendar under Settings > Import & export."
            )
        except Exception as exc:
            return f"Could not create the .ics file. (error: {exc})"


# ---------------------------------------------------------------- Drive / Docs
_OAUTH_SETUP = (
    "To be clear: Google Drive/Docs require OAuth setup; an API key alone "
    "cannot open your files. Create a project in Google Cloud Console, set up the OAuth consent screen and "
    "credentials, then log in through the browser to get a token. "
    "Store that token in .env as GOOGLE_OAUTH_TOKEN and Blanc can read files via the real API. "
    "The token expires after some time, and you will need to log in again. "
    "The full details and steps are in CONNECTORS.md - without a token, Blanc will not claim false success."
)


class DriveConnector:
    """Google Drive - real API with an OAuth token, otherwise clear setup instructions."""

    def __init__(self, env, transport=None):
        self.env = env or {}
        self.transport = transport or _urllib_json_transport

    def status(self):
        if _env_value(self.env, "GOOGLE_OAUTH_TOKEN"):
            return "An OAuth token for Drive is available - list_files() will use the real Drive API. If the token expires, you will need to log in again."
        return _OAUTH_SETUP

    def list_files(self, limit=10):
        token = _env_value(self.env, "GOOGLE_OAUTH_TOKEN")
        if not token:
            return _OAUTH_SETUP
        try:
            limit = max(1, int(limit))
        except Exception:
            limit = 10
        url = (
            "https://www.googleapis.com/drive/v3/files"
            f"?pageSize={limit}&fields=files(id,name,mimeType,modifiedTime)"
            "&orderBy=modifiedTime desc"
        )
        headers = {"Authorization": f"Bearer {token}", "User-Agent": "BlancAgent"}
        try:
            data = self.transport(url, "GET", headers, None)
        except Exception as exc:
            return f"Could not fetch Drive files. Has the token expired? (error: {exc})"
        files = data.get("files") if isinstance(data, dict) else None
        if not files:
            return "No files found in Drive (or the token scope is wrong)."
        lines = [f"{len(files)} Drive files (recently modified first):"]
        for item in files:
            if isinstance(item, dict):
                lines.append(f"- {item.get('name', '?')}  [{item.get('id', '?')}]  {item.get('mimeType', '')}")
        return "\n".join(lines)


class DocsConnector:
    """Google Docs - real API with an OAuth token, otherwise clear setup instructions."""

    def __init__(self, env, transport=None):
        self.env = env or {}
        self.transport = transport or _urllib_json_transport

    def status(self):
        if _env_value(self.env, "GOOGLE_OAUTH_TOKEN"):
            return "An OAuth token for Docs is available - read_doc(doc_id) will use the real Docs API. If the token expires, you will need to log in again."
        return _OAUTH_SETUP

    def read_doc(self, doc_id):
        token = _env_value(self.env, "GOOGLE_OAUTH_TOKEN")
        if not token:
            return _OAUTH_SETUP
        doc_id = (doc_id or "").strip()
        if not doc_id:
            return "Provide the document ID - the Drive list shows an ID next to each file."
        url = f"https://docs.googleapis.com/v1/documents/{urllib.parse.quote(doc_id, safe='')}"
        headers = {"Authorization": f"Bearer {token}", "User-Agent": "BlancAgent"}
        try:
            data = self.transport(url, "GET", headers, None)
        except Exception as exc:
            return f"Could not read the document. Check the ID and token. (error: {exc})"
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


# ---------------------------------------------------------------- X (Twitter)
def _percent_encode(value):
    return urllib.parse.quote(str(value), safe="~")


class XConnector:
    """Post to X (Twitter) - OAuth 1.0a HMAC-SHA1 signing, standard library only."""

    TWEETS_URL = "https://api.twitter.com/2/tweets"

    def __init__(self, env, gate, transport=None):
        self.env = env or {}
        self.gate = gate
        self.transport = transport or _urllib_json_transport

    def _keys(self):
        return (
            _env_value(self.env, "X_API_KEY"),
            _env_value(self.env, "X_API_SECRET"),
            _env_value(self.env, "X_ACCESS_TOKEN"),
            _env_value(self.env, "X_ACCESS_SECRET"),
        )

    def _setup_message(self):
        return (
            "X is not set up yet. The .env file needs four keys:\n"
            "  X_API_KEY=...\n"
            "  X_API_SECRET=...\n"
            "  X_ACCESS_TOKEN=...\n"
            "  X_ACCESS_SECRET=...\n"
            "Create an app at developer.x.com to get these; the app permission "
            "must be 'Read and write' or posting will fail. Steps are in CONNECTORS.md."
        )

    def status(self):
        if all(self._keys()):
            return "X is ready - approval is required before posting."
        return self._setup_message()

    def oauth1_header(self, method, url, params=None, nonce=None, timestamp=None):
        """Build an OAuth 1.0a Authorization header (HMAC-SHA1).

        params: dict of query/form params to include in the signature.
        For JSON-body requests (such as a tweet), leave params empty.
        """
        api_key, api_secret, access_token, access_secret = self._keys()
        oauth_params = {
            "oauth_consumer_key": api_key,
            "oauth_nonce": nonce or uuid.uuid4().hex,
            "oauth_signature_method": "HMAC-SHA1",
            "oauth_timestamp": str(timestamp or int(time.time())),
            "oauth_token": access_token,
            "oauth_version": "1.0",
        }
        signature_params = dict(params or {})
        # Any query already in the URL also goes into the signature.
        parsed = urllib.parse.urlparse(url)
        for key, values in urllib.parse.parse_qs(parsed.query).items():
            for value in values:
                signature_params[key] = value
        signature_params.update(oauth_params)

        encoded_pairs = sorted(
            (_percent_encode(key), _percent_encode(value))
            for key, value in signature_params.items()
        )
        parameter_string = "&".join(f"{key}={value}" for key, value in encoded_pairs)
        base_url = urllib.parse.urlunparse(
            (parsed.scheme, parsed.netloc, parsed.path, "", "", "")
        )
        signature_base = "&".join(
            [method.upper(), _percent_encode(base_url), _percent_encode(parameter_string)]
        )
        signing_key = f"{_percent_encode(api_secret)}&{_percent_encode(access_secret)}"
        signature = base64.b64encode(
            hmac.new(signing_key.encode("utf-8"), signature_base.encode("utf-8"), hashlib.sha1).digest()
        ).decode("ascii")

        header_params = dict(oauth_params)
        header_params["oauth_signature"] = signature
        header_value = ", ".join(
            f'{_percent_encode(key)}="{_percent_encode(value)}"'
            for key, value in sorted(header_params.items())
        )
        return f"OAuth {header_value}"

    def post(self, text):
        if not all(self._keys()):
            return self._setup_message()
        text = (text or "").strip()
        if not text:
            return "The post is empty - write something first."
        if not _approved(self.gate, f"Post to X:\n{text}"):
            return "The post was not published - approval was not granted."
        headers = {
            "Authorization": self.oauth1_header("POST", self.TWEETS_URL, {}),
            "Content-Type": "application/json",
            "User-Agent": "BlancAgent",
        }
        try:
            data = self.transport(self.TWEETS_URL, "POST", headers, {"text": text})
        except Exception as exc:
            return f"Could not post to X. Check the keys and app permission. (error: {exc})"
        if isinstance(data, dict):
            tweet = data.get("data") or {}
            if tweet.get("id"):
                return f"Posted successfully! Tweet ID: {tweet['id']}"
            if data.get("errors") or data.get("title"):
                return f"X rejected the post: {data}"
        return f"Unexpected response from X: {data}"
