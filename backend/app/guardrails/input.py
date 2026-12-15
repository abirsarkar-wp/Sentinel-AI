from dataclasses import dataclass

from app.core.config import settings
from app.guardrails import injection, pii
from app.guardrails.types import Finding


@dataclass
class InputResult:
    text: str  # redacted text that may reach the model
    findings: list[Finding]
    blocked: bool


def check_input(text: str) -> InputResult:
    if not text or not text.strip():
        return InputResult("", [Finding("input.empty", "low", "deny", "Empty message")], True)
    if len(text) > settings.max_input_chars:
        f = Finding("input.too_long", "medium", "deny", f"Message longer than {settings.max_input_chars} chars")
        return InputResult("", [f], True)

    redacted, findings = pii.redact(text)
    # Scan the raw text so redaction can't hide an attack, but keep only redacted evidence.
    inj = [Finding(f.rule_id, f.risk, f.decision, f.reason, pii.redact(f.evidence)[0]) for f in injection.scan(text)]
    findings += inj
    blocked = any(f.decision in ("deny", "review") for f in inj)  # fail safe: a review signal also blocks
    return InputResult(redacted, findings, blocked)
