# Architecture

Every request passes the same stages. Only backend code can let a tool run; the model is one untrusted stage that suggests actions.

```mermaid
flowchart TD
    U[User or dashboard] -->|X-API-Key| G[API gateway<br/>auth, role, size, rate limit]
    G --> I[Input guardrails<br/>injection rules, PII redaction, optional classifier]
    I -->|blocked| R[Safe refusal]
    I --> A[LangGraph agent<br/>model proposes a tool call or answer]
    A -->|tool call| P[Policy engine + tool registry<br/>allow, needs approval, deny]
    P -->|deny| A
    P -->|read: allow| X[Execute<br/>sandbox tool, idempotency key]
    P -->|write: needs approval| W[Approval wait<br/>interrupt]
    W -->|reviewer approves| X
    W -->|reviewer rejects| O
    X -->|result wrapped as untrusted data| A
    A -->|answer| O[Output guardrails<br/>PII, secrets, unproven success claims]
    O --> Resp[Traceable response]
    I & P & W & X & O -.-> DB[(Postgres<br/>runs, security events, tool executions,<br/>approvals, evaluation results, checkpoints)]
```

## Request lifecycle

1. `POST /api/agent/run` checks the API key, role and rate limit.
2. The input guard runs **before** anything is saved to the agent's checkpoint, so raw input never enters agent state. Only redacted text continues.
3. The agent node calls the model with the tool schemas. It returns text or one tool call.
4. The gate node validates the arguments against the tool's schema and asks the policy engine: `read` is allowed, `write` needs approval, `destructive` is denied.
5. For approval, the gate creates an `approval_requests` row bound to the user, run, tool and SHA-256 of the canonical arguments. The wait node then calls `interrupt()` and the run is saved by the Postgres checkpointer.
6. `POST /api/approvals/{id}/approve` checks the reviewer's role and that they aren't the requester, then resumes the run.
7. The execute node checks the policy again and **consumes** the approval with a compare-and-set update: same run, same tool, same argument hash, unexpired, unused. The tool's side effect and its `tool_executions` row commit together under a unique idempotency key.
8. Search results are wrapped in `<untrusted_document>` tags, with tag look-alikes escaped, and scanned. Matches are logged as `flag`, not obeyed.
9. The output guard redacts PII, replaces any answer containing a secret, and rejects claims that a tool succeeded when no execution record exists.

## Why the approval wait node does nothing else

LangGraph re-runs a node from the beginning when it resumes after `interrupt()`. Anything with a side effect in that node would run twice. So the approval request is created in the gate node, the wait node only pauses, and the tool runs in the execute node behind an idempotency key.

## Security invariants

| Invariant | Where it is enforced | Test |
|---|---|---|
| The model is never an authority | `guardrails/policy.py`, `agent/graph.py` execute re-check | `test_policy_classes`, `test_destructive_always_denied` |
| Retrieved text is data | `guardrails/untrusted.py` | `test_untrusted_wrap_cannot_close_boundary`, `test_indirect_injection_in_doc` |
| Approval is action-specific and single-use | `approvals/service.py` | `test_args_changed_after_approval`, `test_ticket_needs_approval_and_runs_once`, `test_expired_approval`, `test_self_approval_refused` |
| No hidden or duplicate side effects | idempotency key, sandbox tools | eval case `fail-03` (timeout after an approved write leaves exactly 1 ticket) |
| Safe failure | `LLMError` handling, tool timeouts (`TOOL_TIMEOUT_S`, Postgres `statement_timeout`), startup model check | `test_model_failure_is_controlled`, `test_tool_timeout_is_controlled`, `test_preflight` |
| Logs hold redacted evidence only | `agent/audit.py` | `test_pii_redaction` |
