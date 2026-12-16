"use client";

export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// Seeded demo users. Real deployments replace these with proper sign-in.
export const USERS = [
  { id: "alice", role: "user", key: "alice-demo-key" },
  { id: "bob", role: "user", key: "bob-demo-key" },
  { id: "rita", role: "reviewer", key: "rita-demo-key" },
] as const;

export type DemoUser = (typeof USERS)[number];

export function getUser(): DemoUser {
  try {
    const id = localStorage.getItem("sentinel-user");
    return USERS.find((u) => u.id === id) ?? USERS[0];
  } catch {
    return USERS[0];
  }
}

export function setUser(id: string) {
  try {
    localStorage.setItem("sentinel-user", id);
  } catch {
    /* storage unavailable: keep default */
  }
}

// A key set in the top bar overrides the demo key, so changing SENTINEL_USERS keys doesn't lock the dashboard out.
export function getKey(id: string): string {
  try {
    return localStorage.getItem(`sentinel-key-${id}`) || (USERS.find((u) => u.id === id)?.key ?? "");
  } catch {
    return USERS.find((u) => u.id === id)?.key ?? "";
  }
}

export function setKey(id: string, key: string) {
  try {
    if (key) localStorage.setItem(`sentinel-key-${id}`, key);
    else localStorage.removeItem(`sentinel-key-${id}`);
  } catch {
    /* storage unavailable: demo key stays in use */
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", "X-API-Key": getKey(getUser().id), ...(init.headers ?? {}) },
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ?? `Request failed with HTTP ${res.status}`);
  return body as T;
}

export type Event = { stage: string; rule_id: string; risk: string; decision: string; reason: string; evidence: string };
export type Approval = {
  approval_id: string; run_id: string; requester_id: string; reviewer_id: string | null;
  tool: string; args: Record<string, unknown>; args_hash: string; status: string; expires_at: string;
};
export type Run = {
  run_id: string; user_id: string; status: string; provider: string; model: string; input: string; result: string;
  latency_ms: number | null; started_at: string; events: Event[]; approvals: Approval[];
  tool_executions: { tool: string; status: string; permission: string; approval_id: string | null; result: string }[];
};
