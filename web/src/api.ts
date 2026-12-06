// Thin client for the MuleNet API. In dev, Vite proxies /api to localhost:8000.
// For a deployed build, set VITE_API_URL (e.g. https://mulenet-api.onrender.com).
const BASE = (import.meta as any).env?.VITE_API_URL ?? "";

export type Status = "open" | "escalated" | "dismissed" | "reported";

export interface Alert {
  account_id: string;
  score: number;
  rank: number;
  customer_type: string;
  city: string;
  bank: string;
  ring: string;
  reported: boolean;
  amount_in: number;
  top_reason: string;
  rules_fired: number;
  status: Status;
}

export interface Reason { feature: string; text: string; typical: string; impact: number }
export interface Feature { feature: string; group: string; value: number; typical: number; percentile: number }
export interface Txn {
  txn_id: string; ts: string; direction: "in" | "out"; counterparty: string;
  counterparty_kind: string; counterparty_score: number | null; amount: number; channel: string;
}

export interface Account {
  account_id: string; score: number; rank: number; ring: string; reported: boolean;
  status: { status: Status; note?: string; at?: string };
  profile: { customer_type: string; bank: string; city: string; open_date: string; kyc_tier: string };
  reasons: Reason[]; rules_fired: string[];
  stats: { total_in: number; total_out: number; n_in: number; n_out: number };
  features: Feature[];
  devices: { device_id: string; shared_with: string[] }[];
  daily: { day: string; inflow: number; outflow: number }[];
  transactions: Txn[];
}

export interface GNode { id: string; label: string; kind: string; score: number | null; ring: string; reported?: boolean; center?: boolean; herder?: boolean; hub?: boolean; customer_type?: string }
export interface GEdge { id: string; source: string; target: string; amount?: number; count?: number; first_t?: number; last_t?: number; type?: string }
export interface Graph { nodes: GNode[]; edges: GEdge[] }

export interface Ring {
  ring_id: string; size: number; members: string[]; mean_score: number; max_score: number;
  money_moved: number; internal_txns: number; pattern: string; hub: string;
  herder_device: string | null; reported_members: string[];
  shared_devices: { device_id: string; accounts: string[] }[];
}
export interface RingDetail extends Ring, Graph {
  cash_out: { to: string; account: string; amount: number }[];
  member_details: Alert[];
}

async function get<T>(path: string): Promise<T> {
  const r = await fetch(BASE + path);
  if (!r.ok) throw new Error(`${r.status} ${r.statusText} on ${path}`);
  return r.json();
}

export const api = {
  summary: () => get<any>("/api/summary"),
  alerts: (q: { status?: string; search?: string; limit?: number } = {}) => {
    const p = new URLSearchParams({ limit: String(q.limit ?? 500), min_score: "0.5" });
    if (q.status) p.set("status", q.status);
    if (q.search) p.set("search", q.search);
    return get<{ total: number; items: Alert[] }>(`/api/alerts?${p}`);
  },
  account: (id: string) => get<Account>(`/api/accounts/${id}`),
  graph: (id: string, hops = 1) => get<Graph>(`/api/accounts/${id}/graph?hops=${hops}`),
  rings: () => get<Ring[]>("/api/rings"),
  ring: (id: string) => get<RingDetail>(`/api/rings/${id}`),
  caseFile: (id: string) => get<any>(`/api/cases/${id}`),
  metrics: () => get<any>("/api/metrics"),
  decide: async (id: string, status: Status, note = "") => {
    const r = await fetch(`${BASE}/api/alerts/${id}/decision`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status, note }),
    });
    if (!r.ok) throw new Error(`Could not save decision (${r.status})`);
    return r.json();
  },
};
