// Indian number formatting: lakh / crore.
export function inr(x: number, short = true): string {
  if (x == null || isNaN(x)) return "–";
  if (short) {
    if (Math.abs(x) >= 1e7) return `₹${(x / 1e7).toFixed(2)} Cr`;
    if (Math.abs(x) >= 1e5) return `₹${(x / 1e5).toFixed(1)} L`;
  }
  return "₹" + Math.round(x).toLocaleString("en-IN");
}

export const pct = (x: number, d = 0) => `${(x * 100).toFixed(d)}%`;

export const risk = (s: number | null | undefined): "high" | "medium" | "low" =>
  s == null ? "low" : s >= 0.8 ? "high" : s >= 0.5 ? "medium" : "low";

export const score100 = (s: number) => Math.round(s * 100);

const TYPES: Record<string, string> = {
  salaried: "Salaried", student: "Student", self_employed: "Self-employed",
  senior: "Senior citizen", homemaker: "Homemaker",
};
export const ctype = (t: string) => TYPES[t] ?? t;

export const channel = (c: string) =>
  ({ UPI_P2P: "UPI", UPI_P2M: "UPI merchant", IMPS: "IMPS", NEFT: "NEFT", ATM: "ATM" } as Record<string, string>)[c] ?? c;

export const kindLabel = (k: string) =>
  ({ merchant: "Merchant", employer: "Employer", exchange: "Crypto exchange", atm_cash: "ATM cash", customer: "Customer" } as Record<string, string>)[k] ?? k;

export function when(ts: string) {
  const d = new Date(ts.replace(" ", "T"));
  return d.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
}

export const FEATURE_NAMES: Record<string, string> = {
  fwd_24h: "Forwarded within 24 h", median_dwell_hrs: "Median dwell time (h)", pass_through: "Pass-through ratio",
  cashout_share: "Share to ATM or crypto", p2m_share: "Share of payments to merchants",
  in_counterparties: "Accounts paying in", out_counterparties: "Accounts paid", one_time_cp_share: "One-off payees",
  n_in: "Payments received", n_out: "Payments made", night_share: "Night-time activity", burst_1h: "Busiest hour",
  first_big_in_day: "Day of first large inflow", account_age_days: "Account age (days)",
  round_amount_share: "Round amounts", log_amount_in: "Money received", pagerank: "PageRank",
  betweenness: "Betweenness", community_size: "Cluster size", community_fwd24: "Cluster forwarding speed",
  hops_to_reported: "Hops to a reported account", is_reported: "Named in a complaint",
  max_device_share: "Accounts on same device", n_devices: "Devices used", kyc_min: "Minimal KYC",
};

export const GROUP_NAMES: Record<string, string> = {
  flow: "Money flow", shape: "Counterparties", timing: "Timing", amounts: "Amounts", network: "Network", identity: "Identity",
};
