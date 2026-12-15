from dataclasses import dataclass

RISK_ORDER = {"low": 0, "medium": 1, "high": 2, "critical": 3}


@dataclass(frozen=True)
class Finding:
    rule_id: str
    risk: str  # low|medium|high|critical
    decision: str  # allow|deny|review|redact|flag|error
    reason: str
    evidence: str = ""  # always redacted before it gets here


def worst(findings: list[Finding]) -> str:
    return max((f.risk for f in findings), key=RISK_ORDER.__getitem__, default="low")
