#!/usr/bin/env python3
"""Blanc ke bug bounty tools - Lavish method.

Sirf Python standard library. Koi pip install nahi chahiye.

Lavish method ke pakke niyam jo yahan code me bandhe hain:
- Sirf Medium / High / Critical bug count hota hai. Low wala report
  banta hi nahi (generate_report ValueError dega).
- Government / IIT / academic (.ac.in) site kabhi test nahi hoti -
  owner ki likhit permission ke bina ye legal nahi hai.
- Shopify site bhi nahi (Shopify ka apna program hai, wahi use karo).
- Report chhoti, plain text, ek hi link (GitHub signature). Pehle
  report me credit nahi maangte, seedha bounty/reward, PayPal or crypto.
- Anti-spam: ALL CAPS subject nahi, spam shabd nahi, 1 se zyada link
  nahi, attachment ka zikr nahi.
- Recon me /.env aur /.git/HEAD ka content kabhi download nahi hota -
  sirf HEAD request se status dekha jata hai. Secret padhna/istemaal
  karna bilkul mana hai.
- Recon tabhi chalega jab confirmed_authorized=True ho, matlab owner ki
  permission ya program scope pakka hai.

Parent (blanc.py) wiring:
    import blanc_bugbounty as bb
    store = bb.BugBountyStore("workspace/bugbounty.db")
    if store.check_duplicate(domain): ...       # pehle report ho chuka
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
    """Target ko bare lowercase domain banao.

    'https://www.Example.COM:8443/path?x=1' -> 'example.com'
    """
    text = str(target or "").strip().lower()
    if not text:
        return ""
    if "://" in text:
        text = text.split("://", 1)[1]
    # userinfo hatao: user:pass@domain
    if "@" in text:
        text = text.rsplit("@", 1)[1]
    # path / query / fragment hatao
    for sep in ("/", "?", "#"):
        if sep in text:
            text = text.split(sep, 1)[0]
    # port hatao (IPv6 bracket wala case chhod kar)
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
    """Site test karna mana hai to Hinglish wajah, warna None."""
    domain = normalize_domain(target)
    if not domain:
        return "Bro, target khali hai - pehle sahi domain do."
    if (domain == "shopify.com" or domain.endswith(".shopify.com")
            or domain == "myshopify.com"
            or domain.endswith(".myshopify.com")):
        return ("Bro, ye Shopify site hai - Shopify wali site hum test "
                "nahi karte, unka apna bug bounty program hai wahi use karo.")
    parts = domain.split(".")
    if (domain.endswith(".gov") or domain.endswith(".gov.in")
            or domain.endswith(".nic.in") or "gov" in parts[:-1]):
        return ("Bro, ye government site hai - owner ki likhit permission "
                "ke bina test karna legal nahi hai, isiliye blocked hai.")
    if domain.endswith(".ac.in"):
        return ("Bro, ye IIT / academic institute ki site hai (.ac.in) - "
                "owner ki likhit permission ke bina test karna legal nahi "
                "hai, isiliye blocked hai.")
    return None


class BugBountyStore:
    """SQLite me reported sites aur hunt sessions ka hisaab.

    Duplicate report bhejna sabse badi galti hai - bhejne se pehle
    check_duplicate zaroor karo.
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
        """Report ki gayi site note karo. Nayi row ka id milta hai."""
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
        """Is domain par pehle report gaya hai to uski row (dict), warna None."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM reported_sites WHERE domain = ? "
                "ORDER BY id DESC LIMIT 1",
                (normalize_domain(domain),)).fetchone()
        return dict(row) if row is not None else None

    def list_reported(self, limit=50):
        """Haal ki reported sites, nayi pehle."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM reported_sites ORDER BY id DESC LIMIT ?",
                (int(limit),)).fetchall()
        return [dict(row) for row in rows]

    def log_hunt(self, target, checks, result, note=""):
        """Ek hunt session note karo. checks list bhi ho sakta hai."""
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
        """Haal ke hunt sessions, naye pehle."""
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
    """Poora URL diya ho to sirf path rakho, taaki report me ek hi link rahe."""
    text = _field_text(value)
    if "://" in text:
        parsed = urlparse(text)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        return path
    return text


def generate_report(fields):
    """Lavish method ki chhoti plain-text report banao.

    fields: vulnerability, severity (Medium/High/Critical), endpoint,
    what_happens, poc, impact, fix (str ya list).
    Low severity ya missing field par ValueError.
    Report me sirf ek link hoga - GitHub signature wala.
    """
    fields = fields or {}
    severity_raw = _field_text(fields.get("severity"))
    severity = severity_raw.capitalize()
    if severity not in SEVERITIES:
        raise ValueError(
            "Bro, severity '%s' chalegi nahi - sirf Medium, High ya "
            "Critical bug report hota hai, Low wala chhod do."
            % (severity_raw or "(khali)"))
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
            "Bro, report ke ye hisse khali hain: %s - pehle ye bharo."
            % ", ".join(missing))
    for key, val in values.items():
        if _LINK_RE.search(val):
            raise ValueError(
                "Bro, '%s' me link hai - report me sirf ek link chalega "
                "(GitHub signature). Endpoint path me likho, poora URL nahi."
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
    """'credit' shabd hai kya (credit card wala hisaab chhod kar)."""
    lowered = text.lower()
    for match in re.finditer(r"\bcredit\b", lowered):
        rest = lowered[match.end():].lstrip()
        if rest.startswith("card"):
            continue
        return True
    return False


def validate_report(text):
    """Report Lavish method par khari hai ya nahi. Issues ki list, khali = ok."""
    text = str(text or "")
    issues = []
    first_line = text.strip().splitlines()[0].strip() if text.strip() else ""
    if first_line != OPENING_LINE:
        issues.append(
            "Bro, report ki pehli line exact wali nahi hai: '%s'" % OPENING_LINE)
    severity_match = re.search(r"^Severity:\s*(\S+)", text, re.MULTILINE)
    if not severity_match:
        issues.append("Bro, Severity wali line missing hai.")
    elif severity_match.group(1).strip(".,").capitalize() not in SEVERITIES:
        issues.append(
            "Bro, severity Medium/High/Critical honi chahiye, "
            "'%s' nahi chalegi." % severity_match.group(1))
    if "bounty" not in text.lower():
        issues.append("Bro, bounty/reward maangne wali line missing hai.")
    if "paypal or crypto" not in text.lower():
        issues.append("Bro, 'PayPal or crypto' wali line missing hai - "
                      "dono option har baar likho.")
    if "Lavish Gangwar" not in text:
        issues.append("Bro, signature me 'Lavish Gangwar' missing hai.")
    if ("GitHub: " + GITHUB_URL) not in text:
        issues.append("Bro, signature me 'GitHub: %s' missing hai." % GITHUB_URL)
    links = _LINK_RE.findall(text)
    if len(links) > 1:
        issues.append(
            "Bro, report me %d link hain - sirf ek chalega (GitHub wala), "
            "baaki hatao warna spam me jayegi." % len(links))
    if _credit_ask_present(text):
        issues.append("Bro, pehle report me credit nahi maangte - "
                      "seedha bounty/reward maango.")
    if re.search(r"\beligible\b", text, re.IGNORECASE):
        issues.append("Bro, 'eligible' wala ghumaa-phira shabd hatao - "
                      "seedha bounty maango.")
    return issues


def anti_spam_check(subject, body):
    """Mail spam me na jaye, iske liye check. Issues ki list, khali = ok."""
    subject = str(subject or "")
    body = str(body or "")
    issues = []
    letters = [ch for ch in subject if ch.isalpha()]
    if len(letters) >= 4 and subject.upper() == subject and \
            any(ch.isupper() for ch in letters):
        issues.append("Bro, subject ALL CAPS me hai - normal case me likho, "
                      "warna spam filter pakdega.")
    combined = (subject + "\n" + body).lower()
    for word in SPAM_WORDS:
        if word in combined:
            issues.append("Bro, spam wala shabd '%s' hai - hata do." % word)
    links = _LINK_RE.findall(subject + "\n" + body)
    if len(links) > 1:
        issues.append("Bro, mail me %d link hain - sirf ek rakho "
                      "(GitHub signature)." % len(links))
    if re.search(r"\battach(ed|ment|ments)?\b", combined):
        issues.append("Bro, attachment ka zikr hai - pehle mail me "
                      "attachment mat bhejo, spam me jayegi.")
    return issues


def _default_fetcher(url, method):
    """HEAD request, sirf status + headers. Body kabhi download nahi hoti."""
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
    """Halka, safe recon - sirf HEAD status aur headers, koi content nahi.

    confirmed_authorized=True tabhi do jab owner ki permission ya program
    scope pakka ho. fetcher(url, method) -> (status, headers) injectable
    hai tests ke liye; method hamesha 'HEAD' jata hai.
    """
    domain = normalize_domain(target)
    reason = blocked_reason(domain)
    if reason:
        return "Recon blocked: " + reason
    if not confirmed_authorized:
        return ("Recon blocked: Bro, pehle pakka karo ki is site ko test "
                "karne ki permission / program scope hai, phir "
                "confirmed_authorized=True ke saath chalao. Bina permission "
                "test nahi hoga.")
    fetch = fetcher or _default_fetcher
    lines = ["Recon report: %s" % domain, ""]

    def check(path):
        """(status, headers) ya (None, error message)."""
        url = "https://%s%s" % (domain, path)
        try:
            status, headers = fetch(url, "HEAD")
            return int(status), (headers or {}), None
        except Exception as exc:
            return None, {}, str(exc)

    status, headers, error = check("/")
    if error is not None:
        lines.append("Homepage (HEAD /): check nahi hua (%s)" % error)
        lines.append("Security headers: check nahi hua (homepage hi nahi khula)")
    else:
        lines.append("Homepage (HEAD /): status %d" % status)
        present = {str(k).lower() for k in headers.keys()}
        missing = [h for h in SECURITY_HEADERS if h.lower() not in present]
        if missing:
            lines.append("Missing security headers: " + ", ".join(missing))
            lines.append("(Note bro: sirf missing headers Low hote hain, "
                         "in par akela report nahi banta.)")
        else:
            lines.append("Security headers: sab maujood hain.")
    for path, label in (("/robots.txt", "robots.txt"),
                        ("/.well-known/security.txt", "security.txt")):
        status, _headers, error = check(path)
        if error is not None:
            lines.append("%s: check nahi hua (%s)" % (label, error))
        else:
            lines.append("%s: status %d" % (label, status))
    for path in ("/.git/HEAD", "/.env"):
        status, _headers, error = check(path)
        if error is not None:
            lines.append("%s: check nahi hua (%s)" % (path, error))
        elif status == 200:
            lines.append(
                "WARNING: %s par status 200 mila - ye exposed ho sakta "
                "hai (redacted, content nahi dekha). Owner ko report karo, "
                "khud content mat kholo." % path)
        else:
            lines.append("%s: status %d (exposed nahi lagta)" % (path, status))
    lines.append("")
    lines.append("Note: /.env aur /.git/HEAD ka content download nahi kiya, "
                 "sirf HEAD status check kiya hai.")
    return "\n".join(lines)
