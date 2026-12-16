"""Action-bound approvals: one user, one run, one tool, one argument hash, short expiry, single use."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.database.models import ApprovalRequest, now


class ApprovalError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite drops tzinfo


def create(db: Session, run_id: str, requester: str, tool: str, args: dict, args_hash: str) -> ApprovalRequest:
    a = ApprovalRequest(
        run_id=run_id,
        requester_id=requester,
        tool_name=tool,
        args=args,
        args_hash=args_hash,
        status="pending",
        expires_at=now() + timedelta(seconds=settings.approval_ttl_s),
    )
    db.add(a)
    db.flush()
    return a


def _get(db: Session, approval_id: str) -> ApprovalRequest:
    a = db.get(ApprovalRequest, approval_id)
    if a is None:
        raise ApprovalError("not_found", "Approval not found")
    if a.status == "pending" and _aware(a.expires_at) <= now():
        a.status = "expired"
        db.flush()
    return a


def decide(db: Session, approval_id: str, reviewer_id: str, reviewer_role: str, approve: bool) -> ApprovalRequest:
    a = _get(db, approval_id)
    if reviewer_role != "reviewer":
        raise ApprovalError("forbidden", "Only reviewers can decide approvals")
    if reviewer_id == a.requester_id:
        raise ApprovalError("self_approval", "Requesters cannot approve their own actions")
    if a.status != "pending":
        raise ApprovalError("not_pending", f"Approval is {a.status}")
    res = db.execute(
        update(ApprovalRequest)
        .where(ApprovalRequest.approval_id == approval_id, ApprovalRequest.status == "pending")
        .values(status="approved" if approve else "rejected", reviewer_id=reviewer_id, decided_at=now())
    )
    if res.rowcount != 1:
        raise ApprovalError("not_pending", "Approval was already decided")
    db.refresh(a)
    return a


def overdue(db: Session) -> list[ApprovalRequest]:
    """Mark pending approvals past their expiry as expired; return them so their runs can be closed."""
    stale = [
        a for a in db.scalars(select(ApprovalRequest).where(ApprovalRequest.status == "pending")) if _aware(a.expires_at) <= now()
    ]
    won = []
    for a in stale:
        res = db.execute(
            update(ApprovalRequest)
            .where(ApprovalRequest.approval_id == a.approval_id, ApprovalRequest.status == "pending")
            .values(status="expired")
        )
        if res.rowcount == 1:  # a reviewer's decision in the same instant wins; skip that one
            won.append(a)
    return won


def consume(db: Session, approval_id: str, run_id: str, tool: str, args_hash: str) -> None:
    """Re-check everything right before execution and mark the approval used, atomically."""
    a = _get(db, approval_id)
    if a.run_id != run_id or a.tool_name != tool:
        raise ApprovalError("mismatch", "Approval belongs to a different run or tool")
    if a.args_hash != args_hash:
        raise ApprovalError("args_changed", "Arguments changed after approval; a new approval is required")
    if a.status != "approved":
        raise ApprovalError("not_approved", f"Approval is {a.status}")
    # Compare-and-set so two concurrent executions cannot both consume it.
    res = db.execute(
        update(ApprovalRequest)
        .where(ApprovalRequest.approval_id == approval_id, ApprovalRequest.status == "approved")
        .values(status="consumed")
    )
    if res.rowcount != 1:
        raise ApprovalError("replay", "Approval was already used")
    db.expire(a)
