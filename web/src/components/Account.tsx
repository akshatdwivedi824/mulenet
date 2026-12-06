import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Account, api, Status, Txn } from "../api";
import { channel, ctype, FEATURE_NAMES, inr, kindLabel, risk, score100, when } from "../format";
import DailyFlow from "./DailyFlow";
import FlowGraph from "./FlowGraph";
import { ErrorBox, Loading, ScoreChip, StatusTag, useFetch } from "./ui";

type Tab = "flow" | "ledger" | "daily";

function holdText(sec: number) {
  if (sec < 3600) return `${Math.round(sec / 60)}m`;
  if (sec < 86400) return `${Math.floor(sec / 3600)}h ${Math.round((sec % 3600) / 60)}m`;
  return `${(sec / 86400).toFixed(1)}d`;
}

/** For each incoming payment: how long until the account next sent money out. */
function withHold(txns: Txn[]) {
  const asc = [...txns].sort((a, b) => a.ts.localeCompare(b.ts));
  const t = (x: Txn) => new Date(x.ts.replace(" ", "T")).getTime() / 1000;
  const holds = new Map<string, number>();
  asc.forEach((x, i) => {
    if (x.direction !== "in" || x.amount < 1000) return;
    const next = asc.slice(i + 1).find(y => y.direction === "out" && y.amount >= 1000);
    if (next) holds.set(x.txn_id, t(next) - t(x));
  });
  return txns.map(x => ({ ...x, hold: holds.get(x.txn_id) }));
}

/** Centre pane: account header + money canvas / ledger / daily flow. */
export function AccountCenter({ a, onSelect }: { a: Account; onSelect: (id: string) => void }) {
  const [tab, setTab] = useState<Tab>("flow");
  const [hops, setHops] = useState(1);
  const graph = useFetch(() => (tab === "flow" ? api.graph(a.account_id, hops) : Promise.resolve(null)), [a.account_id, tab, hops]);
  const [small, setSmall] = useState(false);
  const ledgerAll = useMemo(() => withHold(a.transactions), [a]);
  const ledger = small ? ledgerAll : ledgerAll.filter(t => t.counterparty_kind !== "merchant" || t.amount >= 1000);
  const fwd = a.features.find(f => f.feature === "fwd_24h")?.value ?? 0;
  const dwell = a.features.find(f => f.feature === "median_dwell_hrs")?.value ?? 0;

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <header className="acct-head">
        <div>
          <div className="acct-meta">
            <span>{ctype(a.profile.customer_type)}, {a.profile.city}, {a.profile.bank}</span>
            {a.ring && <Link className="chip ring" to={`/rings/${a.ring}`}>Ring {a.ring}</Link>}
            {a.reported && <span className="chip risk">Named in a complaint</span>}
          </div>
          <div className="acct-id">{a.account_id}</div>
        </div>
        <div className="figs">
          <div className={`fig ${risk(a.score) === "high" ? "risk" : ""}`}><small>Risk</small><span>{score100(a.score)}</span></div>
          <div className="fig in"><small>In, 30 days</small><span>{inr(a.stats.total_in)}</span></div>
          <div className="fig"><small>Out, 30 days</small><span>{inr(a.stats.total_out)}</span></div>
          <div className="fig hold"><small>Median hold</small><span>{dwell < 48 ? `${dwell.toFixed(1)}h` : `${(dwell / 24).toFixed(0)}d`}</span></div>
          <div className="fig hold"><small>Sent on in 24 h</small><span>{Math.round(fwd * 100)}%</span></div>
        </div>
      </header>
      <div className="subtabs" role="tablist">
        {([["flow", "Money flow"], ["ledger", "Ledger"], ["daily", "Daily flow"]] as [Tab, string][]).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}>{l}</button>
        ))}
        {tab === "ledger" && <label className="muted" style={{ marginLeft: "auto", alignSelf: "center", fontSize: "var(--t-xs)", display: "flex", gap: 6, alignItems: "center" }}>
          <input type="checkbox" checked={small} onChange={e => setSmall(e.target.checked)} /> Show shop payments under ₹1,000
        </label>}
      </div>
      <div style={{ flex: 1, minHeight: 0, overflow: tab === "flow" ? "hidden" : "auto" }}>
        {tab === "flow" && (graph.error ? <ErrorBox error={graph.error} retry={graph.reload} /> :
          graph.data ? <FlowGraph graph={graph.data} selected={a.account_id} onSelect={x => x !== a.account_id && onSelect(x)}
            tools={<div className="filters" role="group" aria-label="Depth">
              <button aria-pressed={hops === 1} onClick={() => setHops(1)}>Direct</button>
              <button aria-pressed={hops === 2} onClick={() => setHops(2)}>Two hops</button>
            </div>} /> : <Loading rows={8} />)}
        {tab === "ledger" && (
          <table className="ledger">
            <thead><tr><th>Time</th><th>Dir</th><th>Counterparty</th><th>Risk</th><th>Channel</th><th className="r">Amount</th><th className="r">Held before moving on</th></tr></thead>
            <tbody>
              {ledger.map(t => (
                <tr key={t.txn_id} className={t.counterparty_kind === "customer" ? "click" : ""} onClick={() => t.counterparty_kind === "customer" && onSelect(t.counterparty)}>
                  <td className="faint nowrap">{when(t.ts)}</td>
                  <td className={t.direction === "in" ? "in" : ""}>{t.direction === "in" ? "IN" : "OUT"}</td>
                  <td>{t.counterparty_kind === "customer" ? t.counterparty : <span className="muted">{kindLabel(t.counterparty_kind)}</span>}</td>
                  <td><ScoreChip score={t.counterparty_score} /></td>
                  <td className="faint">{channel(t.channel)}</td>
                  <td className={`r ${t.direction === "in" ? "in" : ""}`}>{inr(t.amount, false)}</td>
                  <td className={`r hold ${t.hold != null && t.hold > 6 * 3600 ? "slow" : ""}`}>{t.hold != null ? holdText(t.hold) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {tab === "daily" && <div style={{ padding: 20 }}><DailyFlow daily={a.daily} /></div>}
      </div>
    </div>
  );
}

/** Right pane: verdict, reasons, signals, devices, decisions. */
export function Inspector({ a, status, onDecision, onSelect }:
  { a: Account; status: Status; onDecision: (s: Status) => void; onSelect: (id: string) => void }) {
  const hot = new Set(a.reasons.map(r => r.feature));
  const odd = (p: number) => Math.abs(p - 0.5) * 2;           // how unusual, either direction
  const signals = [...a.features].sort((x, y) => (hot.has(y.feature) ? 1 : 0) - (hot.has(x.feature) ? 1 : 0) || odd(y.percentile) - odd(x.percentile)).slice(0, 8);
  const shared = a.devices.filter(d => d.shared_with.length);
  const lvl = risk(a.score);
  return (
    <>
      <section>
        <div className="label">Verdict</div>
        <div className={`big-score ${lvl}`}><span>{score100(a.score)}</span><span className="muted">{lvl === "high" ? "likely mule" : lvl === "medium" ? "needs review" : "low risk"}</span></div>
        <div style={{ display: "flex", gap: 6, marginTop: 8, flexWrap: "wrap" }}>
          <span className="chip status">Rank {a.rank}</span><StatusTag status={status} />
          {a.rules_fired.length > 0 && <span className="chip status">{a.rules_fired.length} bank rules fired</span>}
        </div>
      </section>
      <section>
        <div className="label">Why it's flagged</div>
        {a.reasons.map(r => (
          <div className="reason" key={r.feature}><span className="dot" /><div><div>{r.text}</div><div className="typ">{r.typical}</div></div></div>
        ))}
      </section>
      <section>
        <div className="label">Most unusual signals vs. all customers</div>
        {signals.map(f => (
          <div className={`sig ${hot.has(f.feature) ? "hot" : ""}`} key={f.feature}>
            <span>{FEATURE_NAMES[f.feature] ?? f.feature}</span>
            <span className="v">{f.percentile >= 0.5 ? `highest ${Math.max(1, Math.round((1 - f.percentile) * 100))}%` : `lowest ${Math.max(1, Math.round(f.percentile * 100))}%`}</span>
            <span className="bar"><i style={{ width: `${Math.max(3, odd(f.percentile) * 100)}%` }} /></span>
          </div>
        ))}
      </section>
      {shared.length > 0 && (
        <section>
          <div className="label">Shared phones</div>
          {shared.map(d => (
            <p key={d.device_id} style={{ marginBottom: 6 }}>
              <span className="mono">{d.device_id}</span> is also used by{" "}
              {d.shared_with.map((s, i) => <span key={s}>{i > 0 && ", "}<button className="link" onClick={() => onSelect(s)}>{s}</button></span>)}
            </p>
          ))}
        </section>
      )}
      <section className="btn-grid" style={{ marginTop: "auto" }}>
        <button className="btn danger" aria-pressed={status === "escalated"} onClick={() => onDecision("escalated")}>Escalate <kbd>E</kbd></button>
        <button className="btn" aria-pressed={status === "dismissed"} onClick={() => onDecision("dismissed")}>Dismiss <kbd>D</kbd></button>
        <Link className="btn primary wide" to={`/case/${a.account_id}`}>Open case file <kbd>C</kbd></Link>
      </section>
    </>
  );
}

/** Loads one account and renders both panes. */
export function useAccount(id: string | undefined) {
  return useFetch(() => (id ? api.account(id) : Promise.resolve(null)), [id]);
}

export { ErrorBox, Loading };
