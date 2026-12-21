#!/usr/bin/env python3
"""Blanc doctor - setup sahi hai ya nahi, ek nazar me bata deta hai.

Usage (parent wiring):
    import blanc_doctor
    checks = blanc_doctor.doctor(env, BASE_DIR)   # env = load_env() ke baad ka dict
    print(blanc_doctor.format_report(checks))

Ya seedha terminal se:
    python blanc_doctor.py

SECURITY: Ye module kabhi bhi kisi key/token/password ki VALUE nahi dikhata.
Sirf itna batata hai ki cheez configured hai ya nahi, aur missing hai to
kis naam ki line .env me daalni hai. Naam batana safe hai, value nahi.
"""
import importlib.util
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

# (display naam, zaroori env naam ki list) - sab bhare hon tabhi configured.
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

# Google OAuth client ke naam dono style me chal sakte hain.
OAUTH_CLIENT_NAMES = [
    ["GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET"],
    ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"],
]

OPTIONAL_DEPS = [
    ("playwright", "browser automation ke liye"),
    ("edge_tts", "achhi awaaz / voice reply ke liye"),
    ("reportlab", "PDF banane ke liye"),
]


def _has(env, name):
    return bool(str((env or {}).get(name, "") or "").strip())


def _configured_check(env, label, names, kind):
    missing = [n for n in names if not _has(env, n)]
    if not missing:
        return (f"{kind}: {label}", True, "configured hai bro, ready hai.")
    return (
        f"{kind}: {label}",
        False,
        "configured nahi hai. .env me ye line daalo: " + ", ".join(missing)
        + " (value khud daalna, kisi ko bhejna mat).",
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
                "workspace folder me file ban aur mit sakti hai, sab theek hai.")
    except Exception as exc:
        return ("Workspace folder", False,
                f"workspace folder me likh nahi pa raha ({type(exc).__name__}). "
                "Folder ki permission check karo bro.")


def _db_check(base_dir):
    db_path = Path(base_dir) / "blanc_memory.db"
    if not db_path.exists():
        # Abhi db nahi bani - parent folder likhne layak hai to pehle run par ban jayegi.
        if os.access(str(base_dir), os.W_OK):
            return ("Memory database (SQLite)", True,
                    "db abhi nahi bani hai, pehle run par khud ban jayegi.")
        return ("Memory database (SQLite)", False,
                "db nahi hai aur folder me likhne ki permission bhi nahi hai bro.")
    try:
        conn = sqlite3.connect(str(db_path))
        try:
            # TEMP table connection ke saath hi mit jati hai, asli data ko haath nahi lagta.
            conn.execute("CREATE TEMP TABLE _blanc_doctor_check(x INTEGER)")
            conn.execute("INSERT INTO _blanc_doctor_check VALUES(1)")
            conn.execute("DROP TABLE _blanc_doctor_check")
        finally:
            conn.close()
        return ("Memory database (SQLite)", True,
                "db khul rahi hai aur usme likha bhi ja sakta hai.")
    except Exception as exc:
        return ("Memory database (SQLite)", False,
                f"db khul/likh nahi rahi ({type(exc).__name__}). "
                "File band karke dobara try karo, ya backup se restore karo bro.")


def _catalog_checks(env, base_dir):
    """Connectors catalog ki haalat: counts + chal rahe connectors ke naam.

    Sirf naam aur ginti aati hai — kisi secret ki value kabhi nahi.
    Catalog module missing ho to saaf bol do, crash kabhi nahi.
    """
    try:
        import blanc_catalog
    except Exception:
        return [(
            "Connectors catalog", False,
            "catalog module nahi mila bro — Connectors page ki poori list "
            "nahi dikhegi. blanc_catalog.py file Blanc ke folder me rakho.",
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
            f"catalog summary nahi mili bro ({type(exc).__name__}). "
            "Connectors page kholkar dekho, wahan status dikhega.",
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
                    label += " (band hai)"
                if label:
                    names.append(label)
    total = counts.get("total", len(names))
    detail = (
        f"kul {total} connectors — ready {counts.get('ready', 0)} "
        f"(bina key wale), configured {counts.get('configured', 0)}, "
        f"setup baki {counts.get('not_configured', 0)}. "
    )
    detail += ("Chal rahe hain: " + ", ".join(names) + ". ") if names else \
        "Abhi koi connector chal nahi raha bro. "
    detail += ("Naya jodna hai to web app ke Connectors page par jaao — "
               "wahi fields bharne hain, secret chat me kabhi mat bhejna.")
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
        (f"{len(custom_names)} custom connector bane hain: "
         + ", ".join(custom_names) + ". Secret masked hi rehta hai.")
        if custom_names else
        "abhi koi custom connector nahi bana bro. Apni API jodni hai to "
        "Connectors page ke Custom Connector builder se banao.",
    ))
    return checks


def doctor(env, base_dir):
    """Saare checks chalao. Return: list of (name, ok, detail_hinglish).

    env: dict (load_env() ke baad wala, ya dict(os.environ)).
    base_dir: Blanc ka folder (jahan blanc.py aur .env hain).
    Kisi bhi detail me secret ki value kabhi nahi aati.
    """
    env = env or {}
    base_dir = Path(base_dir) if base_dir else Path.cwd()
    checks = []

    version = sys.version_info
    checks.append((
        "Python version",
        version >= (3, 9),
        f"Python {version.major}.{version.minor}.{version.micro} chal raha hai"
        + (" - theek hai bro." if version >= (3, 9)
           else " - purana hai bro, python.org se naya wala install karo (3.9 ya upar)."),
    ))

    env_file = base_dir / ".env"
    checks.append((
        ".env file",
        env_file.is_file(),
        ".env file mil gayi, keys wahi se aayengi." if env_file.is_file()
        else ".env file nahi mili bro. .env.example ko copy karke naam .env rakho "
             "aur apni key usme daalo (setup.bat ye khud kar deta hai).",
    ))

    for label, names in PROVIDERS:
        checks.append(_configured_check(env, label, names, "Provider"))

    any_provider = any(all(_has(env, n) for n in names) for _, names in PROVIDERS)
    checks.append((
        "Kam se kam ek AI provider",
        any_provider,
        "ek ya zyada provider ready hai, Blanc soch sakega." if any_provider
        else "koi provider ready nahi hai bro - bina key Blanc jawab nahi de payega. "
             "Gemini ya Groq ki free key .env me daalo.",
    ))

    for module, kaam in OPTIONAL_DEPS:
        present = importlib.util.find_spec(module) is not None
        checks.append((
            f"Optional: {module}",
            present,
            f"installed hai, {kaam} ready hai." if present
            else f"installed nahi hai ({kaam} chahiye hota hai). "
                 "Ye optional hai bro, bina iske bhi Blanc chalega. "
                 "Chahiye ho to setup.bat dobara chalao ya pip se install karo.",
        ))

    for label, names in CONNECTORS:
        checks.append(_configured_check(env, label, names, "Connector"))

    oauth_ok = any(all(_has(env, n) for n in names) for names in OAUTH_CLIENT_NAMES)
    checks.append((
        "Connector: Google OAuth client",
        oauth_ok,
        "configured hai bro, ready hai." if oauth_ok
        else "configured nahi hai. .env me GOOGLE_CLIENT_ID aur "
             "GOOGLE_CLIENT_SECRET daalo (Google Cloud Console se milenge, "
             "setup CONNECTORS.md me hai). "
             "Ye sirf Drive/Calendar ke asal API access ke liye hai, optional hai.",
    ))

    full = str((env or {}).get("BLANC_FULL_PERMISSION", "") or "").strip().lower() \
        in ("1", "true", "yes", "on", "haan")
    checks.append((
        "Full Permission Mode",
        not full,
        "ON hai bro — sensitive kaam bina poochhe auto-approve hoga aur "
        "workspace/audit_log.jsonl me likha jayega. Hard lines (disk "
        "format/wipe, govt/IIT, Shopify, real trading, secret bahar "
        "bhejna) phir bhi blocked rahengi. Band karna hai to web app "
        "Settings se toggle off karo."
        if full else
        "band hai (default, surakshit) — sensitive kaam pehle approval "
        "mangega. Chalu karna hai to web app Settings me toggle hai.",
    ))

    checks.append((
        "Voice Call (web app)",
        True,
        "browser ki awaaz se bina key ke chalegi bro — web app ka Voice "
        "Call panel kholo, Chrome/Edge me mic permission do. Phone/LAN "
        "par mic ke liye HTTPS lagega (localhost par chalega).",
    ))
    whisper_ok = _has(env, "WHISPER_API_KEY") or _has(env, "OPENAI_API_KEY")
    checks.append((
        "Voice note sunna (Whisper)",
        whisper_ok,
        "configured hai bro — Telegram/WhatsApp voice note samajh aayega."
        if whisper_ok else
        "configured nahi hai. .env me WHISPER_API_KEY daalo (ya "
        "OPENAI_API_KEY chalegi) tab bot voice note sunega; bina iske "
        "bot text bhejne ko bolega. Voice call iske bina bhi chalegi.",
    ))

    checks.extend(_catalog_checks(env, base_dir))

    checks.append(_workspace_check(base_dir))
    checks.append(_db_check(base_dir))
    return checks


def format_report(checks):
    """Checks ko Hinglish report me badlo. [OK] = sahi, [--] = dhyaan do."""
    lines = ["Blanc doctor report bro:", ""]
    ok_count = 0
    for name, ok, detail in checks:
        mark = "[OK]" if ok else "[--]"
        if ok:
            ok_count += 1
        lines.append(f"{mark} {name}: {detail}")
    lines.append("")
    lines.append(f"Total: {ok_count}/{len(checks)} checks pass.")
    lines.append("Note: kuch checks optional hain (connector/optional wale) - "
                 "wo na hon to bhi Blanc ka core kaam chalega. "
                 "Asli zaroori hai: Python, .env, aur kam se kam ek AI provider.")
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
