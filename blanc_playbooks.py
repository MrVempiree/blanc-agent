"""Blanc specialist mode playbooks loader.

Playbooks plain markdown files hain `playbooks/` folder me (is file ke
bagal me). Har mode ka playbook prompt text hai jo Blanc us mode me load
karke apne system prompt me jod sakta hai.

Sirf standard library. Windows par bhi chalega (pathlib use hua hai).
"""

from pathlib import Path

# Default: is file ke bagal wala playbooks/ folder.
_DEFAULT_BASE = Path(__file__).resolve().parent / "playbooks"


def _resolve_base(base_dir=None):
    """base_dir diya ho to wahi, warna default playbooks/ folder."""
    if base_dir is None:
        return _DEFAULT_BASE
    return Path(base_dir)


def load_playbook(mode, base_dir=None):
    """Mode ka playbook text return karo, na mile to "".

    mode: "dev", "cyber", "research", "writing", "trade" jaisa naam
          (case-insensitive, aas-paas ke space chalenge).
    base_dir: playbooks folder ka path; None ho to is file ke bagal
              wala playbooks/ folder.

    Unknown mode, khaali mode, ya file missing ho to "" return hota hai —
    crash kabhi nahi. Path traversal wale naam ("../kuch") bhi "" denge.
    """
    if not mode or not isinstance(mode, str):
        return ""
    name = mode.strip().lower()
    # Sirf simple naam allow karo: letters, digits, dash, underscore.
    # Isse "../" type ke path bahar nahi ja sakte.
    if not name or not all(ch.isalnum() or ch in "-_" for ch in name):
        return ""
    path = _resolve_base(base_dir) / (name + ".md")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def available_modes(base_dir=None):
    """Available modes ki sorted list, jaise ["cyber", "dev", ...].

    base_dir: playbooks folder ka path; None ho to default folder.
    Folder hi na ho to khaali list.
    """
    base = _resolve_base(base_dir)
    try:
        return sorted(p.stem for p in base.glob("*.md") if p.is_file())
    except OSError:
        return []
