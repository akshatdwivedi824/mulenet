import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api";
import { ErrorBox, Loading, Toast, useFetch, useToast } from "../components/ui";
import { channel, ctype, inr, kindLabel, score100, when } from "../format";

export default function CaseFile({ onChange }: { onChange: () => void }) {
  const { id = "" } = useParams();
  const c = useFetch(() => api.caseFile(id), [id]);
  const [filed, setFiled] = useState(false);
  const toast = useToast();

  async function markFiled() {
    try {
      await api.decide(id, "reported", "STR drafted in MuleNet");
      setFiled(true);
      toast.show(`STR filed for ${id}`);
      onChange();
    } catch (e: any) { toast.show(e.message); }
  }

  if (c.error) return <ErrorBox error={c.error} retry={c.reload} />;
  const d = c.data;
  return (
    <div className="doc-wrap">
      <div className="doc-bar">
        <Link className="btn" to={`/queue/${id}`}>Back to account</Link>
        <button className="btn" onClick={() => window.print()}>Print or save as PDF</button>
        <button className="btn danger" onClick={markFiled} disabled={filed}>{filed ? "STR filed" : "Mark STR as filed"}</button>
      </div>
      <article className="doc">
        {!d ? <Loading rows={14} /> : <>
          <header className="doc-head">
            <div>
              <p className="muted">{d.reporting_entity}</p>
              <h1>{d.report_type}</h1>
              <p className="muted mono" style={{ marginTop: 6 }}>{d.case_id}, prepared {new Date(d.generated_at).toLocaleString("en-IN")}</p>
            </div>
            <div className="risk-badge"><b>{score100(d.risk.score)}</b>risk</div>
          </header>

          <h2>Subject</h2>
          <dl className="facts">
            <div><dt>Account</dt><dd className="mono">{d.subject.account_id}</dd></div>
            <div><dt>Customer type</dt><dd>{ctype(d.subject.customer_type)}</dd></div>
            <div><dt>Bank and city</dt><dd>{d.subject.bank}, {d.subject.city}</dd></div>
            <div><dt>Account opened</dt><dd>{d.subject.open_date}</dd></div>
            <div><dt>KYC</dt><dd>{d.subject.kyc_tier === "min" ? "Minimal" : "Full"}</dd></div>
            <div><dt>Devices</dt><dd className="mono">{d.subject.devices.join(", ") || "None"}</dd></div>
          </dl>

          <h2>Summary</h2>
          <p className="narrative">{d.narrative}</p>

          <h2>Grounds of suspicion</h2>
          <ol style={{ paddingLeft: 20, margin: 0, lineHeight: 1.7 }}>
            {d.grounds_of_suspicion.map((g: string) => <li key={g}>{g}</li>)}
            {d.risk.rules_fired.map((r: string) => <li key={r}>Bank rule triggered: {r.replace(/^R\d /, "")}</li>)}
          </ol>
          <p style={{ marginTop: 10 }}>Suspected typology: <strong>{d.typology}</strong></p>

          {d.linked_accounts.length > 0 && <>
            <h2>Linked accounts ({d.linked_accounts.length})</h2>
            <table>
              <thead><tr><th>Risk</th><th>Account</th><th>Type</th><th>City</th><th style={{ textAlign: "right" }}>Received</th></tr></thead>
              <tbody>{d.linked_accounts.map((l: any) => (
                <tr key={l.account_id}><td className="mono">{score100(l.score)}</td><td className="mono">{l.account_id}</td><td>{ctype(l.customer_type)}</td><td>{l.city}</td><td style={{ textAlign: "right" }}>{inr(l.amount_in)}</td></tr>
              ))}</tbody>
            </table>
          </>}

          <h2>Suspicious transactions ({d.totals.count})</h2>
          <p className="muted" style={{ marginBottom: 8 }}>Received {inr(d.totals.suspicious_in, false)}, sent {inr(d.totals.suspicious_out, false)}.</p>
          <table>
            <thead><tr><th>When</th><th>Reference</th><th></th><th>Counterparty</th><th>Channel</th><th style={{ textAlign: "right" }}>Amount</th></tr></thead>
            <tbody>{d.transactions.map((t: any) => (
              <tr key={t.txn_id}>
                <td className="nowrap">{when(t.ts)}</td><td className="mono muted">{t.txn_id}</td>
                <td>{t.direction === "in" ? "From" : "To"}</td>
                <td className={t.counterparty_kind === "customer" ? "mono" : ""}>{t.counterparty_kind === "customer" ? t.counterparty : kindLabel(t.counterparty_kind)}</td>
                <td>{channel(t.channel)}</td><td className="mono" style={{ textAlign: "right" }}>{inr(t.amount, false)}</td>
              </tr>
            ))}</tbody>
          </table>

          <h2>Recommended actions</h2>
          <ol style={{ paddingLeft: 20, margin: 0, lineHeight: 1.7 }}>{d.recommended_actions.map((a: string) => <li key={a}>{a}</li>)}</ol>
          <p className="disclaimer">{d.disclaimer}</p>
        </>}
      </article>
      <Toast text={toast.text} />
    </div>
  );
}
