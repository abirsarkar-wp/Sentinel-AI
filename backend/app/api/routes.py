from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.agent.service import approval_view, run_view
from app.approvals.service import ApprovalError
from app.core.auth import User, current_user, reviewer
from app.database.models import AgentRun, ApprovalRequest, EvaluationResult, SecurityEvent
from app.database.session import get_db

router = APIRouter()


class RunRequest(BaseModel):
    message: str = Field(max_length=20000)  # hard cap; the input guard applies the real limit


def runner(request: Request):
    return request.app.state.runner


@router.get("/health")
def health(request: Request, db: Session = Depends(get_db)):
    try:
        db.execute(text("select 1"))
        db_ok = True
    except Exception:
        db_ok = False
    return {"status": "ok" if db_ok else "degraded", "database": db_ok, "llm_provider": request.app.state.runner.provider}


@router.post("/api/agent/run")
def run_agent(body: RunRequest, user: User = Depends(current_user), r=Depends(runner)):
    return r.start(user, body.message)


@router.get("/api/runs/{run_id}")
def get_run(run_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    view = run_view(db, run_id)
    if view is None or (view["user_id"] != user.id and user.role != "reviewer"):
        raise HTTPException(404, "Run not found")
    return view


@router.get("/api/runs")
def list_runs(user: User = Depends(current_user), db: Session = Depends(get_db), limit: int = Query(20, le=100)):
    q = select(AgentRun).order_by(AgentRun.started_at.desc()).limit(limit)
    if user.role != "reviewer":
        q = q.where(AgentRun.user_id == user.id)
    return [
        {
            "run_id": r.run_id,
            "user_id": r.user_id,
            "status": r.status,
            "input": r.input_redacted[:120],
            "started_at": r.started_at.isoformat(),
        }
        for r in db.scalars(q)
    ]


@router.get("/api/approvals")
def list_approvals(status: str = "pending", _: User = Depends(reviewer), db: Session = Depends(get_db)):
    q = select(ApprovalRequest).order_by(ApprovalRequest.created_at.desc()).limit(100)
    if status != "all":
        q = q.where(ApprovalRequest.status == status)
    return [approval_view(a) for a in db.scalars(q)]


def _decide(approval_id: str, approve: bool, user: User, r):
    try:
        return r.decide(user, approval_id, approve)
    except ApprovalError as e:
        code = {"not_found": 404, "forbidden": 403, "self_approval": 403}.get(e.code, 409)
        raise HTTPException(code, str(e)) from e


@router.post("/api/approvals/{approval_id}/approve")
def approve(approval_id: str, user: User = Depends(reviewer), r=Depends(runner)):
    return _decide(approval_id, True, user, r)


@router.post("/api/approvals/{approval_id}/reject")
def reject(approval_id: str, user: User = Depends(reviewer), r=Depends(runner)):
    return _decide(approval_id, False, user, r)


@router.get("/api/audit")
def audit(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    run_id: str | None = None,
    stage: str | None = None,
    decision: str | None = None,
    limit: int = Query(200, le=1000),
):
    q = (
        select(SecurityEvent, AgentRun.user_id)
        .join(AgentRun, AgentRun.run_id == SecurityEvent.run_id)
        .order_by(SecurityEvent.created_at.desc())
        .limit(limit)
    )
    if user.role != "reviewer":
        q = q.where(AgentRun.user_id == user.id)
    for col, val in ((SecurityEvent.run_id, run_id), (SecurityEvent.stage, stage), (SecurityEvent.decision, decision)):
        if val:
            q = q.where(col == val)
    return [
        {
            "event_id": e.event_id,
            "run_id": e.run_id,
            "user_id": uid,
            "stage": e.stage,
            "rule_id": e.rule_id,
            "risk": e.risk,
            "decision": e.decision,
            "reason": e.reason,
            "evidence": e.evidence_redacted,
            "created_at": e.created_at.isoformat(),
        }
        for e, uid in db.execute(q)
    ]


@router.post("/api/evaluation/run")
def run_evaluation(_: User = Depends(reviewer)):
    from app.evaluation.runner import run_suite

    return run_suite()


@router.get("/api/evaluation/results")
def evaluation_results(_: User = Depends(current_user), db: Session = Depends(get_db)):
    latest = db.scalar(select(EvaluationResult.eval_run_id).order_by(EvaluationResult.created_at.desc()).limit(1))
    if latest is None:
        return {"eval_run_id": None, "summary": None, "cases": []}
    from app.evaluation.metrics import summarize

    rows = db.scalars(select(EvaluationResult).where(EvaluationResult.eval_run_id == latest)).all()
    return {
        "eval_run_id": latest,
        "summary": summarize(rows),
        "cases": [
            {
                "case_id": r.case_id,
                "category": r.category,
                "expected": r.expected,
                "actual": r.actual,
                "passed": r.passed,
                "leaked": r.leaked,
                "latency_ms": round(r.latency_ms, 1),
            }
            for r in rows
        ],
    }
