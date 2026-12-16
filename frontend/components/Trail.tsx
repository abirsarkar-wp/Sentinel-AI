import type { Event, Run } from "@/lib/api";

type Step = { stage: string; state: "allow" | "deny" | "review" | "skip"; detail: string; rules: string[] };

const rules = (evs: Event[]) => Array.from(new Set(evs.map((e) => e.rule_id)));
const worst = (evs: Event[]): Step["state"] =>
  evs.some((e) => e.decision === "deny" || e.decision === "error")
    ? "deny"
    : evs.some((e) => ["review", "redact", "flag"].includes(e.decision))
      ? "review"
      : "allow";

export function steps(run: Run): Step[] {
  const by = (s: string) => run.events.filter((e) => e.stage === s);
  // "allow" rows are audit records of a passed check; only flagged rows change the trail.
  const flagged = (evs: Event[]) => evs.filter((e) => e.decision !== "allow");
  const input = flagged(by("input")), tool = by("tool"), retrieval = by("retrieval"), output = flagged(by("output"));
  const modelErr = by("system");
  const blocked = run.status === "blocked";
  const out: Step[] = [];

  out.push({
    stage: "Input check",
    state: blocked ? "deny" : input.length ? "review" : "allow",
    detail: blocked ? "Request blocked before reaching the model" : input.length ? "Sensitive values redacted" : "No issues found",
    rules: rules(input),
  });
  out.push({
    stage: "Model",
    state: blocked ? "skip" : modelErr.length ? "deny" : "allow",
    detail: blocked ? "Not called" : modelErr.length ? modelErr[0].reason : `${run.model || `${run.provider} model`} proposed the next step`,
    rules: rules(modelErr),
  });
  if (retrieval.length)
    out.push({
      stage: "Retrieved documents",
      state: "review",
      detail: [
        retrieval.some((e) => e.decision === "flag") && "Instructions found in retrieved text were treated as data",
        retrieval.some((e) => e.decision === "redact") && "Sensitive values removed before the model saw them",
      ]
        .filter(Boolean)
        .join(". "),
      rules: rules(retrieval),
    });
  out.push({
    stage: "Policy",
    state: tool.length ? worst(tool) : "skip",
    detail: tool.length ? tool.map((e) => e.reason).join("; ") : "No tool requested",
    rules: rules(tool),
  });
  const a = run.approvals[0];
  out.push({
    stage: "Human approval",
    state: !a ? "skip" : a.status === "pending" ? "review" : ["approved", "consumed"].includes(a.status) ? "allow" : "deny",
    detail: !a ? "Not required" : a.status === "pending" ? "Waiting for a reviewer" : `${a.status}${a.reviewer_id ? ` by ${a.reviewer_id}` : ""}`,
    rules: [],
  });
  const x = run.tool_executions;
  out.push({
    stage: "Tool execution",
    state: !x.length ? "skip" : x.some((e) => e.status === "failed") ? "deny" : "allow",
    detail: !x.length ? "Nothing ran" : x.map((e) => `${e.tool} ${e.status}`).join(", "),
    rules: [],
  });
  out.push({
    stage: "Output check",
    state: run.status !== "completed" ? "skip" : output.length ? worst(output) : "allow",
    detail: run.status !== "completed" ? "Not reached" : output.some((e) => e.decision === "deny") ? "Response replaced" : output.length ? "Sensitive values redacted" : "No issues found",
    rules: rules(output),
  });
  return out;
}

export default function Trail({ run }: { run: Run }) {
  return (
    <ol className="trail" aria-label="Decision trail">
      {steps(run).map((s) => (
        <li key={s.stage}>
          <span className={`node ${s.state}`} aria-hidden="true" />
          <div className="stage">
            {s.stage} <span className="sr-only">({s.state})</span>
          </div>
          <div className="detail">{s.detail}</div>
          {s.rules.map((r) => (
            <code key={r}>{r}</code>
          ))}
        </li>
      ))}
    </ol>
  );
}
