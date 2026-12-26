#!/usr/bin/env python3
"""Blanc doctor - shows at a glance whether the setup is correct.

Usage (parent wiring):
    import blanc_doctor
    checks = blanc_doctor.doctor(env, BASE_DIR)   # env = the dict after load_env()
    print(blanc_doctor.format_report(checks))

Or directly from the terminal:
    python blanc_doctor.py

SECURITY: This module never shows the VALUE of any key, token, or password.
It only reports whether something is configured and, if it is missing,
which named line to add to .env. Showing names is safe; values are not.
"""
import importlib.util
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

# (display name, list of required env names) - configured only if all are set.
PROVIDERS = [
    ("Gemini", ["GEMINI_API_KEY"]),
    ("Groq", ["GROQ_API_KEY"]),
    ("OpenRouter", ["OPENROUTER_API_KEY"]),
    ("OpenAI", ["OPENAI_API_KEY"]),
    ("Custom provider", ["CUSTOM_BASE_URL", "CUSTOM_API_KEY", "CUSTOM_MODEL"]),
    ("Custom provider 2", ["CUSTOM2_BASE_URL", "CUSTOM2_API_KEY", "CUSTOM2_MODEL"]),
    ("Custom provider 3", ["CUSTOM3_BASE_URL", "CUSTOM3_API_KEY", "CUSTOM3_MODEL"]),
]

CONNECTORS = [
    ("Gmail", ["GMAIL_ADDRESS", "GMAIL_APP_PASSWORD"]),
    ("GitHub", ["GITHUB_TOKEN"]),
    ("Google Calendar (ICS)", ["GOOGLE_CALENDAR_ICS_URL"]),
    ("Google Drive/Docs", ["GOOGLE_OAUTH_TOKEN"]),
    ("X (Twitter)", ["X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET"]),
    ("Telegram bot", ["TELEGRAM_BOT_TOKEN", "TELEGRAM_ALLOWED_USER_ID"]),
    ("WhatsApp bot (official Cloud API)", ["WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID",
     "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_ALLOWED_NUMBERS"]),
]

# Google OAuth client names are accepted in either style.
OAUTH_CLIENT_NAMES = [
    ["GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET"],
    ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"],
]

OPTIONAL_DEPS = [
    ("playwright", "for browser automation"),
    ("edge_tts", "for high-quality voice replies"),
    ("reportlab", "for creating PDFs"),
]


def _has(env, name):
    return bool(str((env or {}).get(name, "") or "").strip())


def _configured_check(env, label, names, kind):
    missing = [n for n in names if not _has(env, n)]
    if not missing:
        return (f"{kind}: {label}", True, "configured and ready.")
    return (
        f"{kind}: {label}",
        False,
        "not configured. Add this line to .env: " + ", ".join(missing)
        + " (enter the value yourself; do not send it to anyone).",
    )


def _workspace_check(base_dir):
    workspace = Path(base_dir) / "workspace"
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(workspace), prefix=".doctor-", suffix=".tmp")
        try:
            os.write(fd, b"ok")
        finally:
            os.close(fd)
            os.unlink(tmp)
        return ("Workspace folder", True,
                "files can be created and deleted in the workspace folder; all good.")
    except Exception as exc:
        return ("Workspace folder", False,
                f"cannot write to the workspace folder ({type(exc).__name__}). "
                "Check the folder permissions.")


def _db_check(base_dir):
    db_path = Path(base_dir) / "blanc_memory.db"
    if not db_path.exists():
        # The DB does not exist yet - if the parent folder is writable, the first run creates it.
        if os.access(str(base_dir), os.W_OK):
            return ("Memory database (SQLite)", True,
                    "the database has not been created yet; it will be created on the first run.")
        return ("Memory database (SQLite)", False,
                "the database does not exist and the folder is not writable either.")
    try:
        conn = sqlite3.connect(str(db_path))
        try:
            # The TEMP table is dropped with the connection; real data is untouched.
            conn.execute("CREATE TEMP TABLE _blanc_doctor_check(x INTEGER)")
            conn.execute("INSERT INTO _blanc_doctor_check VALUES(1)")
            conn.execute("DROP TABLE _blanc_doctor_check")
        finally:
            conn.close()
        return ("Memory database (SQLite)", True,
                "the database opens and is writable.")
    except Exception as exc:
        return ("Memory database (SQLite)", False,
                f"the database cannot be opened or written to ({type(exc).__name__}). "
                "Close the file and try again, or restore from a backup.")


def _catalog_checks(env, base_dir):
    """Connectors catalog status: counts plus the names of active connectors.

    Only names and counts are reported — never any secret value.
    If the catalog module is missing, say so clearly; never crash.
    """
    try:
        import blanc_catalog
    except Exception:
        return [(
            "Connectors catalog", False,
            "catalog module not found — the full list on the Connectors page "
            "will not be shown. Place the blanc_catalog.py file in the Blanc folder.",
        )]
    store_path = Path(base_dir) / "custom_connectors.json"
    try:
        summary = blanc_catalog.connector_status_summary(
            env, custom_store_path=str(store_path))
    except TypeError:
        summary = blanc_catalog.connector_status_summary(env)
    except Exception as exc:
        return [(
            "Connectors catalog", False,
            f"could not get the catalog summary ({type(exc).__name__}). "
            "Open the Connectors page to see the status there.",
        )]
    counts = {}
    names = []
    if isinstance(summary, dict):
        counts = summary.get("counts") or {}
        for item in summary.get("connectors") or []:
            if isinstance(item, dict) and item.get("status") in (
                    "configured", "ready"):
                label = str(item.get("name") or item.get("id") or "")
                if item.get("enabled") is False:
                    label += " (disabled)"
                if label:
                    names.append(label)
    total = counts.get("total", len(names))
    detail = (
        f"{total} connectors in total — ready {counts.get('ready', 0)} "
        f"(no key needed), configured {counts.get('configured', 0)}, "
        f"setup pending {counts.get('not_configured', 0)}. "
    )
    detail += ("Active: " + ", ".join(names) + ". ") if names else \
        "No connector is active yet. "
    detail += ("To add a new one, go to the Connectors page in the web app — "
               "fill in the fields there; never send a secret in chat.")
    checks = [("Connectors catalog", True, detail)]
    try:
        customs = blanc_catalog.list_custom_connectors(str(store_path)) or []
    except Exception:
        customs = []
    custom_names = [str(c.get("name") or c.get("id"))
                    for c in customs if isinstance(c, dict)]
    checks.append((
        "Custom connectors",
        True,
        (f"{len(custom_names)} custom connector(s) created: "
         + ", ".join(custom_names) + ". Secrets always stay masked.")
        if custom_names else
        "no custom connector has been created yet. To connect your own API, "
        "use the Custom Connector builder on the Connectors page.",
    ))
    return checks


def doctor(env, base_dir):
    """Run all checks. Returns a list of (name, ok, detail).

    env: dict (after load_env(), or dict(os.environ)).
    base_dir: the Blanc folder (where blanc.py and .env live).
    No detail ever contains a secret value.
    """
    env = env or {}
    base_dir = Path(base_dir) if base_dir else Path.cwd()
    checks = []

    version = sys.version_info
    checks.append((
        "Python version",
        version >= (3, 9),
        f"Python {version.major}.{version.minor}.{version.micro} is running"
        + (" - OK." if version >= (3, 9)
           else " - this is outdated; install a newer version from python.org (3.9 or above)."),
    ))

    env_file = base_dir / ".env"
    checks.append((
        ".env file",
        env_file.is_file(),
        ".env file found; keys will be loaded from it." if env_file.is_file()
        else ".env file not found. Copy .env.example, rename it to .env, "
             "and add your key to it (setup.bat does this automatically).",
    ))

    for label, names in PROVIDERS:
        checks.append(_configured_check(env, label, names, "Provider"))

    any_provider = any(all(_has(env, n) for n in names) for _, names in PROVIDERS)
    checks.append((
        "At least one AI provider",
        any_provider,
        "one or more providers are ready; Blanc can respond." if any_provider
        else "no provider is ready - without a key, Blanc cannot respond. "
             "Add a free Gemini or Groq key to .env.",
    ))

    for module, purpose in OPTIONAL_DEPS:
        present = importlib.util.find_spec(module) is not None
        checks.append((
            f"Optional: {module}",
            present,
            f"installed; ready {purpose}." if present
            else f"not installed (needed {purpose}). "
                 "This is optional; Blanc works without it. "
                 "If you need it, run setup.bat again or install it with pip.",
        ))

    for label, names in CONNECTORS:
        checks.append(_configured_check(env, label, names, "Connector"))

    oauth_ok = any(all(_has(env, n) for n in names) for names in OAUTH_CLIENT_NAMES)
    checks.append((
        "Connector: Google OAuth client",
        oauth_ok,
        "configured and ready." if oauth_ok
        else "not configured. Add GOOGLE_CLIENT_ID and "
             "GOOGLE_CLIENT_SECRET to .env (available from Google Cloud Console; "
             "setup is documented in CONNECTORS.md). "
             "This is only for real Drive/Calendar API access and is optional.",
    ))

    full = str((env or {}).get("BLANC_FULL_PERMISSION", "") or "").strip().lower() \
        in ("1", "true", "yes", "on", "haan")
    checks.append((
        "Full Permission Mode",
        not full,
        "ON — sensitive actions will be auto-approved without asking and "
        "logged to workspace/audit_log.jsonl. Hard limits (disk "
        "format/wipe, government/IIT, Shopify, real trading, sending secrets "
        "out) remain blocked. To turn it off, use the toggle in the web app "
        "Settings."
        if full else
        "off (default, safe) — sensitive actions ask for approval first. "
        "To enable it, use the toggle in the web app Settings.",
    ))

    checks.append((
        "Voice Call (web app)",
        True,
        "works with the browser voice, no key needed — open the Voice "
        "Call panel in the web app and allow microphone access in Chrome/Edge. "
        "Microphone access over phone/LAN requires HTTPS (localhost works).",
    ))
    whisper_ok = _has(env, "WHISPER_API_KEY") or _has(env, "OPENAI_API_KEY")
    checks.append((
        "Voice note transcription (Whisper)",
        whisper_ok,
        "configured — Telegram/WhatsApp voice notes will be understood."
        if whisper_ok else
        "not configured. Add WHISPER_API_KEY to .env (or "
        "OPENAI_API_KEY also works) so the bot can transcribe voice notes; without it, "
        "the bot will ask for text instead. Voice calls still work without it.",
    ))

    checks.extend(_catalog_checks(env, base_dir))

    checks.append(_workspace_check(base_dir))
    checks.append(_db_check(base_dir))
    return checks


def format_report(checks):
    """Format checks as a report. [OK] = fine, [--] = needs attention."""
    lines = ["Blanc doctor report:", ""]
    ok_count = 0
    for name, ok, detail in checks:
        mark = "[OK]" if ok else "[--]"
        if ok:
            ok_count += 1
        lines.append(f"{mark} {name}: {detail}")
    lines.append("")
    lines.append(f"Total: {ok_count}/{len(checks)} checks pass.")
    lines.append("Note: some checks are optional (connector/optional ones) - "
                 "Blanc core features work even without them. "
                 "The essentials are: Python, .env, and at least one AI provider.")
    return "\n".join(lines)


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    try:
        import blanc
        blanc.load_env()
        base = blanc.BASE_DIR
    except Exception:
        pass
    print(format_report(doctor(dict(os.environ), base)))
