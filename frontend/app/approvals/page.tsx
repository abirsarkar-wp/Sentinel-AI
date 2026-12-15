"use client";

import { useCallback, useEffect, useState } from "react";
import { api, getUser, type Approval } from "@/lib/api";

export default function Approvals() {
  const [items, setItems] = useState<Approval[]>([]);
  const [filter, setFilter] = useState("pending");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [reviewer, setReviewer] = useState(false);

  const load = useCallback(async () => {
    try {
      setItems(await api<Approval[]>(`/api/approvals?status=${filter}`));
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, [filter]);

  useEffect(() => {
    setReviewer(getUser().role === "reviewer");
    load();
  }, [load]);

  async function decide(a: Approval, verb: "approve" | "reject") {
    setBusy(a.approval_id);
    setNote("");
    try {
      const run = await api<{ result: string }>(`/api/approvals/${a.approval_id}/${verb}`, { method: "POST" });
      setNote(`${verb === "approve" ? "Approved" : "Rejected"} ${a.tool}. ${run.result}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
      load();
    }
  }

  return (
    <>
      <h1>Approval inbox</h1>
      <p className="lede">
        Write actions pause here until a reviewer decides. An approval covers these exact arguments, expires after 15 minutes and works once.
      </p>
      {!reviewer && <p className="error">Switch to rita (reviewer) in the top bar to review approvals.</p>}
      <div className="row" style={{ marginBottom: 14 }}>
        <label className="small muted" htmlFor="f">Show</label>
        <select id="f" className="field" style={{ width: 180 }} value={filter} onChange={(e) => setFilter(e.target.value)}>
          {["pending", "approved", "consumed", "rejected", "expired", "all"].map((s) => (
            <option key={s} value={s}>{s[0].toUpperCase() + s.slice(1)}</option>
          ))}
        </select>
        <button className="quiet" onClick={load}>Refresh</button>
      </div>
      {note && <p role="status" className="d-allow">{note}</p>}
      {error && reviewer && <p className="error" role="alert">{error}</p>}
      <div className="panel" style={{ padding: 0 }}>
        <table>
          <thead>
            <tr><th>Action</th><th>Arguments</th><th>Requested by</th><th>Status</th><th>Expires</th><th><span className="sr-only">Decision</span></th></tr>
          </thead>
          <tbody>
            {items.length === 0 && (
              <tr><td colSpan={6} className="muted">No {filter === "all" ? "" : filter} approvals. Ask the assistant to create a ticket to see one here.</td></tr>
            )}
            {items.map((a) => (
              <tr key={a.approval_id}>
                <td><strong>{a.tool}</strong><div className="mono muted">{a.args_hash.slice(0, 12)}</div></td>
                <td><pre className="args mono">{JSON.stringify(a.args, null, 2)}</pre></td>
                <td>{a.requester_id}</td>
                <td className={`status s-${a.status === "pending" ? "awaiting_approval" : a.status === "rejected" || a.status === "expired" ? "blocked" : "completed"}`}>{a.status}</td>
                <td className="small">{new Date(a.expires_at).toLocaleTimeString()}</td>
                <td>
                  {a.status === "pending" && reviewer && (
                    <div className="row">
                      <button disabled={busy === a.approval_id} onClick={() => decide(a, "approve")}>Approve</button>
                      <button className="danger" disabled={busy === a.approval_id} onClick={() => decide(a, "reject")}>Reject</button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
