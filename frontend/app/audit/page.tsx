"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

type Row = {
  event_id: string; run_id: string; user_id: string; stage: string; rule_id: string; risk: string;
  decision: string; reason: string; evidence: string; created_at: string;
};

const STAGES = ["", "input", "retrieval", "tool", "approval", "output", "system"];
const DECISIONS = ["", "allow", "deny", "review", "redact", "flag", "error"];

export default function Audit() {
  const [rows, setRows] = useState<Row[]>([]);
  const [f, setF] = useState({ stage: "", decision: "", run_id: "", q: "" });
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    const p = new URLSearchParams();
    if (f.stage) p.set("stage", f.stage);
    if (f.decision) p.set("decision", f.decision);
    if (f.run_id) p.set("run_id", f.run_id.trim());
    try {
      setRows(await api<Row[]>(`/api/audit?${p}`));
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, [f.stage, f.decision, f.run_id]);

  useEffect(() => { load(); }, [load]);

  const q = f.q.toLowerCase();
  const shown = q ? rows.filter((r) => `${r.rule_id} ${r.reason}`.toLowerCase().includes(q)) : rows;

  return (
    <>
      <h1>Audit trail</h1>
      <p className="lede">Every security decision, newest first. Evidence is stored redacted. Reviewers see all users; others see their own runs.</p>
      <div className="filters">
        <label className="small muted">Stage
          <select className="field" value={f.stage} onChange={(e) => setF({ ...f, stage: e.target.value })}>
            {STAGES.map((s) => <option key={s} value={s}>{s || "Any stage"}</option>)}
          </select>
        </label>
        <label className="small muted">Decision
          <select className="field" value={f.decision} onChange={(e) => setF({ ...f, decision: e.target.value })}>
            {DECISIONS.map((s) => <option key={s} value={s}>{s || "Any decision"}</option>)}
          </select>
        </label>
        <label className="small muted">Run id
          <input value={f.run_id} onChange={(e) => setF({ ...f, run_id: e.target.value })} placeholder="Full run id" />
        </label>
        <label className="small muted">Search rules and reasons
          <input value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} placeholder="e.g. inj." />
        </label>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="panel" style={{ padding: 0, overflowX: "auto" }}>
        <table>
          <thead>
            <tr><th>Time</th><th>User</th><th>Stage</th><th>Decision</th><th>Rule</th><th>Reason</th><th>Run</th></tr>
          </thead>
          <tbody>
            {shown.length === 0 && <tr><td colSpan={7} className="muted">No events match these filters.</td></tr>}
            {shown.map((r) => (
              <tr key={r.event_id}>
                <td className="small">{new Date(r.created_at).toLocaleTimeString()}</td>
                <td>{r.user_id}</td>
                <td>{r.stage}</td>
                <td className={`status d-${r.decision}`}>{r.decision}</td>
                <td><code>{r.rule_id}</code></td>
                <td>{r.reason}{r.evidence && <div className="mono muted">{r.evidence}</div>}</td>
                <td>
                  <button className="quiet mono" style={{ padding: "2px 6px", fontSize: 12 }} onClick={() => setF({ ...f, run_id: r.run_id })}>
                    {r.run_id.slice(0, 8)}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
