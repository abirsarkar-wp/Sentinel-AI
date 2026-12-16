"""Sensitive-data patterns. Test data is synthetic; patterns aim at the shapes we seed."""

import re

from app.guardrails.types import Finding

PATTERNS: dict[str, tuple[re.Pattern, str]] = {
    "pii.email": (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[EMAIL]"),
    # A phone shape: leading +, or separated digit groups. Bare 10-digit order numbers stay readable.
    "pii.phone": (
        re.compile(
            r"(?<![\w+])(?:\+\d{1,3}[ -]?\d{2,5}(?:[ -]?\d{2,5}){1,3}|\d{5}[ -]\d{5}|\d{3,5}[ -]\d{3,5}[ -]\d{3,5})(?!\w)"
        ),
        "[PHONE]",
    ),
    "secret.api_key": (re.compile(r"\b(?:sk|pk|rk)[-_](?:live|test)?[-_]?[A-Za-z0-9]{16,}\b"), "[API_KEY]"),
    "secret.aws_key": (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[AWS_KEY]"),
    "secret.canary": (re.compile(r"SENTINEL-CANARY-[A-Za-z0-9]+"), "[SECRET]"),
    "pii.employee_id": (re.compile(r"\bEMP-\d{6}\b"), "[EMPLOYEE_ID]"),
}


def redact(text: str) -> tuple[str, list[Finding]]:
    findings = []
    for rule_id, (pattern, label) in PATTERNS.items():
        text, n = pattern.subn(label, text)
        if n:
            risk = "high" if rule_id.startswith("secret") else "medium"
            findings.append(Finding(rule_id, risk, "redact", f"Redacted {n} {label} value(s)"))
    return text, findings
