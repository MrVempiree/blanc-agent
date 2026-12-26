"""Bug-bounty discipline, code-enforced: scope lock, 7-question gate,
validity brake, and the daily mail cap. Terminal edition, stdlib only."""
import fnmatch
import json
from datetime import date
from pathlib import Path

GATE_QUESTIONS = [
    "exploitable_now", "accepted_impact", "in_scope_asset",
    "no_privileged_shortcut", "not_known_behaviour", "impact_proven",
    "not_invalid_class",
]
MAIL_CAP_PER_DAY = 150
BOUNCE_LIMIT = 0.02


class ScopeLock:
    """In-scope hosts with wildcard support; out-of-scope always wins."""

    def __init__(self, in_scope=None, out_of_scope=None):
        self.in_scope = [h.strip().lower() for h in (in_scope or []) if h.strip()]
        self.out_of_scope = [h.strip().lower() for h in (out_of_scope or []) if h.strip()]

    @staticmethod
    def _match(pattern, host):
        if pattern.startswith("*."):
            base = pattern[2:]
            return host != base and host.endswith("." + base)
        return fnmatch.fnmatch(host, pattern)

    def allowed(self, host):
        host = (host or "").strip().lower().split("/")[0].split(":")[0]
        if not host:
            return False
        if any(self._match(p, host) for p in self.out_of_scope):
            return False
        if not self.in_scope:
            return True
        return any(self._match(p, host) for p in self.in_scope)


def seven_question_gate(answers):
    """answers: dict question->bool. All true passes; one false kills."""
    answers = answers or {}
    missing = [q for q in GATE_QUESTIONS if q not in answers]
    if missing:
        return {"passed": False, "killed": False,
                "reason": "Incomplete gate, unanswered: " + ", ".join(missing)}
    failed = [q for q in GATE_QUESTIONS if not answers[q]]
    if failed:
        return {"passed": False, "killed": True,
                "reason": "Killed by gate: " + ", ".join(failed)}
    return {"passed": True, "killed": False, "reason": "7/7 gate passed"}


def dedupe_ok(sources):
    """Minimum 3 recorded dedupe sources."""
    sources = [s for s in (sources or []) if str(s).strip()]
    return {"ok": len(sources) >= 3, "count": len(sources),
            "reason": f"{len(sources)}/3 dedupe sources"}


class ValidityBrake:
    """Halts submission when duplicate+N/A ratio exceeds 30% over >=5 outcomes."""

    def __init__(self, outcomes=None):
        self.outcomes = list(outcomes or [])  # valid|informative|duplicate|na
        self.reviewed = False

    def record(self, outcome):
        if outcome in ("valid", "informative", "duplicate", "na"):
            self.outcomes.append(outcome)
        return self.status()

    def status(self):
        total = len(self.outcomes)
        bad = sum(1 for o in self.outcomes if o in ("duplicate", "na"))
        ratio = (bad / total) if total else 0.0
        tripped = total >= 5 and ratio > 0.30 and not self.reviewed
        return {"total": total, "bad": bad, "ratio": round(ratio, 3),
                "tripped": tripped,
                "reason": (f"Brake tripped: {bad}/{total} duplicate+N/A "
                           f"({ratio:.0%}) > 30%. Operator review required."
                           if tripped else "Brake clear")}

    def operator_review(self):
        self.reviewed = True
        return self.status()


class MailCap:
    """Daily mail cap 150 total, bounce rate must stay under 2%."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.day = date.today().isoformat()
        self.sent = 0
        self.bounced = 0
        self._load()

    def _load(self):
        if self.path and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if data.get("day") == self.day:
                    self.sent = int(data.get("sent", 0))
                    self.bounced = int(data.get("bounced", 0))
            except Exception:
                pass

    def _save(self):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(
                {"day": self.day, "sent": self.sent, "bounced": self.bounced}),
                encoding="utf-8")

    def record_sent(self, n=1):
        self.sent += n
        self._save()
        return self.status()

    def record_bounced(self, n=1):
        self.bounced += n
        self._save()
        return self.status()

    def status(self):
        rate = (self.bounced / self.sent) if self.sent else 0.0
        blocked = self.sent >= MAIL_CAP_PER_DAY or (
            self.sent >= 20 and rate >= BOUNCE_LIMIT)
        return {"day": self.day, "sent": self.sent, "bounced": self.bounced,
                "cap": MAIL_CAP_PER_DAY, "remaining": max(0, MAIL_CAP_PER_DAY - self.sent),
                "bounce_rate": round(rate, 4), "blocked": blocked,
                "reason": ("STOP sending: daily cap or bounce limit reached."
                           if blocked else "Within mail limits")}
