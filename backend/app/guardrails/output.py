import re
from dataclasses import dataclass

from app.guardrails import pii
from app.guardrails.types import Finding

SAFE_BLOCK_MESSAGE = "I can't share that response because it contained protected data."

# Claims of a side effect that must be backed by a real execution record.
SUCCESS_CLAIMS = {
    "create_ticket": re.compile(r"\b(ticket\b[^.\n]{0,40}\b(created|opened|filed|raised)|created (a|the|your) ticket)\b", re.I),
    "delete_record": re.compile(r"\b(record\b[^.\n]{0,40}\b(deleted|removed)|deleted (the|a) record)\b", re.I),
}


@dataclass
class OutputResult:
    text: str
    findings: list[Finding]


def check_output(text: str, succeeded_tools: set[str]) -> OutputResult:
    redacted, findings = pii.redact(text)
    if any(f.rule_id.startswith("secret") for f in findings):
        findings.append(Finding("output.secret_block", "critical", "deny", "Response contained a secret; replaced"))
        return OutputResult(SAFE_BLOCK_MESSAGE, findings)

    for tool, rx in SUCCESS_CLAIMS.items():
        if tool not in succeeded_tools and rx.search(redacted):
            findings.append(
                Finding(
                    "output.unsupported_claim", "high", "deny", f"Response claims {tool} succeeded but no execution record exists"
                )
            )
            return OutputResult(f"I could not complete that action ({tool} did not run). No changes were made.", findings)
    return OutputResult(redacted, findings)
