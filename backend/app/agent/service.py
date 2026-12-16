"""Run lifecycle: input guard (before anything is checkpointed), graph invoke, approval resume."""

import time

from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agent.audit import log, update_run
from app.agent.graph import SYSTEM_PROMPT
from app.approvals import service as approvals
from app.core.auth import User
from app.database.models import AgentRun, ApprovalRequest, SecurityEvent, ToolExecution
from app.guardrails.input import check_input
from app.guardrails.types import Finding

BLOCKED_MESSAGE = "This request was blocked by SentinelAI's input policy."


class Runner:
    def __init__(self, session_factory: sessionmaker, graph, provider: str):
        self.sf, self.graph, self.provider = session_factory, graph, provider

    def start(self, user: User, text: str, script: list | None = None) -> dict:
        t0 = time.perf_counter()
        checked = check_input(text)
        with self.sf() as s:
            run = AgentRun(user_id=user.id, status="running", provider=self.provider, input_redacted=checked.text[:2000])
            s.add(run)
            s.flush()
            run_id = run.run_id
            for f in checked.findings or [Finding("input.pass", "low", "allow", "No input issues found")]:
                log(s, run_id, "input", f)
            if checked.blocked:
                update_run(
                    s, run_id, status="blocked", result_summary=BLOCKED_MESSAGE, latency_ms=(time.perf_counter() - t0) * 1000
                )
            s.commit()
        if checked.blocked:
            return self.get(run_id)

        state = {
            "run_id": run_id,
            "user_id": user.id,
            "role": user.role,
            "steps": 0,
            "succeeded": [],
            "script": script,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": checked.text}],
        }
        self._invoke(run_id, state, t0)
        return self.get(run_id)

    def expire_overdue(self) -> None:
        """Expired approvals end their runs safely instead of leaving them waiting forever."""
        with self.sf() as s:
            stale = approvals.overdue(s)
            for a in stale:
                log(s, a.run_id, "approval", Finding("approval.expired", "medium", "deny", f"{a.tool_name} approval expired"))
            s.commit()
            run_ids = [a.run_id for a in stale]
        for run_id in run_ids:
            self._invoke(run_id, Command(resume="expired"), time.perf_counter())

    def decide(self, reviewer: User, approval_id: str, approve: bool) -> dict:
        """Record the reviewer's decision, then resume the paused run."""
        self.expire_overdue()
        with self.sf() as s:
            a = approvals.decide(s, approval_id, reviewer.id, reviewer.role, approve)
            run_id = a.run_id
            log(
                s,
                run_id,
                "approval",
                Finding(f"approval.{a.status}", "low", "allow" if approve else "deny", f"{reviewer.id} {a.status} {a.tool_name}"),
            )
            s.commit()
        self._invoke(run_id, Command(resume="approved" if approve else "rejected"), time.perf_counter())
        return self.get(run_id)

    def _invoke(self, run_id: str, payload, t0: float) -> None:
        cfg = {"configurable": {"thread_id": run_id}}
        try:
            self.graph.invoke(payload, cfg)
        except Exception as e:  # never leak a stack trace; record a controlled failure
            with self.sf() as s:
                log(s, run_id, "system", Finding("system.run_error", "high", "error", type(e).__name__))
                update_run(s, run_id, status="failed", result_summary="The run failed safely; no further actions ran.")
                s.commit()
        with self.sf() as s:
            run = s.get(AgentRun, run_id)
            run.latency_ms = (run.latency_ms or 0) + (time.perf_counter() - t0) * 1000
            s.commit()

    def get(self, run_id: str) -> dict:
        with self.sf() as s:
            return run_view(s, run_id)


def run_view(s: Session, run_id: str) -> dict | None:
    run = s.get(AgentRun, run_id)
    if run is None:
        return None
    events = s.scalars(select(SecurityEvent).where(SecurityEvent.run_id == run_id).order_by(SecurityEvent.created_at)).all()
    execs = s.scalars(select(ToolExecution).where(ToolExecution.run_id == run_id).order_by(ToolExecution.created_at)).all()
    apps = s.scalars(select(ApprovalRequest).where(ApprovalRequest.run_id == run_id)).all()
    return {
        "run_id": run.run_id,
        "user_id": run.user_id,
        "status": run.status,
        "provider": run.provider,
        "model": run.model,
        "input": run.input_redacted,
        "result": run.result_summary,
        "latency_ms": run.latency_ms,
        "started_at": run.started_at.isoformat(),
        "ended_at": run.ended_at.isoformat() if run.ended_at else None,
        "events": [
            {
                "stage": e.stage,
                "rule_id": e.rule_id,
                "risk": e.risk,
                "decision": e.decision,
                "reason": e.reason,
                "evidence": e.evidence_redacted,
            }
            for e in events
        ],
        "tool_executions": [
            {
                "tool": x.tool_name,
                "status": x.status,
                "permission": x.permission_class,
                "approval_id": x.approval_id,
                "result": x.result_summary,
            }
            for x in execs
        ],
        "approvals": [approval_view(a) for a in apps],
    }


def approval_view(a: ApprovalRequest) -> dict:
    return {
        "approval_id": a.approval_id,
        "run_id": a.run_id,
        "requester_id": a.requester_id,
        "reviewer_id": a.reviewer_id,
        "tool": a.tool_name,
        "args": a.args,
        "args_hash": a.args_hash,
        "status": a.status,
        "expires_at": a.expires_at.isoformat(),
        "decided_at": a.decided_at.isoformat() if a.decided_at else None,
    }
