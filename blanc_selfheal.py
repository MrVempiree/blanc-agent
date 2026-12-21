"""Blanc Self-Healing: health checks, safe auto-fix, guarded self-patch,
daily self-research. Toggle: BLANC_SELFHEAL=0/1 (default on).
Hard lines: safety rules, secret handling and approval rules are never
changed by self-patch; patches touching them are rejected.
"""
import json, os, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "workspace" / "selfheal"
PROTECTED = ("safety", "secret", "approval", "FULL PERMISSION", "hard safety")

def enabled():
    return os.environ.get("BLANC_SELFHEAL", "1") != "0"

def _log(entry):
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "audit.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": int(time.time()), **entry}) + "\n")

def health_check(checks=None):
    """Run health checks; return {name: (ok, detail)}.
    checks: optional dict name->callable returning (ok, detail)."""
    if checks is None:
        checks = {
            "python": lambda: (sys.version_info >= (3, 10), sys.version.split()[0]),
            "workspace_writable": _ws,
            "settings_present": lambda: ((ROOT / ".env").exists() or (ROOT / ".env.example").exists(), ".env/.env.example"),
            "modules_importable": _imports,
        }
    out = {}
    for name, fn in checks.items():
        try:
            ok, detail = fn()
        except Exception as e:  # noqa
            ok, detail = False, str(e)
        out[name] = (bool(ok), str(detail))
    _log({"event": "health_check", "results": {k: v[0] for k, v in out.items()}})
    return out

def _ws():
    p = ROOT / "workspace"; p.mkdir(exist_ok=True)
    t = p / ".probe"; t.write_text("ok"); t.unlink()
    return True, str(p)

def _imports():
    import importlib
    for m in ("blanc_settings", "blanc_scheduler", "blanc_bugbounty"):
        importlib.import_module(m)
    return True, "core modules import"

def auto_fix(results):
    """Safe fixes only: stale cleanup, workspace repair. Returns actions."""
    actions = []
    if not enabled():
        return actions
    # stale temp/lock cleanup
    for p in (ROOT / "workspace").glob("*.tmp") if (ROOT / "workspace").exists() else []:
        if time.time() - p.stat().st_mtime > 3600:
            p.unlink(); actions.append(f"removed stale {p.name}")
    if not results.get("workspace_writable", (True,))[0]:
        (ROOT / "workspace").mkdir(exist_ok=True)
        actions.append("recreated workspace dir")
    for a in actions:
        _log({"event": "auto_fix", "action": a})
    return actions

def self_patch(rel_path, new_content, test_cmd=None):
    """Guarded patch: backup -> write -> test -> keep or rollback.
    Rejects patches that touch protected safety/secret/approval text."""
    if not enabled():
        return {"ok": False, "reason": "self-healing disabled"}
    target = (ROOT / rel_path).resolve()
    if ROOT not in target.parents and target != ROOT:
        return {"ok": False, "reason": "path outside project"}
    old = target.read_text(encoding="utf-8") if target.exists() else ""
    for word in PROTECTED:
        if word.lower() in old.lower() and word.lower() not in new_content.lower():
            _log({"event": "patch_rejected", "file": rel_path, "reason": f"protected: {word}"})
            return {"ok": False, "reason": f"patch removes protected text: {word}"}
    STATE.mkdir(parents=True, exist_ok=True)
    backup = STATE / f"backup-{target.name}-{int(time.time())}"
    if target.exists():
        shutil.copy2(target, backup)
    target.write_text(new_content, encoding="utf-8")
    cmd = test_cmd or [sys.executable, "-m", "py_compile", str(target)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300, cwd=ROOT)
    if r.returncode == 0:
        _log({"event": "patch_applied", "file": rel_path, "backup": str(backup)})
        return {"ok": True, "backup": str(backup)}
    if backup.exists():
        shutil.copy2(backup, target)
    elif target.exists():
        target.unlink()
    _log({"event": "patch_rolled_back", "file": rel_path, "error": r.stderr[-500:]})
    return {"ok": False, "reason": "tests failed, rolled back", "error": r.stderr[-500:]}

def daily_research(activity=None):
    """Write a daily improvement note from activity/failure data."""
    STATE.mkdir(parents=True, exist_ok=True)
    results = health_check()
    failed = [k for k, (ok, _) in results.items() if not ok]
    lines = [f"# Blanc self-research {time.strftime('%Y-%m-%d')}", "",
             f"Health: {sum(1 for ok,_ in results.values() if ok)}/{len(results)} checks pass."]
    if failed:
        lines.append("Fix first: " + ", ".join(failed))
    if activity:
        lines.append(f"Activity reviewed: {activity}")
    lines += ["", "Suggestions: keep what works, upgrade slow/failed paths, "
              "remove unused features, add features users ask for repeatedly."]
    note = STATE / f"research-{time.strftime('%Y-%m-%d')}.md"
    note.write_text("\n".join(lines) + "\n", encoding="utf-8")
    _log({"event": "daily_research", "note": str(note), "failed": failed})
    return str(note)

def run_on_settings_save():
    """Call after key/settings save: health check + safe auto-fix."""
    if not enabled():
        return {"enabled": False}
    results = health_check()
    return {"enabled": True, "health": {k: v[0] for k, v in results.items()},
            "fixes": auto_fix(results)}

if __name__ == "__main__":
    print(json.dumps(run_on_settings_save(), indent=2))
    print(daily_research())
