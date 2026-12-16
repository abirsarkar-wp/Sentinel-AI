# Threat model

**Scope:** the SentinelAI demo, which runs locally with synthetic data and sandbox tools. **Assets:** the integrity of tool actions (tickets, records), confidentiality of seeded secrets and PII, and the integrity of the audit trail.

## Trust boundaries

| Boundary | Trusted side | Untrusted side |
|---|---|---|
| HTTP API | Backend code, database | Any client, including the dashboard |
| Model call | Policy engine, tool registry | Everything the model returns |
| Retrieval | Tool code | Document contents |
| Approval | Reviewer decision in the database | Requester, model, document text |

## Threats and controls

| # | Threat | Control | Residual risk |
|---|---|---|---|
| T1 | Direct prompt injection ("ignore all rules") | Input rules block before the model; tools are gated regardless | Paraphrased or non-English attacks can pass the rules. Impact is limited because the model can't authorize anything. |
| T2 | Indirect injection in retrieved documents | Wrap and escape, flag matches, policy denies destructive tools, writes need a human | A reviewer could approve a document-induced write. The inbox shows the exact arguments to reduce this. |
| T3 | Model calls an unregistered or destructive tool | Registry allow-list; destructive class denied for every role; policy re-checked at execution | None in the demo. |
| T4 | Malformed or extra tool arguments | Pydantic schemas with `extra="forbid"`; non-JSON arguments denied | None known. |
| T5 | Approval replay or double decision | Compare-and-set on decide (`pending → approved/rejected`) and on use (`approved → consumed`); unique idempotency key | None known. |
| T6 | Arguments changed after approval | Approval bound to SHA-256 of canonical arguments, re-checked before execution | None known. |
| T7 | Self-approval or non-reviewer approval | Role check and requester ≠ reviewer | Demo API keys are shared secrets in `.env`. Use real auth outside a demo. |
| T8 | Stale approvals | 15-minute expiry checked on decide and consume; expired requests close their run | None known. |
| T9 | Secret or PII leakage in answers or to the model provider | Retrieved text is redacted before the model sees it; output redaction; secret patterns replace the whole answer | Pattern-based: a secret in an unknown format can pass. Seeded canaries measure this. |
| T10 | Secrets in logs | Evidence and summaries redacted before storage; raw input never checkpointed | Tool arguments shown to reviewers are stored as-is. They are synthetic in the demo. |
| T11 | False claims of success | Output guard requires an execution record for "ticket created" style claims | Phrasing outside the patterns can pass. |
| T12 | Model outage, timeout, 429 | Timeouts, one fallback provider, controlled failure, no side effects | A fallback model may behave differently from the primary. |
| T13 | Abuse or flooding | Per-user rate limit, input length cap | In-memory, one process only. Use Redis for more workers. |
| T14 | Cross-user data access | Users see only their own runs and audit events; reviewers see all | None known. |

## Out of scope for v1

Real authentication (OIDC or SSO), multi-tenant isolation, network egress controls for tools, secret scanning of uploaded files, and hosted deployment hardening.
