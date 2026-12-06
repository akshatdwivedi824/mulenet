import { api } from "../api";
import { ErrorBox, Loading, useFetch } from "../components/ui";
import { FEATURE_NAMES, pct } from "../format";

function PRChart({ model, rules }: { model: any[]; rules: any[] }) {
  const W = 480, H = 310, L = 64, B = 42, R = 22, T = 10;
  const x = (r: number) => L + r * (W - L - R), y = (p: number) => H - B - p * (H - B - T);
  const path = (pts: any[]) => pts.slice().sort((a, b) => a.recall - b.recall)
    .map((p, i) => `${i ? "L" : "M"}${x(p.recall).toFixed(1)},${y(p.precision).toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Precision-recall curves for the model and the rules" className="chart">
      {[0, 0.25, 0.5, 0.75, 1].map(v => (
        <g key={v}>
          <line x1={x(0)} x2={x(1)} y1={y(v)} y2={y(v)} stroke="#17393d" />
          <text x={L - 8} y={y(v) + 4} textAnchor="end">{pct(v)}</text>
          <text x={x(v)} y={H - B + 16} textAnchor="middle">{pct(v)}</text>
        </g>
      ))}
      <path d={path(rules)} fill="none" stroke="#8fb3b0" strokeWidth={2} strokeDasharray="5 4" />
      <path d={path(model)} fill="none" stroke="#2dd4bf" strokeWidth={2.5} />
      <text x={x(0.5)} y={H - 4} textAnchor="middle">Share of mules caught (recall)</text>
      <text x={14} y={y(0.5)} transform={`rotate(-90 14 ${y(0.5)})`} textAnchor="middle">Alerts that are real mules (precision)</text>
      <text x={x(0.04)} y={y(0.06)} style={{ fill: "#2dd4bf", fontWeight: 700 }}>MuleNet model</text>
      <text x={x(0.04)} y={y(0.14)} style={{ fill: "#8fb3b0" }}>Bank rules (dashed)</text>
    </svg>
  );
}

export default function Metrics() {
  const m = useFetch(() => api.metrics(), []);
  if (m.error) return <div className="page"><ErrorBox error={m.error} retry={m.reload} /></div>;
  if (!m.data) return <div className="page"><Loading rows={12} /></div>;
  const d = m.data, R = d.rules, M = d.model, rings = d.rings;
  const rows: [string, number, number, (v: number) => string][] = [
    ["Alerts that are real mules, top 100", R["precision@100"], M["precision@100"], v => pct(v)],
    ["Alerts that are real mules, top 200", R["precision@200"], M["precision@200"], v => pct(v)],
    ["Mules caught in the top 200", R["recall@200"], M["recall@200"], v => pct(v)],
    ["PR-AUC (1.0 is perfect)", R.pr_auc, M.pr_auc, v => v.toFixed(2)],
  ];
  const maxImp = d.feature_importance[0].importance;
  return (
    <div className="page">
      <h1 className="headline">Same mules caught, {pct(d.alert_reduction)} fewer alerts.</h1>
      <p className="lede">
        To catch {pct(R.recall)} of mules, the bank's rules raise {R.alerts.toLocaleString("en-IN")} alerts and only {pct(R.precision)} of them are real.
        MuleNet reaches the same catch rate with {M.alerts_for_rule_recall} alerts.
        It also finds {pct(M.hidden_l2l3_recall_top200)} of the mules no victim has reported yet (layers 2 and 3) within its top 200.
      </p>

      <div className="compare">
        <section>
          <h3 style={{ marginBottom: 10 }}>Rules compared with MuleNet</h3>
          <table className="vs">
            <thead><tr><th></th><th>Bank rules</th><th>MuleNet</th></tr></thead>
            <tbody>
              {rows.map(([label, r, mm, f]) => (
                <tr key={label}><td>{label}</td><td>{f(r)}</td><td className={mm >= r ? "win" : ""}>{f(mm)}</td></tr>
              ))}
              <tr><td>Alerts for the same catch rate</td><td>{R.alerts.toLocaleString("en-IN")}</td><td className="win">{M.alerts_for_rule_recall}</td></tr>
            </tbody>
          </table>
          <h3 style={{ margin: "30px 0 10px" }}>Ring detection</h3>
          <table className="vs"><tbody>
            <tr><td>Planted rings recovered</td><td className="win">{rings.true_rings_recovered} of {rings.true_rings}</td></tr>
            <tr><td>Accounts in detected rings that are mules</td><td className="win">{pct(rings.mean_purity)}</td></tr>
            <tr><td>Mules placed in a ring</td><td>{pct(rings.mules_in_detected_rings)}</td></tr>
          </tbody></table>
        </section>
        <section>
          <h3 style={{ marginBottom: 10 }}>Precision and recall at every threshold</h3>
          <PRChart model={d.pr_curve.model} rules={d.pr_curve.rules} />
          <p className="muted" style={{ fontSize: "var(--t-sm)", marginTop: 6 }}>Higher and further right is better. The rules lose precision fast as they try to catch more mules.</p>
        </section>
      </div>

      <section style={{ marginTop: 40, maxWidth: 760 }}>
        <h3 style={{ marginBottom: 12 }}>What the model relies on most</h3>
        <div className="bars">
          {d.feature_importance.slice(0, 10).map((f: any) => (
            <div className="bar-row" key={f.feature}>
              <span>{FEATURE_NAMES[f.feature] ?? f.feature}</span>
              <span className="bar" style={{ width: `${(f.importance / maxImp) * 100}%` }} />
              <span className="v">{f.importance.toFixed(2)}</span>
            </div>
          ))}
        </div>
      </section>

      <p className="note">
        Measured with 5-fold cross-validation grouped by ring, so every account is scored by a model that never saw its ring.
        Data is synthetic: {d.accounts.toLocaleString("en-IN")} customers, {d.mules} mules ({pct(d.prevalence, 1)}). Expect lower numbers on real bank data.
      </p>
    </div>
  );
}
