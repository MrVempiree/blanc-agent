"""Guarded self-healing for terminal Blanc.

Health check + safe auto-fixes + audit log. Code self-patch is guarded:
backup first, patch, run tests, apply only if tests pass, rollback on
failure. A patch that removes safety/secret/approval text is rejected.
Toggle: BLANC_SELFHEAL=0 disables. Default on.
"""
import importlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PROTECTED_WORDS = ("hard block", "approval gate", "never show an api key",
                   "paper trading only", "without written permission")


def enabled(env=None):
    env = env if env is not None else os.environ
    return str(env.get("BLANC_SELFHEAL", "1")).strip() not in ("0", "false", "no")


def _audit(base_dir, entry):
    log_dir = Path(base_dir) / "workspace" / "selfheal"
    log_dir.mkdir(parents=True, exist_ok=True)
    entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
    with open(log_dir / "audit.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def health_check(base_dir=None, checks=None):
    base = Path(base_dir or BASE_DIR)
    results = []
    results.append({"check": "python", "ok": sys.version_info >= (3, 9),
                    "detail": sys.version.split()[0]})
    ws = base / "workspace"
    try:
        ws.mkdir(parents=True, exist_ok=True)
        results.append({"check": "workspace", "ok": ws.is_dir(), "detail": str(ws)})
    except Exception as exc:
        results.append({"check": "workspace", "ok": False, "detail": str(exc)})
    results.append({"check": "env_file", "ok": (base / ".env").exists(),
                    "detail": ".env present" if (base / ".env").exists()
                              else "no .env yet - run: python blanc.py --setup"})
    for mod in ("blanc", "blanc_terminal", "blanc_gate", "blanc_specialists"):
        try:
            importlib.import_module(mod)
            results.append({"check": f"module:{mod}", "ok": True, "detail": "imports"})
        except Exception as exc:
            results.append({"check": f"module:{mod}", "ok": False, "detail": str(exc)[:160]})
    for name, fn in (checks or {}).items():
        try:
            ok, detail = fn()
            results.append({"check": name, "ok": bool(ok), "detail": str(detail)[:160]})
        except Exception as exc:
            results.append({"check": name, "ok": False, "detail": str(exc)[:160]})
    passed = sum(1 for r in results if r["ok"])
    return {"score": f"{passed}/{len(results)}", "results": results,
            "healthy": passed == len(results)}


def run_on_settings_save(base_dir=None, env=None):
    if not enabled(env):
        return {"skipped": True, "reason": "BLANC_SELFHEAL=0"}
    report = health_check(base_dir)
    _audit(base_dir or BASE_DIR, {"event": "health_check", "score": report["score"]})
    return report


def guarded_patch(rel_path, new_content, base_dir=None, test_cmd=None):
    """Backup -> write -> test -> keep or rollback. Protected text cannot go."""
    base = Path(base_dir or BASE_DIR)
    target = (base / rel_path).resolve()
    if base.resolve() not in target.parents and target != base.resolve():
        return {"ok": False, "reason": "Path outside project rejected."}
    old = target.read_text(encoding="utf-8", errors="ignore") if target.exists() else ""
    for word in PROTECTED_WORDS:
        if word in old.lower() and word not in str(new_content).lower():
            return {"ok": False,
                    "reason": f"Patch rejected: it removes protected safety text ({word})."}
    backup_dir = base / "workspace" / "selfheal" / f"backup-{int(time.time())}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    if target.exists():
        shutil.copy2(target, backup_dir / target.name)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(new_content, encoding="utf-8")
    cmd = test_cmd or [sys.executable, "-m", "py_compile", str(target)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=str(base))
        passed = proc.returncode == 0
        detail = (proc.stdout + proc.stderr).strip()[:400]
    except Exception as exc:
        passed, detail = False, str(exc)
    if not passed:
        if (backup_dir / target.name).exists():
            shutil.copy2(backup_dir / target.name, target)
        elif target.exists():
            target.unlink()
        _audit(base, {"event": "patch_rollback", "file": rel_path, "detail": detail})
        return {"ok": False, "reason": "Tests failed, rolled back.", "detail": detail}
    _audit(base, {"event": "patch_applied", "file": rel_path, "backup": str(backup_dir)})
    return {"ok": True, "reason": "Patch applied, tests passed.", "backup": str(backup_dir)}


def daily_research(base_dir=None):
    base = Path(base_dir or BASE_DIR)
    report = health_check(base)
    out_dir = base / "workspace" / "selfheal"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"research-{time.strftime('%Y-%m-%d')}.md"
    lines = [f"# Blanc daily self-research - {time.strftime('%Y-%m-%d')}",
             f"\nHealth score: {report['score']}\n", "## Fix first"]
    bad = [r for r in report["results"] if not r["ok"]]
    lines += [f"- {r['check']}: {r['detail']}" for r in bad] or ["- Nothing broken."]
    lines += ["\n## Suggestions",
              "- Add: keep model list fresh with /models.",
              "- Upgrade: review slow/failed provider calls in the audit log.",
              "- Remove: stale sessions older than 30 days (manual, approval first)."]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(out)
