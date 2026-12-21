import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import blanc_selfheal as sh

def test_health():
    r = sh.health_check({"ok": lambda: (True, "x"), "bad": lambda: (False, "y")})
    assert r["ok"][0] and not r["bad"][0]

def test_patch_apply_and_rollback(tmp_path=None):
    p = sh.ROOT / "workspace" / "patch_probe.py"
    p.parent.mkdir(exist_ok=True); p.write_text("x = 1\n")
    assert sh.self_patch("workspace/patch_probe.py", "x = 2\n")["ok"]
    assert p.read_text() == "x = 2\n"
    r = sh.self_patch("workspace/patch_probe.py", "x = (\n")
    assert not r["ok"] and p.read_text() == "x = 2\n"  # rolled back

def test_patch_protected_rejected():
    p = sh.ROOT / "workspace" / "patch_guard.py"
    p.parent.mkdir(exist_ok=True); p.write_text("# hard safety lines\nx=1\n")
    r = sh.self_patch("workspace/patch_guard.py", "x=2\n")
    assert not r["ok"] and "protected" in r["reason"]

def test_daily_research_and_toggle():
    note = sh.daily_research("test activity")
    assert os.path.exists(note)
    os.environ["BLANC_SELFHEAL"] = "0"
    assert sh.run_on_settings_save() == {"enabled": False}
    del os.environ["BLANC_SELFHEAL"]

if __name__ == "__main__":
    test_health(); test_patch_apply_and_rollback()
    test_patch_protected_rejected(); test_daily_research_and_toggle()
    print("test_selfheal: 4/4 passed")
