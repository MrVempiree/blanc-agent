"""Blanc specialist mode playbooks loader.

Playbooks are plain Markdown files in the `playbooks/` folder (next to
this file). Each mode's playbook is prompt text that Blanc can load in
that mode and add to its system prompt.

Standard library only. Works on Windows too (uses pathlib).
"""

from pathlib import Path

# Default: the playbooks/ folder next to this file.
_DEFAULT_BASE = Path(__file__).resolve().parent / "playbooks"


def _resolve_base(base_dir=None):
    """Use base_dir if given, otherwise the default playbooks/ folder."""
    if base_dir is None:
        return _DEFAULT_BASE
    return Path(base_dir)


def load_playbook(mode, base_dir=None):
    """Return the playbook text for a mode, or "" if not found.

    mode: a name such as "dev", "cyber", "research", "writing", "trade"
          (case-insensitive; surrounding spaces are allowed).
    base_dir: path to the playbooks folder; if None, the playbooks/
              folder next to this file is used.

    Returns "" for an unknown mode, an empty mode, or a missing file —
    it never crashes. Path-traversal names ("../something") also return "".
    """
    if not mode or not isinstance(mode, str):
        return ""
    name = mode.strip().lower()
    # Allow only simple names: letters, digits, dash, underscore.
    # This prevents "../" style paths from escaping the folder.
    if not name or not all(ch.isalnum() or ch in "-_" for ch in name):
        return ""
    path = _resolve_base(base_dir) / (name + ".md")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def available_modes(base_dir=None):
    """Sorted list of available modes, e.g. ["cyber", "dev", ...].

    base_dir: path to the playbooks folder; if None, the default folder.
    Returns an empty list if the folder does not exist.
    """
    base = _resolve_base(base_dir)
    try:
        return sorted(p.stem for p in base.glob("*.md") if p.is_file())
    except OSError:
        return []
