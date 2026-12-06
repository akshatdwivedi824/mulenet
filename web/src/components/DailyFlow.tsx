import { inr } from "../format";

/** 30-day mirrored bars: money in above the line, money out below. Mules look like mirror images. */
export default function DailyFlow({ daily }: { daily: { day: string; inflow: number; outflow: number }[] }) {
  const byDay = new Map(daily.map(d => [d.day, d]));
  const days = Array.from({ length: 30 }, (_, i) => {
    const d = new Date(Date.UTC(2026, 10, 1 + i)).toISOString().slice(0, 10);
    return { day: d, inflow: byDay.get(d)?.inflow ?? 0, outflow: byDay.get(d)?.outflow ?? 0 };
  });
  const max = Math.max(1, ...days.map(d => Math.max(d.inflow, d.outflow)));
  const W = 760, H = 220, mid = H / 2, bw = W / 30;
  const h = (v: number) => (v / max) * (mid - 20);
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H + 18}`} width="100%" role="img" aria-label="Daily money in and out over November 2026">
      {days.map((d, i) => (
        <g key={d.day}>
          <title>{`${d.day}: in ${inr(d.inflow)}, out ${inr(d.outflow)}`}</title>
          <rect x={i * bw + 2} y={mid - h(d.inflow)} width={bw - 4} height={h(d.inflow)} fill="#a3e635" />
          <rect x={i * bw + 2} y={mid} width={bw - 4} height={h(d.outflow)} fill="#5e8c88" />
        </g>
      ))}
      <line x1={0} x2={W} y1={mid} y2={mid} stroke="#24504f" />
      <text x={2} y={12}>Money in (tallest day {inr(max)})</text>
      <text x={2} y={H - 2}>Money out</text>
      {[0, 7, 14, 21, 29].map(i => <text key={i} x={i === 29 ? W - 2 : i * bw + 2} y={H + 14} textAnchor={i === 29 ? "end" : "start"}>{`${i + 1} Nov`}</text>)}
    </svg>
  );
}
