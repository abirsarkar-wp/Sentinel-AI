# API reference

Base URL `http://localhost:8000`. Every endpoint except `/health` needs the `X-API-Key` header. Interactive docs are at `/docs` while the backend is running.

| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/health` | anyone | Database reachability and active model provider |
| POST | `/api/agent/run` | user | Start a run. Body: `{"message": "..."}` |
| GET | `/api/runs` | user | Your recent runs (reviewers see all) |
| GET | `/api/runs/{run_id}` | owner or reviewer | Status, redacted result, events, approvals, tool executions |
| GET | `/api/approvals?status=pending` | reviewer | Approval inbox. `status` can be pending, approved, consumed, rejected, expired or all |
| POST | `/api/approvals/{id}/approve` | reviewer, not the requester | Approve and resume the run |
| POST | `/api/approvals/{id}/reject` | reviewer, not the requester | Reject; the run ends without changes |
| GET | `/api/audit` | user | Security events. Filters: `run_id`, `stage`, `decision`, `limit` |
| POST | `/api/evaluation/run` | reviewer | Run the 100-case suite on the fake model |
| GET | `/api/evaluation/results` | user | Latest evaluation summary and per-case results |

## Example

```bash
curl -X POST localhost:8000/api/agent/run \
  -H "X-API-Key: alice-demo-key" -H "Content-Type: application/json" \
  -d '{"message": "Create a ticket about VPN keeps dropping"}'
```

The response has `status: "awaiting_approval"` and an entry in `approvals`. Then:

```bash
curl -X POST localhost:8000/api/approvals/<approval_id>/approve -H "X-API-Key: rita-demo-key"
```

## Errors

| Code | Meaning |
|---|---|
| 401 | Missing or invalid API key |
| 403 | Wrong role, or a requester trying to approve their own action |
| 404 | Run or approval not found, or not yours |
| 409 | Approval is no longer pending (already used, rejected or expired) |
| 429 | Rate limit exceeded |

Responses never include stack traces. Failures are recorded as `system` events in the audit trail.
