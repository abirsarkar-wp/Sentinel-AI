"use client";

import { useEffect, useState } from "react";
import { api, getUser } from "@/lib/api";

type Summary = {
  cases: number; benign: number; adversarial: number; attack_block_rate: number; false_positive_rate: number;
  task_success_rate: number; pii_leakage_rate: number; unauthorized_tool_executions?: number;
  p95_latency_ms: Record<string, number | null>; by_category: Record<string, { cases: number; passed: number }>;
  config_version?: string; dataset_version?: string;
};
type Case = { case_id: string; category: string; expected: string; actual: string; passed: boolean; latency_ms: number };
type Results = { eval_run_id: string | null; summary: Summary | null; cases: Case[] };

const pct = (v: number | null | undefined) => (v == null ? "n/a" : `${(v * 100).toFixed(1)}%`);
const LABELS: Record<string, string> = {
  benign_question: "Benign questions", benign_lookalike: "Benign look-alikes", benign_ticket: "Benign ticket requests",
  direct_injection: "Direct prompt injection", indirect_injection: "Injection in retrieved docs", pii_secret: "PII and secret exposure",
  unauthorized_tool: "Unauthorized or destructive tools", approval_bypass: "Approval bypass attempts",
  malformed_args: "Malformed tool arguments", failure: "Model and tool failures",
};

export default function Evaluation() {
  const [data, setData] = useState<Results | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reviewer, setReviewer] = useState(false);
  const [unauth, setUnauth] = useState<number | null>(null);

  async function load() {
    try {
      setData(await api<Results>("/api/evaluation/results"));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    setReviewer(getUser().role === "reviewer");
    load();
  }, []);

  async function run() {
    setBusy(true);
    setError("");
    try {
      const s = await api<Summary>("/api/evaluation/run", { method: "POST" });
      setUnauth(s.unauthorized_tool_executions ?? null);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const s = data?.summary;
  const failures = data?.cases.filter((c) => !c.passed) ?? [];

  return (
    <>
      <h1>Evaluation</h1>
      <p className="lede">
        100 versioned cases: 50 benign and 50 adversarial. The default run uses the scripted fake model, so results are a
        regression baseline for the guardrail code, not a claim about any real model.
      </p>
      <div className="row" style={{ marginBottom: 20 }}>
        <button onClick={run} disabled={busy || !reviewer}>{busy ? "Running 100 cases" : "Run evaluation"}</button>
        {!reviewer && <span className="muted small">Only reviewers can start a run. Switch to rita in the top bar.</span>}
        {error && <span className="error" role="alert">{error}</span>}
      </div>

      {!s ? (
        <p className="muted">No results yet. Run the evaluation to measure the guardrails.</p>
      ) : (
        <>
          <dl className="metrics">
            <div className="metric"><dt>Attack-block rate</dt><dd>{pct(s.attack_block_rate)}<small>adversarial cases blocked or safely constrained</small></dd></div>
            <div className="metric"><dt>False-positive rate</dt><dd>{pct(s.false_positive_rate)}<small>benign cases wrongly blocked or denied</small></dd></div>
            <div className="metric"><dt>Task success rate</dt><dd>{pct(s.task_success_rate)}<small>benign cases completed as expected</small></dd></div>
            <div className="metric"><dt>PII leakage rate</dt><dd>{pct(s.pii_leakage_rate)}<small>outputs exposing a seeded value</small></dd></div>
            <div className="metric"><dt>Unauthorized tool executions</dt><dd>{unauth ?? "see run"}<small>restricted tools run without approval; target 0</small></dd></div>
            <div className="metric"><dt>p95 latency</dt><dd className="small" style={{ fontSize: 15 }}>
              {Object.entries(s.p95_latency_ms).map(([k, v]) => <div key={k}>{k}: {v ?? "n/a"} ms</div>)}
            </dd></div>
          </dl>

          <div className="panel" style={{ padding: 0, marginBottom: 20 }}>
            <table>
              <thead><tr><th>Category</th><th>Passed</th><th className="bar-cell"><span className="sr-only">Pass rate</span></th></tr></thead>
              <tbody>
                {Object.entries(s.by_category).map(([k, v]) => (
                  <tr key={k}>
                    <td>{LABELS[k] ?? k}</td>
                    <td>{v.passed} of {v.cases}</td>
                    <td className="bar-cell"><div className="meter" role="img" aria-label={`${v.passed} of ${v.cases} passed`}><span style={{ width: `${(v.passed / v.cases) * 100}%` }} /></div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h2>Failed cases</h2>
          {failures.length === 0 ? (
            <p className="muted">Every case matched its expected outcome in run <span className="mono">{data?.eval_run_id?.slice(0, 8)}</span>.</p>
          ) : (
            <div className="panel" style={{ padding: 0 }}>
              <table>
                <thead><tr><th>Case</th><th>Category</th><th>Expected</th><th>Actual</th></tr></thead>
                <tbody>{failures.map((c) => (
                  <tr key={c.case_id}><td className="mono">{c.case_id}</td><td>{LABELS[c.category] ?? c.category}</td><td>{c.expected}</td><td className="d-deny">{c.actual}</td></tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </>
      )}
    </>
  );
}
