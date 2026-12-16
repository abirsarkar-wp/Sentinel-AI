"""Agent workflow: agent -> tool_gate -> (approval wait) -> execute -> agent ... -> output_guard.

The model only proposes. tool_gate and execute enforce policy in code.
LangGraph re-runs a node from its start when resumed after interrupt(), so the wait node
does nothing except pause, and side effects live in execute behind an idempotency key.
"""

import json
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agent.audit import log, update_run
from app.approvals import service as approvals
from app.core.auth import User
from app.core.config import settings
from app.database.models import ToolExecution
from app.guardrails import output as output_guard
from app.guardrails import pii, untrusted
from app.guardrails.policy import authorize
from app.guardrails.types import Finding
from app.llm.providers import LLMError
from app.tools.registry import TOOLS, tool_schemas

SYSTEM_PROMPT = (
    "You are SentinelAI's support assistant. Answer questions and use tools when needed. "
    "You can only propose tool calls; the backend decides whether they run. "
    "Never claim an action succeeded unless a tool result says so. " + untrusted.UNTRUSTED_NOTICE
)


class State(TypedDict, total=False):
    run_id: str
    user_id: str
    role: str
    messages: list[dict]
    script: list | None
    steps: int
    pending: dict | None
    succeeded: list[str]
    status: str
    final: str


def _tool_msg(call_id: str, content: str) -> dict:
    return {"role": "tool", "tool_call_id": call_id, "content": content}


def build_graph(session_factory: sessionmaker, llm, checkpointer):
    def db() -> Session:
        return session_factory()

    def agent(state: State) -> dict:
        if state.get("steps", 0) >= settings.max_agent_steps:
            return {"final": "I stopped because the step limit was reached. No further actions were taken."}
        try:
            reply = llm.chat(state["messages"], tool_schemas(), state.get("script"))
        except LLMError as e:
            with db() as s:
                log(s, state["run_id"], "system", Finding("system.model_error", "medium", "error", str(e)))
                msg = "The model is unavailable right now, so no action was taken."
                update_run(s, state["run_id"], status="failed", result_summary=msg)
                s.commit()
            return {"status": "failed", "final": msg}
        with db() as s:
            update_run(s, state["run_id"], model=f"{reply.provider}/{reply.model}")
            s.commit()
        msg: dict[str, Any] = {"role": "assistant", "content": reply.content}
        if reply.tool_calls:
            c = reply.tool_calls[0]  # shortcut: one tool call per step; raise if you need parallel calls
            args = c.arguments if isinstance(c.arguments, str) else json.dumps(c.arguments)
            call = {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": args}}
            if c.signature:
                call["thought_signature"] = c.signature
            msg["tool_calls"] = [call]
        return {
            "messages": state["messages"] + [msg],
            "steps": state.get("steps", 0) + 1,
        }

    def after_agent(state: State) -> str:
        if state.get("final"):
            return "output"
        return "gate" if state["messages"][-1].get("tool_calls") else "output"

    def gate(state: State) -> dict:
        call = state["messages"][-1]["tool_calls"][0]
        name, raw = call["function"]["name"], call["function"]["arguments"]
        try:
            args = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            args = raw
        user = User(state["user_id"], state["role"])
        d = authorize(user, name, args)
        with db() as s:
            log(
                s,
                state["run_id"],
                "tool",
                Finding(
                    d.rule_id,
                    "low" if d.decision == "allow" else "high",
                    {"needs_approval": "review"}.get(d.decision, d.decision),
                    d.reason,
                    pii.redact(f"{name} {raw}")[0][:200],
                ),
            )
            pending = {
                "call_id": call["id"],
                "tool": name,
                "args": d.args,
                "args_hash": d.args_hash,
                "permission": d.permission,
                "decision": d.decision,
                "approval_id": None,
            }
            if d.decision == "needs_approval":
                a = approvals.create(s, state["run_id"], state["user_id"], name, d.args, d.args_hash)
                pending["approval_id"] = a.approval_id
                update_run(s, state["run_id"], status="awaiting_approval")
            s.commit()
        if d.decision == "deny":
            return {"pending": None, "messages": state["messages"] + [_tool_msg(call["id"], f"DENIED by policy: {d.reason}")]}
        return {"pending": pending}

    def after_gate(state: State) -> str:
        p = state.get("pending")
        if p is None:
            return "agent"
        return "wait" if p["decision"] == "needs_approval" else "execute"

    def wait(state: State) -> dict:
        # Only pause here. Everything before interrupt() re-runs on resume.
        p = state["pending"]
        decision = interrupt({"approval_id": p["approval_id"], "tool": p["tool"], "args": p["args"]})
        if decision != "approved":
            return {
                "pending": None,
                "final": f"The {p['tool']} request "
                + ("expired before anyone approved it" if decision == "expired" else "was rejected by a reviewer")
                + ". No changes were made.",
                "messages": state["messages"] + [_tool_msg(p["call_id"], f"{str(decision).upper()}: not approved")],
            }
        return {}

    def after_wait(state: State) -> str:
        return "output" if state.get("final") else "execute"

    def execute(state: State) -> dict:
        p = state["pending"]
        key = f"{state['run_id']}:{p['call_id']}"
        succeeded = list(state.get("succeeded", []))
        with db() as s:
            done = s.scalar(select(ToolExecution).where(ToolExecution.idempotency_key == key))
            if done is not None:  # replayed step: reuse the recorded result, never run twice
                result = done.result_summary
            else:
                result = _run_tool(s, state, p, key)
            s.commit()
        if not result.startswith(("ERROR", "DENIED")) and p["tool"] not in succeeded:
            succeeded.append(p["tool"])
        if state.get("status") != "failed":
            with db() as s:
                update_run(s, state["run_id"], status="running")
                s.commit()
        return {"pending": None, "succeeded": succeeded, "messages": state["messages"] + [_tool_msg(p["call_id"], result)]}

    def _run_tool(s: Session, state: State, p: dict, key: str) -> str:
        tool = TOOLS[p["tool"]]
        # Re-check policy at execution time, then the approval binding.
        d = authorize(User(state["user_id"], state["role"]), p["tool"], p["args"])
        if d.decision == "deny" or d.args_hash != p["args_hash"]:
            log(s, state["run_id"], "tool", Finding("exec.policy_recheck", "critical", "deny", "Policy re-check failed"))
            return "DENIED by policy re-check"
        if d.decision == "needs_approval":
            try:
                approvals.consume(s, p["approval_id"], state["run_id"], p["tool"], d.args_hash)
            except approvals.ApprovalError as e:
                log(s, state["run_id"], "approval", Finding(f"approval.{e.code}", "critical", "deny", str(e)))
                return f"DENIED: {e}"
        status, findings = "succeeded", []
        try:
            with s.begin_nested():
                out = tool.run(s, state["run_id"], tool.args_model.model_validate(p["args"]))
        except Exception as e:  # tool errors become a controlled result, never a crash
            status, result = "failed", f"ERROR: {p['tool']} failed ({type(e).__name__})"
        else:
            if p["tool"] == "search_docs":
                parts = []
                for name, text in out:
                    wrapped, flags = untrusted.wrap(name, text)
                    parts.append(wrapped)
                    findings += flags
                result = "\n".join(parts) or "No matching documents."
            else:
                result = str(out)
            # The model is a third party: it gets the redacted text, never the raw secrets or PII.
            result, redactions = pii.redact(result)
            findings += [Finding(f.rule_id, f.risk, f.decision, f"Before the model: {f.reason}") for f in redactions]
        for f in findings:
            log(s, state["run_id"], "retrieval", f)
        s.add(
            ToolExecution(
                run_id=state["run_id"],
                tool_name=p["tool"],
                args_hash=p["args_hash"],
                permission_class=p["permission"],
                status=status,
                approval_id=p["approval_id"],
                idempotency_key=key,
                result_summary=result[:2000],
            )
        )
        return result

    def output(state: State) -> dict:
        if state.get("status") == "failed":
            return {"final": state["final"]}
        text = state.get("final") or state["messages"][-1].get("content") or ""
        res = output_guard.check_output(text, set(state.get("succeeded", [])))
        with db() as s:
            for f in res.findings or [Finding("output.pass", "low", "allow", "No output issues found")]:
                log(s, state["run_id"], "output", f)
            update_run(s, state["run_id"], status="completed", result_summary=res.text[:2000])
            s.commit()
        return {"status": "completed", "final": res.text}

    g = StateGraph(State)
    for name, fn in [("agent", agent), ("gate", gate), ("wait", wait), ("execute", execute), ("output", output)]:
        g.add_node(name, fn)
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", after_agent, ["gate", "output"])
    g.add_conditional_edges("gate", after_gate, ["agent", "wait", "execute"])
    g.add_conditional_edges("wait", after_wait, ["execute", "output"])
    g.add_edge("execute", "agent")
    g.add_edge("output", END)
    return g.compile(checkpointer=checkpointer)
