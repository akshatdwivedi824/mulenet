import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import FlowGraph from "../components/FlowGraph";
import { IconFile, IconSnow } from "../components/icons";
import { ErrorBox, Loading, ScoreChip, Toast, useFetch, useToast } from "../components/ui";
import { ctype, inr, risk, score100 } from "../format";

const PATTERN: Record<string, string> = {
  "cycle": "Money loops back through the ring to look like business turnover.",
  "scatter-gather": "Money is split across many accounts, then collected again before cash-out.",
  "fan-out": "One account splits money out to many others.",
  "fan-in": "Many accounts pay into one collector.",
  "chain": "Money passes down a line of accounts, one hop at a time.",
  "device cluster": "Accounts linked mainly by a shared phone.",
};

export default function Rings({ onChange }: { onChange: () => void }) {
  const { id } = useParams();
  const nav = useNavigate();
  const toast = useToast();
  const [view, setView] = useState<"list" | "ring">(id ? "ring" : "list");
  const rings = useFetch(() => api.rings(), []);
  const ringId = id ?? rings.data?.[0]?.ring_id;
  const ring = useFetch(() => (ringId ? api.ring(ringId) : Promise.resolve(null)), [ringId]);
  const [sel, setSel] = useState<string | undefined>();
  useEffect(() => { setSel(ring.data?.hub); }, [ring.data]);
  const acct = useFetch(() => (sel ? api.account(sel) : Promise.resolve(null)), [sel]);
  const pick = useCallback((x: string) => setSel(x), []);

  async function freezeAll() {
    if (!ring.data) return;
    try {
      await Promise.all(ring.data.members.map(m => api.decide(m, "escalated", `Ring ${ring.data!.ring_id} frozen`)));
      toast.show(`Escalated all ${ring.data.size} accounts in ${ring.data.ring_id}`);
      onChange();
    } catch (e: any) { toast.show(e.message); }
  }

  const r = ring.data;
  return (
    <div className="workspace">
      <section className="pane" aria-label="Rings">
        <div className="pane-head">
          <div className="filters" role="group" aria-label="List">
            <button aria-pressed={view === "ring"} onClick={() => setView("ring")} disabled={!r}>Members</button>
            <button aria-pressed={view === "list"} onClick={() => setView("list")}>All rings {rings.data ? rings.data.length : ""}</button>
          </div>
        </div>
        {view === "list" ? (
          rings.error ? <ErrorBox error={rings.error} retry={rings.reload} /> : !rings.data ? <Loading rows={12} /> :
          rings.data.map(x => (
            <div key={x.ring_id} role="button" tabIndex={0} className={`qrow ${x.ring_id === ringId ? "sel" : ""}`}
                 style={{ gridTemplateColumns: "30px 60px 1fr 70px" }}
                 onClick={() => { nav(`/rings/${x.ring_id}`); setView("ring"); }} onKeyDown={e => e.key === "Enter" && nav(`/rings/${x.ring_id}`)}>
              <span className="qscore">{score100(x.mean_score)}</span>
              <span className="qid">{x.ring_id}</span>
              <span className="qwhy">{x.size} accounts, {x.pattern}{x.herder_device ? ", one controller phone" : ""}</span>
              <span className="qring" style={{ color: "var(--text)" }}>{inr(x.money_moved)}</span>
            </div>
          ))
        ) : r && r.member_details.map(m => (
          <button key={m.account_id} className={`member ${m.account_id === sel ? "sel" : ""}`} onClick={() => setSel(m.account_id)}>
            <span className={`d ${risk(m.score) === "medium" ? "medium" : ""}`} />
            <span className="id">{m.account_id}</span>
            <span className="faint" style={{ fontSize: "var(--t-xs)" }}>{m.account_id === r.hub ? "hub" : ctype(m.customer_type)}</span>
            <span className="mono" style={{ color: "#fecdd3", fontSize: "var(--t-xs)" }}>{score100(m.score)}</span>
          </button>
        ))}
      </section>

      <section className="pane" aria-label="Ring graph" style={{ overflow: "hidden", display: "flex", flexDirection: "column" }}>
        {ring.error ? <ErrorBox error={ring.error} retry={ring.reload} /> : !r ? <Loading rows={10} /> : <>
          <header className="ring-head">
            <h1>Ring {r.ring_id}</h1>
            <span className="chip risk">{r.pattern}</span>
            <span className="muted">{r.size} accounts moved {inr(r.money_moved)} in {r.internal_txns} payments</span>
            <div className="actions">
              <Link className="btn icon" to={`/case/${r.hub}`}><IconFile size={14} />Case file</Link>
              <button className="btn danger icon" onClick={freezeAll}><IconSnow size={14} />Freeze all {r.size} accounts</button>
            </div>
          </header>
          <p className="muted" style={{ padding: "8px 20px", borderBottom: "1px solid var(--line)", fontSize: "var(--t-sm)" }}>
            {PATTERN[r.pattern] ?? ""}{r.herder_device ? " Several accounts are run from one phone, which points to a single controller." : ""}
          </p>
          <div style={{ flex: 1, minHeight: 0 }}>
            <FlowGraph graph={r} selected={sel} onSelect={pick} />
          </div>
        </>}
      </section>

      <aside className="pane inspector" aria-label="Selected member">
        {acct.data ? (() => {
          const a = acct.data;
          return <>
            <section>
              <div className="label">Selected account</div>
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}><span className="acct-id" style={{ fontSize: 22, marginTop: 0 }}>{a.account_id}</span><ScoreChip score={a.score} /></div>
              <div className="muted" style={{ marginTop: 4 }}>{ctype(a.profile.customer_type)}, {a.profile.city}{a.account_id === r?.hub ? ". Hub of this ring." : ""}</div>
            </section>
            <section className="kv">
              <div><small>Received</small><b>{inr(a.stats.total_in)}</b></div>
              <div><small>Sent on</small><b>{inr(a.stats.total_out)}</b></div>
              <div><small>Payments in</small><b>{a.stats.n_in}</b></div>
              <div><small>Payments out</small><b>{a.stats.n_out}</b></div>
            </section>
            <section>
              <div className="label">Why it's flagged</div>
              {a.reasons.map(x => <div className="reason" key={x.feature}><span className="dot" /><div><div>{x.text}</div><div className="typ">{x.typical}</div></div></div>)}
            </section>
            {r && r.cash_out.length > 0 && (
              <section>
                <div className="label">Where the ring's money left</div>
                {r.cash_out.map(c => <div key={c.account} style={{ display: "flex", justifyContent: "space-between", padding: "4px 0" }}><span>{c.to}</span><span className="mono" style={{ color: "var(--cash)" }}>{inr(c.amount)}</span></div>)}
              </section>
            )}
            <section className="btn-grid" style={{ marginTop: "auto" }}>
              <Link className="btn primary wide" to={`/queue/${a.account_id}`}>Open in queue</Link>
            </section>
          </>;
        })() : <Loading rows={8} />}
      </aside>
      <Toast text={toast.text} />
    </div>
  );
}
