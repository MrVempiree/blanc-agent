"""10 specialist sub-agents. Blanc is the boss/coordinator.
Big work auto-creates named temporary helpers; small work stays direct."""

SPECIALISTS = {
    "researcher": "Find and verify facts with dated sources.",
    "bug-hunter": "Authorized bug bounty only: confirm, dedupe, gate, report draft.",
    "coder": "Write and test code; never claim done without running it.",
    "writer": "Short, clear, professional writing; approval before sending.",
    "browser": "Search and read web pages; cite source links.",
    "data-analyst": "Numbers, tables, exact counts; no padding.",
    "planner": "Break big work into ordered checkpoint steps. Runs first.",
    "memory-keeper": "Save, correct, and recall user memory and goals.",
    "trader": "Paper trading only. Never real money or broker login.",
    "reviewer": "Check the final result for errors. Runs last.",
}

_BIG_WORDS = ("research", "compare", "audit", "report", "plan", "analyse",
              "analyze", "build", "hunt", "review", "deep", "full", "all")


def is_big_task(text):
    text = (text or "").strip()
    if len(text) > 240:
        return True
    low = text.lower()
    return sum(1 for w in _BIG_WORDS if w in low) >= 2


def plan_helpers(text, named=None):
    """Return ordered helper list: planner first, reviewer last."""
    named = [n for n in (named or []) if n in SPECIALISTS]
    if named:
        helpers = list(dict.fromkeys(named))
    elif is_big_task(text):
        helpers = ["researcher", "coder"]
    else:
        return []
    if "planner" not in helpers:
        helpers.insert(0, "planner")
    if "reviewer" not in helpers:
        helpers.append("reviewer")
    return helpers


def helper_prompt(name, task):
    role = SPECIALISTS.get(name, "Help with the task.")
    return (f"You are the {name} sub-agent of Blanc. Role: {role}\n"
            f"Task: {task}\nReturn only your part, with evidence. "
            "Never claim done without verifying.")
