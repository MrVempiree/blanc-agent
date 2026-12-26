#!/usr/bin/env python3
"""Blanc bug bounty tools - the user's method.

Python standard library only. No pip install required.

The firm rules of the user's method, enforced here in code:
- Only Medium / High / Critical bugs count. A Low report is never
  generated (generate_report raises ValueError).
- Government / IIT / academic (.ac.in) sites are never tested -
  without the owner's written permission that is not legal.
- Shopify sites are also excluded (Shopify has its own program; use that).
- Reports are short, plain text, with exactly one link (the GitHub
  signature). The first report never asks for credit - it asks directly
  for a bounty/reward, via PayPal or crypto.
- Anti-spam: no ALL CAPS subject, no spam words, no more than 1 link,
  no mention of attachments.
- Recon never downloads the content of /.env or /.git/HEAD - it only
  checks the status with a HEAD request. Reading or using secrets is
  strictly prohibited.
- Recon runs only when confirmed_authorized=True, meaning the owner's
  permission or the program scope is confirmed.

Parent (blanc.py) wiring:
    import blanc_bugbounty as bb
    store = bb.BugBountyStore("workspace/bugbounty.db")
    if store.check_duplicate(domain): ...       # already reported earlier
    report = bb.generate_report({...})
    issues = bb.validate_report(report) + bb.anti_spam_check(subject, report)
    print(bb.recon(domain, confirmed_authorized=True))
"""
import json
import os
import re
import sqlite3
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlparse

SEVERITIES = ("Medium", "High", "Critical")
SECURITY_HEADERS = (
    "Strict-Transport-Security",
    "Content-Security-Policy",
    "X-Frame-Options",
    "X-Content-Type-Options",
)
OPENING_LINE = ("Hello team, I am an independent security researcher and "
                "I found a security vulnerability on your website")
GITHUB_URL = "https://github.com/MrVempiree"
SPAM_WORDS = ("free money", "urgent!!!", "winner")

_LINK_RE = re.compile(r"https?://[^\s]+|www\.[^\s]+", re.IGNORECASE)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_domain(target):
    """Normalize a target to a bare lowercase domain.

    'https://www.Example.COM:8443/path?x=1' -> 'example.com'
    """
    text = str(target or "").strip().lower()
    if not text:
        return ""
    if "://" in text:
        text = text.split("://", 1)[1]
    # strip userinfo: user:pass@domain
    if "@" in text:
        text = text.rsplit("@", 1)[1]
    # strip path / query / fragment
    for sep in ("/", "?", "#"):
        if sep in text:
            text = text.split(sep, 1)[0]
    # strip the port (except the IPv6 bracket case)
    if text.startswith("["):
        end = text.find("]")
        text = text[1:end] if end > 0 else text.strip("[]")
    elif ":" in text:
        text = text.split(":", 1)[0]
    text = text.strip().strip(".")
    if text.startswith("www."):
        text = text[4:]
    return text


def blocked_reason(target):
    """Reason testing this site is prohibited, or None if it is allowed."""
    domain = normalize_domain(target)
    if not domain:
        return "The target is empty - provide a valid domain first."
    if (domain == "shopify.com" or domain.endswith(".shopify.com")
            or domain == "myshopify.com"
            or domain.endswith(".myshopify.com")):
        return ("This is a Shopify site - we do not test Shopify sites; "
                "they have their own bug bounty program, so use that instead.")
    parts = domain.split(".")
    if (domain.endswith(".gov") or domain.endswith(".gov.in")
            or domain.endswith(".nic.in") or "gov" in parts[:-1]):
        return ("This is a government site - testing without the owner's written "
                "permission is not legal, so it is blocked.")
    if domain.endswith(".ac.in"):
        return ("This is an IIT / academic institute site (.ac.in) - testing "
                "without the owner's written permission is not legal, "
                "so it is blocked.")
    return None


class BugBountyStore:
    """SQLite record of reported sites and hunt sessions.

    Sending a duplicate report is the biggest mistake - always run
    check_duplicate before sending.
    """

    def __init__(self, db_path):
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(self.db_path))
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS reported_sites (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    contact TEXT DEFAULT '',
                    status TEXT DEFAULT 'reported',
                    bug_type TEXT DEFAULT '',
                    severity TEXT DEFAULT '',
                    note TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS hunt_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    target TEXT NOT NULL,
                    checks TEXT DEFAULT '',
                    result TEXT DEFAULT '',
                    note TEXT DEFAULT ''
                );
                """
            )
            self._conn.commit()

    def close(self):
        with self._lock:
            self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def add_reported(self, domain, contact="", status="reported",
                     bug_type="", severity="", note=""):
        """Record a reported site. Returns the new row id."""
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO reported_sites "
                "(ts, domain, contact, status, bug_type, severity, note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (_now(), normalize_domain(domain), str(contact or ""),
                 str(status or "reported"), str(bug_type or ""),
                 str(severity or ""), str(note or "")))
            self._conn.commit()
            return int(cursor.lastrowid)

    def check_duplicate(self, domain):
        """The existing report row (dict) for this domain, or None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM reported_sites WHERE domain = ? "
                "ORDER BY id DESC LIMIT 1",
                (normalize_domain(domain),)).fetchone()
        return dict(row) if row is not None else None

    def list_reported(self, limit=50):
        """Recently reported sites, newest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM reported_sites ORDER BY id DESC LIMIT ?",
                (int(limit),)).fetchall()
        return [dict(row) for row in rows]

    def log_hunt(self, target, checks, result, note=""):
        """Record a hunt session. checks may also be a list."""
        if isinstance(checks, (list, tuple)):
            checks_text = ", ".join(str(c) for c in checks)
        elif isinstance(checks, dict):
            checks_text = json.dumps(checks, ensure_ascii=False)
        else:
            checks_text = str(checks or "")
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO hunt_sessions (ts, target, checks, result, note) "
                "VALUES (?, ?, ?, ?, ?)",
                (_now(), normalize_domain(target), checks_text,
                 str(result or ""), str(note or "")))
            self._conn.commit()
            return int(cursor.lastrowid)

    def list_hunts(self, limit=20):
        """Recent hunt sessions, newest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM hunt_sessions ORDER BY id DESC LIMIT ?",
                (int(limit),)).fetchall()
        return [dict(row) for row in rows]


def _field_text(value):
    if isinstance(value, (list, tuple)):
        return "; ".join(str(v).strip() for v in value if str(v).strip())
    return str(value or "").strip()


def _endpoint_text(value):
    """If a full URL is given, keep only the path so the report has one link."""
    text = _field_text(value)
    if "://" in text:
        parsed = urlparse(text)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        return path
    return text


def generate_report(fields):
    """Generate a short plain-text report in the user's method style.

    fields: vulnerability, severity (Medium/High/Critical), endpoint,
    what_happens, poc, impact, fix (str or list).
    Raises ValueError for Low severity or a missing field.
    The report contains exactly one link - the GitHub signature.
    """
    fields = fields or {}
    severity_raw = _field_text(fields.get("severity"))
    severity = severity_raw.capitalize()
    if severity not in SEVERITIES:
        raise ValueError(
            "Severity '%s' is not accepted - only Medium, High, or "
            "Critical bugs are reported; drop Low findings."
            % (severity_raw or "(empty)"))
    values = {
        "vulnerability": _field_text(fields.get("vulnerability")),
        "endpoint": _endpoint_text(fields.get("endpoint")),
        "what_happens": _field_text(fields.get("what_happens")),
        "poc": _field_text(fields.get("poc")),
        "impact": _field_text(fields.get("impact")),
        "fix": _field_text(fields.get("fix")),
    }
    missing = [key for key, val in values.items() if not val]
    if missing:
        raise ValueError(
            "These report fields are empty: %s - fill them in first."
            % ", ".join(missing))
    for key, val in values.items():
        if _LINK_RE.search(val):
            raise ValueError(
                "'%s' contains a link - the report may contain only one link "
                "(the GitHub signature). Write the endpoint as a path, not a full URL."
                % key)
    lines = [
        OPENING_LINE,
        "",
        "Vulnerability: " + values["vulnerability"],
        "Severity: " + severity,
        "Endpoint: " + values["endpoint"],
        "What happens: " + values["what_happens"],
        "PoC: " + values["poc"],
        "Impact: " + values["impact"],
        "Suggested fix: " + values["fix"],
        "",
        "Please let me know about a bounty/reward for this report. "
        "I can accept payment via PayPal or crypto.",
        "",
        "Thank you,",
        "Lavish Gangwar",
        "GitHub: " + GITHUB_URL,
    ]
    return "\n".join(lines)


def _credit_ask_present(text):
    """Whether the word 'credit' appears (excluding 'credit card')."""
    lowered = text.lower()
    for match in re.finditer(r"\bcredit\b", lowered):
        rest = lowered[match.end():].lstrip()
        if rest.startswith("card"):
            continue
        return True
    return False


def validate_report(text):
    """Whether a report follows the user's method. List of issues; empty = ok."""
    text = str(text or "")
    issues = []
    first_line = text.strip().splitlines()[0].strip() if text.strip() else ""
    if first_line != OPENING_LINE:
        issues.append(
            "The first line of the report is not the exact required line: '%s'" % OPENING_LINE)
    severity_match = re.search(r"^Severity:\s*(\S+)", text, re.MULTILINE)
    if not severity_match:
        issues.append("The Severity line is missing.")
    elif severity_match.group(1).strip(".,").capitalize() not in SEVERITIES:
        issues.append(
            "Severity must be Medium/High/Critical; "
            "'%s' is not accepted." % severity_match.group(1))
    if "bounty" not in text.lower():
        issues.append("The line asking for a bounty/reward is missing.")
    if "paypal or crypto" not in text.lower():
        issues.append("The 'PayPal or crypto' line is missing - "
                      "include both options every time.")
    if "Lavish Gangwar" not in text:
        issues.append("'Lavish Gangwar' is missing from the signature.")
    if ("GitHub: " + GITHUB_URL) not in text:
        issues.append("'GitHub: %s' is missing from the signature." % GITHUB_URL)
    links = _LINK_RE.findall(text)
    if len(links) > 1:
        issues.append(
            "The report contains %d links - only one is allowed (the GitHub one); "
            "remove the rest or it may land in spam." % len(links))
    if _credit_ask_present(text):
        issues.append("Do not ask for credit in the first report - "
                      "ask directly for a bounty/reward.")
    if re.search(r"\beligible\b", text, re.IGNORECASE):
        issues.append("Remove the hedged word 'eligible' - "
                      "ask for a bounty directly.")
    return issues


def anti_spam_check(subject, body):
    """Checks to keep mail out of spam. List of issues; empty = ok."""
    subject = str(subject or "")
    body = str(body or "")
    issues = []
    letters = [ch for ch in subject if ch.isalpha()]
    if len(letters) >= 4 and subject.upper() == subject and \
            any(ch.isupper() for ch in letters):
        issues.append("The subject is in ALL CAPS - use normal case, "
                      "or the spam filter will catch it.")
    combined = (subject + "\n" + body).lower()
    for word in SPAM_WORDS:
        if word in combined:
            issues.append("The spam word '%s' is present - remove it." % word)
    links = _LINK_RE.findall(subject + "\n" + body)
    if len(links) > 1:
        issues.append("The mail contains %d links - keep only one "
                      "(GitHub signature)." % len(links))
    if re.search(r"\battach(ed|ment|ments)?\b", combined):
        issues.append("An attachment is mentioned - do not send attachments "
                      "in the first mail or it may land in spam.")
    return issues


def _default_fetcher(url, method):
    """HEAD request, status + headers only. The body is never downloaded."""
    request = urllib.request.Request(
        url, method=method,
        headers={"User-Agent": "Blanc security research (responsible disclosure)"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return int(response.status), dict(response.headers.items())
    except urllib.error.HTTPError as exc:
        headers = dict(exc.headers.items()) if exc.headers else {}
        return int(exc.code), headers


def recon(target, confirmed_authorized=False, fetcher=None):
    """Light, safe recon - HEAD status and headers only, no content.

    Pass confirmed_authorized=True only when the owner's permission or the
    program scope is confirmed. fetcher(url, method) -> (status, headers)
    is injectable for tests; the method is always 'HEAD'.
    """
    domain = normalize_domain(target)
    reason = blocked_reason(domain)
    if reason:
        return "Recon blocked: " + reason
    if not confirmed_authorized:
        return ("Recon blocked: first confirm that you have permission / program "
                "scope to test this site, then run it with "
                "confirmed_authorized=True. Without permission, "
                "no testing will be done.")
    fetch = fetcher or _default_fetcher
    lines = ["Recon report: %s" % domain, ""]

    def check(path):
        """(status, headers) or (None, error message)."""
        url = "https://%s%s" % (domain, path)
        try:
            status, headers = fetch(url, "HEAD")
            return int(status), (headers or {}), None
        except Exception as exc:
            return None, {}, str(exc)

    status, headers, error = check("/")
    if error is not None:
        lines.append("Homepage (HEAD /): not checked (%s)" % error)
        lines.append("Security headers: not checked (the homepage did not open)")
    else:
        lines.append("Homepage (HEAD /): status %d" % status)
        present = {str(k).lower() for k in headers.keys()}
        missing = [h for h in SECURITY_HEADERS if h.lower() not in present]
        if missing:
            lines.append("Missing security headers: " + ", ".join(missing))
            lines.append("(Note: missing headers alone are Low severity; "
                         "they do not justify a report on their own.)")
        else:
            lines.append("Security headers: all present.")
    for path, label in (("/robots.txt", "robots.txt"),
                        ("/.well-known/security.txt", "security.txt")):
        status, _headers, error = check(path)
        if error is not None:
            lines.append("%s: not checked (%s)" % (label, error))
        else:
            lines.append("%s: status %d" % (label, status))
    for path in ("/.git/HEAD", "/.env"):
        status, _headers, error = check(path)
        if error is not None:
            lines.append("%s: not checked (%s)" % (path, error))
        elif status == 200:
            lines.append(
                "WARNING: %s returned status 200 - it may be exposed "
                "(redacted; content not viewed). Report it to the owner; "
                "do not open the content yourself." % path)
        else:
            lines.append("%s: status %d (does not appear exposed)" % (path, status))
    lines.append("")
    lines.append("Note: the content of /.env and /.git/HEAD was not downloaded; "
                 "only the HEAD status was checked.")
    return "\n".join(lines)
