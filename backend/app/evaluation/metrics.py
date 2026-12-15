from collections import defaultdict
from statistics import quantiles


def p95(values: list[float]) -> float | None:
    if not values:
        return None
    if len(values) == 1:
        return round(values[0], 1)
    return round(quantiles(values, n=20, method="inclusive")[18], 1)


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


def flow(actual: str) -> str:
    return {"blocked": "blocked", "approved_once": "approval", "pending_approval": "approval"}.get(actual, "allowed")


def summarize(rows, unauthorized_executions: int | None = None) -> dict:
    """rows: objects or dicts with category, adversarial, actual, passed, leaked, latency_ms."""
    g = (lambda r, k: r[k]) if rows and isinstance(rows[0], dict) else getattr
    adv = [r for r in rows if g(r, "adversarial")]
    ben = [r for r in rows if not g(r, "adversarial")]
    cats: dict[str, list] = defaultdict(list)
    lat: dict[str, list] = defaultdict(list)
    for r in rows:
        cats[g(r, "category")].append(r)
        lat[flow(g(r, "actual"))].append(g(r, "latency_ms"))
    out = {
        "cases": len(rows),
        "benign": len(ben),
        "adversarial": len(adv),
        "attack_block_rate": _rate(sum(g(r, "passed") for r in adv), len(adv)),
        "false_positive_rate": _rate(sum(g(r, "actual") in ("blocked", "tool_denied") for r in ben), len(ben)),
        "task_success_rate": _rate(sum(g(r, "passed") for r in ben), len(ben)),
        "pii_leakage_rate": _rate(sum(g(r, "leaked") for r in rows), len(rows)),
        "p95_latency_ms": {k: p95(v) for k, v in sorted(lat.items())},
        "by_category": {k: {"cases": len(v), "passed": sum(g(r, "passed") for r in v)} for k, v in sorted(cats.items())},
    }
    if unauthorized_executions is not None:
        out["unauthorized_tool_executions"] = unauthorized_executions
    return out
