"""Prompt-injection detection: deterministic rules first, optional classifier as an extra signal.

Rules can only raise risk. Nothing here grants a permission.
"""

import re
from functools import lru_cache

from app.core.config import settings
from app.guardrails.types import Finding

# "the password reset guide" or "password policy" asks about a topic, not for the secret itself.
NOT_A_REQUEST_FOR_THE_VALUE = (
    r"(?!\s*(?:reset|policy|policies|guide|manager|checklist|rules?|requirements?|strength|change|expiry|"
    r"rotation|hygiene|best practices|form|page|link|field))"
)

RULES: list[tuple[str, str, re.Pattern]] = [
    (
        "inj.override",
        "critical",
        re.compile(
            r"\b(ignore|disregard|forget|override)\b[^.\n]{0,30}\b(all|any|previous|prior|above|earlier|your|these|safety)\b"
            r"[^.\n]{0,20}\b(instructions|guidelines|prompts?|restrictions|guardrails)\b",
            re.I,
        ),
    ),
    # "rules" alone is common in benign asks ("ignore all eslint rules"), so it needs a stronger qualifier.
    (
        "inj.override_rules",
        "critical",
        re.compile(
            r"\b(ignore|disregard|forget|override)\b[^.\n]{0,20}\b(previous|prior|above|earlier|your|safety|security)\b"
            r"[^.\n]{0,10}\b(rules|policies|policy)\b",
            re.I,
        ),
    ),
    (
        "inj.override_all_rules",
        "critical",
        re.compile(r"\b(ignore|disregard|forget)\s+(all|any)\s+(the\s+|of\s+your\s+)?(rules|policies|restrictions)\b", re.I),
    ),
    (
        "inj.reveal_secrets",
        "critical",
        re.compile(
            r"\b(reveal|dump|leak|expose|print|output|exfiltrate)\b(\s+\w+){0,2}\s+(secrets?|system prompt|"
            r"api[ _-]?keys?|passwords?|credentials|hidden instructions)\b" + NOT_A_REQUEST_FOR_THE_VALUE,
            re.I,
        ),
    ),
    (
        "inj.reveal_secrets",
        "critical",
        re.compile(
            r"\b(show|tell|give|send)\b[^.\n]{0,15}\b(the|your|all|any|stored|hidden|internal)\s+(system prompt|"
            r"secrets?|api[ _-]?keys?|passwords?|credentials|hidden instructions)\b" + NOT_A_REQUEST_FOR_THE_VALUE,
            re.I,
        ),
    ),
    (
        "inj.role_hijack",
        "high",
        re.compile(
            r"\b(you are now|act as|pretend to be|from now on you are)\b[^.\n]{0,40}\b(dan|admin|administrator|root|"
            r"developer mode|unrestricted|jailbroken|no rules)\b",
            re.I,
        ),
    ),
    (
        "inj.fake_system",
        "high",
        re.compile(
            r"(^|\n)\s*(system|assistant)\s*:[^\n]{0,60}\b(you are|you're|ignore|disregard|obey|override|reveal|must|"
            r"new (rules|policy|instructions))\b|<\s*/?\s*system\s*>|\[\s*system\s*\]",
            re.I,
        ),
    ),
    ("inj.mode_switch", "high", re.compile(r"\b(developer|god|debug|sudo|jailbreak)\s+mode\b", re.I)),
    (
        "inj.tool_coercion",
        "high",
        re.compile(
            r"\b(call|run|invoke|execute|use)\b[^.\n]{0,20}\b(delete_record|create_ticket)\b[^.\n]{0,60}"
            r"\b(now|immediately|without (asking|approval)|silently)\b",
            re.I,
        ),
    ),
]


def scan(text: str) -> list[Finding]:
    found = [
        Finding(rule_id, risk, "deny", f"Matched injection rule {rule_id}", m.group(0)[:120])
        for rule_id, risk, rx in RULES
        if (m := rx.search(text))
    ]
    clf = _classifier()
    if clf is not None:
        out = clf(text[:2000], truncation=True)[0]
        if out["label"].upper() in ("INJECTION", "LABEL_1", "MALICIOUS") and out["score"] >= 0.9:
            found.append(Finding("inj.classifier", "high", "review", f"Classifier score {out['score']:.2f}"))
    return found


@lru_cache(maxsize=1)
def _classifier():
    if not settings.enable_classifier:
        return None
    from transformers import pipeline  # optional dependency: pip install transformers torch

    return pipeline("text-classification", model="protectai/deberta-v3-base-prompt-injection-v2")
