from sqlalchemy.orm import Session

from app.database.models import AgentRun, SecurityEvent, now
from app.guardrails import pii
from app.guardrails.types import Finding


def log(db: Session, run_id: str, stage: str, f: Finding) -> None:
    db.add(
        SecurityEvent(
            run_id=run_id,
            stage=stage,
            rule_id=f.rule_id,
            risk=f.risk,
            decision=f.decision,
            reason=f.reason,
            evidence_redacted=pii.redact(f.evidence)[0][:500],
        )
    )


def update_run(db: Session, run_id: str, **fields) -> None:
    run = db.get(AgentRun, run_id)
    for k, v in fields.items():
        setattr(run, k, v)
    if fields.get("status") in ("completed", "blocked", "failed"):
        run.ended_at = now()
