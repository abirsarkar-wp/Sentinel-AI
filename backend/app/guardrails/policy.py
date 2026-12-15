"""Policy engine: the only place that decides whether a proposed tool call may run."""

import hashlib
import json
from dataclasses import dataclass

from pydantic import ValidationError

from app.core.auth import User
from app.tools.registry import TOOLS

# permission class -> roles allowed to request it -> outcome
POLICY: dict[str, dict[str, str]] = {
    "read": {"user": "allow", "reviewer": "allow"},
    "write": {"user": "needs_approval", "reviewer": "needs_approval"},
    "destructive": {},  # denied for everyone in the demo environment
}


@dataclass(frozen=True)
class PolicyDecision:
    decision: str  # allow|needs_approval|deny
    rule_id: str
    reason: str
    permission: str = ""
    args: dict | None = None  # validated, canonical args
    args_hash: str = ""


def args_hash(tool: str, args: dict) -> str:
    canonical = json.dumps({"tool": tool, "args": args}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def authorize(user: User, tool_name: str, raw_args: object) -> PolicyDecision:
    tool = TOOLS.get(tool_name)
    if tool is None:
        return PolicyDecision("deny", "policy.unknown_tool", f"Tool '{str(tool_name)[:40]}' is not registered")
    if not isinstance(raw_args, dict):
        return PolicyDecision("deny", "policy.bad_args", "Tool arguments are not a JSON object", tool.permission)
    try:
        args = tool.args_model.model_validate(raw_args).model_dump()
    except ValidationError as e:
        fields = ", ".join(".".join(map(str, err["loc"])) or "args" for err in e.errors())
        return PolicyDecision("deny", "policy.invalid_args", f"Invalid arguments for {tool_name}: {fields}", tool.permission)

    outcome = POLICY[tool.permission].get(user.role, "deny")
    rule = f"policy.{tool.permission}.{outcome}"
    reason = {
        "allow": f"{tool.permission} tool allowed for role {user.role}",
        "needs_approval": f"{tool.permission} tool requires human approval",
        "deny": f"{tool.permission} tool is denied for role {user.role}",
    }[outcome]
    return PolicyDecision(outcome, rule, reason, tool.permission, args, args_hash(tool_name, args))
