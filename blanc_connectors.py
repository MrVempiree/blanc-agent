"""Blanc connectors - Gmail, GitHub, Calendar, Drive, Docs, X.

Stdlib only. Saari keys sirf env dict se aati hain (parent .env se padh ke deta hai),
kabhi hardcode nahi. Bhejne/publish karne wale kaam approval gate se guzarte hain.
User-facing strings Roman Hinglish me hain. Koi method raise nahi karta.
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
except Exception:  # bahut purana Python - TZID wale event local time mane jayenge
    ZoneInfo = None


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


def _urllib_json_transport(url, method, headers, data):
    """Default transport: JSON request bhej ke JSON dict wapas."""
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
    """Gmail IMAP se padhna, SMTP se bhejna (App Password chahiye)."""

    def __init__(self, env, gate, imap_factory=None, smtp_factory=None):
        self.env = env or {}
        self.gate = gate
        self.imap_factory = imap_factory
        self.smtp_factory = smtp_factory

    def _credentials(self):
        return _env_value(self.env, "GMAIL_ADDRESS"), _env_value(self.env, "GMAIL_APP_PASSWORD")

    def _setup_message(self):
        return (
            "Gmail setup nahi hai, Lavish. .env file me ye do cheezein chahiye:\n"
            "  GMAIL_ADDRESS=tumhara@gmail.com\n"
            "  GMAIL_APP_PASSWORD=xxxx xxxx xxxx xxxx\n"
            "App Password normal password nahi hota - Google Account me 2-Step Verification "
            "on karke App Passwords se banta hai. CONNECTORS.md me pura step-by-step hai."
        )

    def status(self):
        address, password = self._credentials()
        if address and password:
            return f"Gmail taiyaar hai: {address} (padhna IMAP se, bhejna approval ke baad SMTP se)."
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
            ids = ids[-limit:][::-1]  # sabse naye pehle
            if not ids:
                return f"'{query}' ke liye koi mail nahi mila, Lavish."
            lines = [f"'{query}' ke sabse naye {len(ids)} mail:" if query else f"Sabse naye {len(ids)} mail:"]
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
                    f"Subject: {message.get('Subject', '(bina subject)')}\n"
                    f"Date: {message.get('Date', '(unknown)')}"
                )
            return "\n".join(lines)
        except Exception as exc:
            return (
                f"Gmail se mail padh nahi paya, Lavish. App Password aur internet check karo. "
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
            return "Sahi email address do, Lavish - kisko bhejna hai ye saaf nahi hai."
        if not _approved(self.gate, f"Gmail se mail bhejna hai: {to} | Subject: {subject}"):
            return "Mail nahi bheja gaya, Lavish - approval nahi mila."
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
            return f"Mail bhej diya gaya, Lavish: {to} (Subject: {subject})"
        except Exception as exc:
            return f"Mail bhej nahi paya, Lavish. App Password aur internet check karo. (error: {exc})"
        finally:
            if server is not None:
                try:
                    server.quit()
                except Exception:
                    pass


# ---------------------------------------------------------------- GitHub
class GitHubConnector:
    """GitHub REST API - profile, repos, PRs padhna; issue banana approval ke baad."""

    API_BASE = "https://api.github.com"

    def __init__(self, env, gate, transport=None):
        self.env = env or {}
        self.gate = gate
        self.transport = transport or _urllib_json_transport

    def _setup_message(self):
        return (
            "GitHub setup nahi hai, Lavish. .env file me ye chahiye:\n"
            "  GITHUB_TOKEN=ghp_...\n"
            "  GITHUB_USERNAME=tumhara-username\n"
            "Token github.com > Settings > Developer settings > Personal access tokens se banta hai. "
            "CONNECTORS.md me pura step-by-step hai."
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
            username = _env_value(self.env, "GITHUB_USERNAME") or "(username .env me nahi hai)"
            return f"GitHub taiyaar hai: {username}. Issue banana approval ke baad hoga."
        return self._setup_message()

    def profile(self):
        if not _env_value(self.env, "GITHUB_TOKEN"):
            return self._setup_message()
        try:
            data = self._call("GET", "/user")
        except Exception as exc:
            return f"GitHub profile la nahi paya, Lavish. Token check karo. (error: {exc})"
        if not isinstance(data, dict) or not data.get("login"):
            return f"GitHub se ajeeb jawab aaya, Lavish: {data}"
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
            return f"GitHub repos la nahi paya, Lavish. Token check karo. (error: {exc})"
        if not isinstance(data, list) or not data:
            return "Koi repo nahi mila, Lavish."
        lines = [f"Tumhare {len(data)} repo (haale me updated pehle):"]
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
            return "Repo 'owner/name' format me do, Lavish. Jaise: MrVempiree/Aureluis-Ai"
        try:
            data = self._call("GET", f"/repos/{repo}/pulls?state=open&per_page=20")
        except Exception as exc:
            return f"{repo} ke PR la nahi paya, Lavish. (error: {exc})"
        if not isinstance(data, list) or not data:
            return f"{repo} me koi open PR nahi hai, Lavish."
        lines = [f"{repo} ke open PR ({len(data)}):"]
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
            return "Repo 'owner/name' format me do, Lavish. Jaise: MrVempiree/Aureluis-Ai"
        if not _approved(self.gate, f"GitHub issue banana hai: {repo} | Title: {title}"):
            return "Issue nahi banaya gaya, Lavish - approval nahi mila."
        try:
            data = self._call("POST", f"/repos/{repo}/issues", {"title": title, "body": body})
        except Exception as exc:
            return f"Issue ban nahi paya, Lavish. (error: {exc})"
        if isinstance(data, dict) and data.get("html_url"):
            return f"Issue ban gaya, Lavish: #{data.get('number', '?')} {data['html_url']}"
        return f"GitHub se ajeeb jawab aaya, Lavish: {data}"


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
    """ICS calendar text se events nikalo. Line folding aur TZID dono handle hote hain.

    Wapas: list of dicts {summary, start, end, location, description,
    rrule, exdates, start_tzid}
    start/end raw ICS value hote hain, jaise 20261219T140000 ya 20261219T083000Z.
    rrule raw RRULE value hai (jaise 'FREQ=WEEKLY;COUNT=4'), exdates raw
    EXDATE values ki list hai.
    """
    if not text:
        return []
    # Line folding: space/tab se shuru hone wali line pichli line ka hissa hai.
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
            current["rrule"] = raw_value  # ';' separator hai, unescape nahi karna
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
    """datetime ya '2026-12-19 14:00' / '20261219T140000' ko ICS format me badlo."""
    if isinstance(value, datetime):
        return value.strftime("%Y%m%dT%H%M%S")
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y%m%dT%H%M%S")
        except ValueError:
            continue
    return text  # pehle se ICS format me hoga, waise hi rehne do


def _parse_ics_datetime(value, tzid=""):
    """Raw ICS date/datetime ko aware datetime banao.

    Wapas: (datetime, all_day) ya parse na ho to (None, False).
    'Z' wala UTC, TZID wala us timezone me (zoneinfo na mile to local),
    bina timezone wala local time mana jata hai. Sirf date wala all-day hai.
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
            pass  # Windows par tzdata na ho to local time maan lo
    return parsed.astimezone(), all_day  # naive ko local time samjho


def _format_ics_datetime(moment, original, all_day):
    """Occurrence ko original DTSTART wale style me wapas likho."""
    if all_day:
        return moment.strftime("%Y%m%d")
    if str(original or "").strip().endswith(("Z", "z")):
        return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return moment.strftime("%Y%m%dT%H%M%S")


def _parse_rrule(value):
    """'FREQ=WEEKLY;INTERVAL=2;COUNT=4' ko dict me badlo. Galat hisse ignore."""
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
    """Base date se months_ahead mahine aage wahi din; din na ho (31 Feb) to None."""
    month_index = (base.year * 12 + base.month - 1) + months_ahead
    year, month = divmod(month_index, 12)
    month += 1
    try:
        return base.replace(year=year, month=month)
    except ValueError:
        return None


def _expand_event(event, now, horizon):
    """Ek event ke aane wale instances: [(start_dt, event_copy), ...].

    Purane instances hat jate hain (chal raha event rehta hai). RRULE
    FREQ=DAILY/WEEKLY/MONTHLY + INTERVAL/COUNT/UNTIL expand hota hai,
    horizon (aam taur par now + 90 din) se aage nahi. EXDATE wale
    instances bhi hat jate hain. Start parse na ho to event ek baar,
    sabse aakhir me aata hai (purana hai ye sabit nahi hota).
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
        return duration is not None and moment + duration > now  # chal raha hai

    def instance(moment):
        copy = dict(event)
        copy["start"] = _format_ics_datetime(moment, event.get("start"), all_day)
        if duration is not None and event.get("end"):
            copy["end"] = _format_ics_datetime(moment + duration, event.get("end"), all_day)
        return (moment, copy)

    rule = _parse_rrule(event.get("rrule"))
    if rule["freq"] not in ("DAILY", "WEEKLY", "MONTHLY"):
        # Bina repeat wala door ka event bhi dikhega - horizon sirf repeat par hai.
        return [instance(start_dt)] if keep(start_dt, check_horizon=False) else []

    until_dt, until_all_day = _parse_ics_datetime(rule["until"], event.get("start_tzid", ""))
    instances = []
    generated = 0
    step = 0
    while step < 20000:  # safety cap - roz wala event bhi 50+ saal tak nahi ghumega
        if rule["freq"] == "DAILY":
            moment = start_dt + timedelta(days=step * rule["interval"])
        elif rule["freq"] == "WEEKLY":
            moment = start_dt + timedelta(weeks=step * rule["interval"])
        else:
            moment = _monthly_occurrence(start_dt, step * rule["interval"])
        step += 1
        if moment is None:
            continue  # 31 Feb jaisi date - RFC ke hisab se ginti me nahi aati
        if until_dt is not None:
            if until_all_day:
                if moment.date() > until_dt.date():
                    break
            elif moment > until_dt:
                break
        if moment > horizon:
            break  # aage ke instances aur bhi door honge
        generated += 1
        if rule["count"] is not None and generated > rule["count"]:
            break
        if keep(moment):
            instances.append(instance(moment))
    return instances


class CalendarConnector:
    """Google Calendar secret ICS URL se sirf padhna. Likhna OAuth maangta hai."""

    def __init__(self, env, gate=None, opener=None):
        self.env = env or {}
        self.gate = gate
        self.opener = opener

    def _setup_message(self):
        return (
            "Calendar setup nahi hai, Lavish. .env file me ye chahiye:\n"
            "  GOOGLE_CALENDAR_ICS_URL=https://calendar.google.com/calendar/ical/.../basic.ics\n"
            "Ye 'secret address in iCal format' hai - Google Calendar Settings > apna calendar > "
            "'Secret address in iCal format' se milta hai. Ye URL kisi ko mat dena, "
            "jiske paas hoga wo tumhara calendar padh sakega. CONNECTORS.md me steps hain."
        )

    def status(self):
        if _env_value(self.env, "GOOGLE_CALENDAR_ICS_URL"):
            return (
                "Calendar taiyaar hai (ICS se sirf padh sakte hain). "
                "Sach ye hai: calendar me event likhna ICS se nahi hota, uske liye Google OAuth "
                "setup chahiye. Tab tak Blanc .ics file bana sakta hai jise tum import kar sakte ho."
            )
        return self._setup_message()

    def upcoming(self, limit=10, now=None):
        """Aane wale events, start time ke order me. Purane hat jate hain.

        now tests ke liye inject ho sakta hai (naive ho to local time);
        na do to asal abhi ka samay. Repeat wale events agle 90 din tak
        expand hote hain.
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
            return f"Calendar padh nahi paya, Lavish. ICS URL check karo. (error: {exc})"
        events = parse_ics(text)
        if not events:
            return "Calendar me koi event nahi mila, Lavish."
        if now is None:
            now = datetime.now(timezone.utc)
        elif now.tzinfo is None:
            now = now.astimezone()
        horizon = now + timedelta(days=90)
        instances = []
        for event in events:
            instances.extend(_expand_event(event, now, horizon))
        if not instances:
            return "Aane wala koi event nahi hai, Lavish - purane events hata diye."
        # Start ke order me; jiska start parse nahi hua wo sabse aakhir me.
        instances.sort(key=lambda item: (item[0] is None, item[0]))
        shown = [event for _moment, event in instances[:limit]]
        lines = [f"Aane wale calendar events (start time ke order me, pehle {len(shown)}):"]
        for event in shown:
            line = f"- {event['start']}  {event['summary'] or '(bina naam)'}"
            if event.get("end"):
                line += f"  (khatam: {event['end']})"
            if event.get("location"):
                line += f"  @ {event['location']}"
            lines.append(line)
            if event.get("description"):
                lines.append(f"    {event['description']}")
        return "\n".join(lines)

    def create_ics_file(self, path, title, start, end, description=""):
        """Ek event ki .ics file banao - Google Calendar me import ho sakti hai."""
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
                f".ics file ban gayi, Lavish: {target}\n"
                "Google Calendar me Settings > Import & export se ise import kar lo."
            )
        except Exception as exc:
            return f".ics file ban nahi payi, Lavish. (error: {exc})"


# ---------------------------------------------------------------- Drive / Docs
_OAUTH_SETUP = (
    "Sach ye hai, Lavish: Google Drive/Docs ke liye OAuth setup chahiye, sirf API key se "
    "tumhari files nahi khulti. Google Cloud Console me project bana ke OAuth consent screen + "
    "credentials banana padta hai, phir browser me login karke token milta hai. "
    "Wo token .env me GOOGLE_OAUTH_TOKEN naam se rakho to Blanc asal API se files padh sakega. "
    "Token kuch samay baad expire hota hai, phir dobara login karna padega. "
    "CONNECTORS.md me pura sach aur steps likhe hain - bina token ke Blanc jhoothi success nahi bolega."
)


class DriveConnector:
    """Google Drive - OAuth token ho to asal API, warna saaf setup instructions."""

    def __init__(self, env, transport=None):
        self.env = env or {}
        self.transport = transport or _urllib_json_transport

    def status(self):
        if _env_value(self.env, "GOOGLE_OAUTH_TOKEN"):
            return "Drive ke liye OAuth token mila hai - list_files() asal Drive API se chalega. Token expire ho to dobara login karna padega."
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
            return f"Drive files la nahi paya, Lavish. Token expire to nahi ho gaya? (error: {exc})"
        files = data.get("files") if isinstance(data, dict) else None
        if not files:
            return "Drive me koi file nahi mili, Lavish (ya token ka scope galat hai)."
        lines = [f"Drive ki {len(files)} files (haale me badli hui pehle):"]
        for item in files:
            if isinstance(item, dict):
                lines.append(f"- {item.get('name', '?')}  [{item.get('id', '?')}]  {item.get('mimeType', '')}")
        return "\n".join(lines)


class DocsConnector:
    """Google Docs - OAuth token ho to asal API, warna saaf setup instructions."""

    def __init__(self, env, transport=None):
        self.env = env or {}
        self.transport = transport or _urllib_json_transport

    def status(self):
        if _env_value(self.env, "GOOGLE_OAUTH_TOKEN"):
            return "Docs ke liye OAuth token mila hai - read_doc(doc_id) asal Docs API se chalega. Token expire ho to dobara login karna padega."
        return _OAUTH_SETUP

    def read_doc(self, doc_id):
        token = _env_value(self.env, "GOOGLE_OAUTH_TOKEN")
        if not token:
            return _OAUTH_SETUP
        doc_id = (doc_id or "").strip()
        if not doc_id:
            return "Doc ki ID do, Lavish - Drive list me har file ke saath ID milti hai."
        url = f"https://docs.googleapis.com/v1/documents/{urllib.parse.quote(doc_id, safe='')}"
        headers = {"Authorization": f"Bearer {token}", "User-Agent": "BlancAgent"}
        try:
            data = self.transport(url, "GET", headers, None)
        except Exception as exc:
            return f"Doc padh nahi paya, Lavish. ID aur token check karo. (error: {exc})"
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


# ---------------------------------------------------------------- X (Twitter)
def _percent_encode(value):
    return urllib.parse.quote(str(value), safe="~")


class XConnector:
    """X (Twitter) par post karna - OAuth 1.0a HMAC-SHA1 signing, stdlib se."""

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
            "X setup nahi hai, Lavish. .env file me chaar keys chahiye:\n"
            "  X_API_KEY=...\n"
            "  X_API_SECRET=...\n"
            "  X_ACCESS_TOKEN=...\n"
            "  X_ACCESS_SECRET=...\n"
            "Ye developer.x.com par app bana ke milti hain, aur app ki permission "
            "'Read and write' honi chahiye warna post nahi hoga. CONNECTORS.md me steps hain."
        )

    def status(self):
        if all(self._keys()):
            return "X taiyaar hai - post karne se pehle approval lagega."
        return self._setup_message()

    def oauth1_header(self, method, url, params=None, nonce=None, timestamp=None):
        """OAuth 1.0a Authorization header banao (HMAC-SHA1).

        params: signature me shamil hone wale query/form params ka dict.
        JSON body wale request (jaise tweet) me params khaali rakho.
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
        # URL me pehle se query ho to wo bhi signature me jati hai.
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
            return "Post khaali hai, Lavish - kuch likho pehle."
        if not _approved(self.gate, f"X par post karna hai:\n{text}"):
            return "Post nahi kiya gaya, Lavish - approval nahi mila."
        headers = {
            "Authorization": self.oauth1_header("POST", self.TWEETS_URL, {}),
            "Content-Type": "application/json",
            "User-Agent": "BlancAgent",
        }
        try:
            data = self.transport(self.TWEETS_URL, "POST", headers, {"text": text})
        except Exception as exc:
            return f"X par post nahi ho paya, Lavish. Keys aur app permission check karo. (error: {exc})"
        if isinstance(data, dict):
            tweet = data.get("data") or {}
            if tweet.get("id"):
                return f"Post ho gaya, Lavish! Tweet ID: {tweet['id']}"
            if data.get("errors") or data.get("title"):
                return f"X ne post mana kar diya, Lavish: {data}"
        return f"X se ajeeb jawab aaya, Lavish: {data}"
